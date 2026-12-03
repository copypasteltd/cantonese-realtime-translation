/** Actual extension Worker modules with synthetic fetch/Chrome only. No browser or listener. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createWorkerController} from '../../apps/chrome-extension/src/worker-core.mjs';
import {message,validMessage,installMessageHandler} from '../../apps/chrome-extension/src/messages.mjs';
const base='https://captions.example.test',clientA='client-request-A-000000000000',clientB='client-request-B-000000000000',clientC='client-request-C-000000000000';
const clone=value=>structuredClone(value);
const deferred=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});return{promise,resolve,reject};};
const area=initial=>{const data=clone(initial);return{data,get:async key=>({[key]:clone(data[key])}),set:async value=>Object.assign(data,clone(value)),remove:async key=>{delete data[key];}};};
const permissions=()=>({owner:true,read:true,edit:true,capture:false,control:false,export:true});
const machine=()=>({id:'seg-A',segment_id:'seg-A',session_id:'session-A',track_id:'track-A',start_ms:0,end_ms:1200,source_text:'合成粵語%_!+e\u0301',translated_text:'合成机器译文',revision:2,source_revision:1,is_final:true,model_profile_version:'synthetic-unused-profile',translation_state:'complete'});
function harness(){
 const auth={base,token:'fixture-private-bearer',generation:'auth-A',expiresAt:Date.now()+600000,userId:'owner-A',tenantId:'tenant-A',workspace:{id:'tenant-A',name:'Fixture',role:'org_admin',version:1}};
 const selected={id:'session-A',title:'Untrusted fixture title',state:'idle',completed:true,permissions:permissions(),base,authGeneration:auth.generation,createdByExtension:false};
 const session=area({captionAuth:auth,captionSelectedSession:selected}),local=area({captionSettings:{base}});
 const h={session,local,log:[],intercept:null,permitted:true,offscreen:false,editVersion:0,edits:[],rawMachine:machine()};
 h.snapshot={id:'session-A',tenant_id:'tenant-A',owner_id:'owner-A',title:selected.title,state:'idle',completed:true,version:1,expires_at:null,permissions:permissions(),tracks:[],segments:[h.rawMachine]};
 h.history=()=>({session_id:'session-A',segment_id:'seg-A',machine:{...h.rawMachine,private_lease:'MUST-DISCARD-private'},history:[{...h.rawMachine,id:7,operation:'insert',captured_at:'2026-01-01 00:00:00'}],human_edits:clone(h.edits),edit_version:h.editVersion});
 h.decorated=()=>{const human=h.edits.at(-1)??null;return{...h.rawMachine,human_edit:human,edit_version:h.editVersion,human_edit_version:h.editVersion,effective_source_text:human?.source_text??h.rawMachine.source_text,effective_translated_text:human?.translated_text??h.rawMachine.translated_text,reviewed_source_text:human?.source_text??h.rawMachine.source_text,reviewed_translated_text:human?.translated_text??h.rawMachine.translated_text};};
 const runtime={id:'fixture-extension',getURL:path=>'chrome-extension://fixture-extension/'+path,getContexts:async()=>h.offscreen?[{}]:[],sendMessage:async()=>({ok:true,data:{sources:[],events:[],drainConfirmed:true}})};
 h.chrome={runtime,storage:{session,local},permissions:{contains:async()=>h.permitted},offscreen:{closeDocument:async()=>{h.offscreen=false;}},tabs:{query:async()=>[{id:1}]}};
 h.fetcher=async(url,options)=>{
  const parsed=new URL(url),entry={url,options,path:parsed.pathname};h.log.push(entry);
  if(h.intercept){const response=await h.intercept(entry);if(response!==undefined)return response;}
  if(options.headers?.Authorization!=='Bearer '+session.data.captionAuth?.token)return new Response('private invalid bearer',{status:401});
  if(entry.path==='/v1/workspaces')return Response.json({workspaces:[session.data.captionAuth.workspace],active_tenant_id:session.data.captionAuth.tenantId});
  if(entry.path==='/v1/sessions/session-A')return Response.json(h.snapshot);
  if(entry.path.endsWith('/segments/seg-A/history'))return Response.json(h.history());
  if(entry.path.endsWith('/search'))return Response.json({session_id:'session-A',q:parsed.searchParams.get('q'),limit:50,offset:Number(parsed.searchParams.get('offset')),segments:[h.decorated()]});
  if(entry.path.endsWith('/segments/seg-A/edits')){
   const body=JSON.parse(options.body);if(body.expected_edit_version!==h.editVersion)return Response.json({error:{code:'edit_version_conflict'}},{status:409});
   const previous=h.edits.at(-1),row={id:20+h.edits.length,session_id:'session-A',segment_id:'seg-A',edit_version:++h.editVersion,machine_revision:2,source_revision:1,source_text:Object.hasOwn(body,'source_text')?body.source_text:previous?.source_text??null,translated_text:Object.hasOwn(body,'translated_text')?body.translated_text:previous?.translated_text??null,reason:body.reason??null,author_id:'MUST-DISCARD-author',created_at:'2026-01-01 00:00:00'};
   h.edits.push(row);return Response.json({session_id:'session-A',segment_id:'seg-A',edit_version:h.editVersion,human_edit:row},{status:201});
  }
  throw new Error('Unexpected fixture endpoint '+entry.path);
 };
 h.controller=createWorkerController(h.chrome,h.fetcher);h.request=(type,fields={})=>h.controller.handle(message('worker',type,fields));return h;
}
const load=(h,id=clientA)=>h.request('content.history',{clientRequestId:id,segmentId:'seg-A'});
const save=(h,loaded,fields={},id=clientB)=>h.request('content.save',{clientRequestId:id,loadToken:loaded.loadToken,segmentId:'seg-A',expectedEditVersion:loaded.history.edit_version,sourceText:'人工改稿',...fields});
const cancel=(h,id,loadToken)=>h.request('content.cancel',{clientRequestId:id,...(loadToken?{loadToken}:{})});

test('whole history is a detached whitelist with numeric revision IDs and no private metadata/storage writes',async()=>{
 const h=harness(),loaded=await load(h);assert.equal(loaded.sessionId,'session-A');assert.equal(loaded.tenantId,'tenant-A');assert.equal(loaded.clientRequestId,clientA);assert.equal(loaded.history.edit_version,0);
 assert.equal(loaded.history.machine.id,'seg-A');assert.equal(loaded.history.history[0].id,7);assert.equal(loaded.history.history[0].segment_id,'seg-A');
 for(const text of ['fixture-private-bearer','MUST-DISCARD','Untrusted fixture title'])assert.ok(!JSON.stringify(loaded).includes(text));
 assert.ok(!JSON.stringify(h.session.data).includes('合成粵語'));assert.ok(!JSON.stringify(h.local.data).includes('合成粵語'));
 loaded.history.machine.source_text='sidepanel local mutation';const result=await save(h,loaded);assert.equal(result.result.human_edit.source_text,'人工改稿');
 const post=h.log.find(r=>r.path.endsWith('/edits'));assert.deepEqual(JSON.parse(post.options.body),{expected_edit_version:0,source_text:'人工改稿'});assert.equal(post.options.headers['Idempotency-Key'],undefined);assert.equal(h.rawMachine.source_text,'合成粵語%_!+e\u0301');
});

test('a fresh read-only owner can load and search, but save needs separate current edit rights',async()=>{
 const h=harness();h.snapshot.permissions.edit=false;const loaded=await load(h);assert.ok(loaded.loadToken);
 await assert.rejects(save(h,loaded));assert.equal(h.log.filter(r=>r.path.endsWith('/edits')).length,0);
 const another=harness();another.snapshot.permissions.edit=false;const result=await another.request('content.search',{clientRequestId:clientA,query:'合成',offset:0});assert.equal(result.page.segments.length,1);
});

test('literal Unicode query survives URL encoding and page replacement without wildcard or plus rewriting',async()=>{
 const h=harness(),query='%_!+e\u0301𠮷';const value=await h.request('content.search',{clientRequestId:clientA,query,offset:50});
 assert.equal(value.page.q,query);assert.equal(value.page.offset,50);assert.equal(value.page.limit,50);
 const request=h.log.find(r=>r.path.endsWith('/search')),url=new URL(request.url);assert.equal(url.searchParams.get('q'),query);assert.equal(url.searchParams.get('limit'),'50');assert.equal(url.searchParams.get('offset'),'50');assert.ok(!request.url.includes('fixture-private-bearer'));
});

test('409 is one POST with no auto reload or retry and the old loaded capability cannot resubmit',async()=>{
 const h=harness(),loaded=await load(h);h.editVersion=1;
 await assert.rejects(save(h,loaded),{code:'content_conflict'});assert.equal(h.log.filter(r=>r.path.endsWith('/edits')).length,1);
 const count=h.log.length;await assert.rejects(save(h,loaded,{},clientC));assert.equal(h.log.filter(r=>r.path.endsWith('/edits')).length,1);assert.equal(h.log.length,count);
 assert.equal(h.log.filter(r=>r.path.endsWith('/history')).length,1);
});

test('fresh revocation after load denies save and never posts under stale UI owner hints',async()=>{
 const h=harness(),loaded=await load(h);h.snapshot.permissions.owner=false;
 await assert.rejects(save(h,loaded));assert.equal(h.log.filter(r=>r.path.endsWith('/edits')).length,0);
 const other=harness(),read=await load(other);other.snapshot.expires_at=1;await assert.rejects(save(other,read));assert.equal(other.log.filter(r=>r.path.endsWith('/edits')).length,0);
});

test('old scoped cancellation and old load token cannot erase or use a successor baseline',async()=>{
 const h=harness(),old=await load(h);await cancel(h,clientA,old.loadToken);const next=await load(h,clientB);await cancel(h,clientA,old.loadToken);
 await assert.rejects(save(h,old,{},clientC));const result=await save(h,next,{},clientC);assert.equal(result.result.edit_version,1);
 const restarted=createWorkerController(h.chrome,h.fetcher);await assert.rejects(restarted.handle(message('worker','content.save',{clientRequestId:clientA,loadToken:next.loadToken,segmentId:'seg-A',expectedEditVersion:1,sourceText:'retry'})));
});

test('late cancelled history cannot replace newer content; status-first current401 still clears its credential',async()=>{
 const h=harness(),gate=deferred(),entered=deferred();let first=true;
 h.intercept=async request=>{if(request.path.endsWith('/history')&&first){first=false;entered.resolve();return gate.promise;}};
 const old=load(h);const rejected=assert.rejects(old);await entered.promise;await cancel(h,clientA);
 const next=await load(h,clientB);gate.resolve(Response.json(h.history()));await rejected;const result=await save(h,next,{},clientC);assert.equal(result.result.edit_version,1);
 const authority=harness();authority.intercept=async r=>r.path.endsWith('/history')?new Response('private malformed401',{status:401}):undefined;
 await assert.rejects(load(authority),{code:'content_login_required'});assert.equal(authority.session.data.captionAuth,undefined);
});

test('old-credential401 cannot discard replacement account and resource denial does not globally log out bearer',async()=>{
 const h=harness(),gate=deferred(),entered=deferred();h.intercept=async r=>{if(r.path.endsWith('/history')){entered.resolve();return gate.promise;}};
 const request=load(h);const rejected=assert.rejects(request);await entered.promise;h.session.data.captionAuth={...h.session.data.captionAuth,token:'replacement',generation:'auth-B'};gate.resolve(new Response('old401',{status:401}));await rejected;assert.equal(h.session.data.captionAuth.token,'replacement');
 const denied=harness();denied.intercept=async r=>r.path.endsWith('/history')?new Response('raw private denied',{status:403}):undefined;await assert.rejects(load(denied));assert.equal(denied.session.data.captionAuth.token,'fixture-private-bearer');
});

test('invalid body types and serialized edit above64KiB reject before HTTP and do not corrupt machine text',async()=>{
 const h=harness(),loaded=await load(h),count=h.log.length;
 const value=message('worker','content.save',{clientRequestId:clientB,loadToken:loaded.loadToken,segmentId:'seg-A',expectedEditVersion:0,sourceText:'𠮷'.repeat(20000)});
 await assert.rejects(h.controller.handle(value));assert.equal(h.log.length,count);assert.equal(h.edits.length,0);
 for(const patch of [{expectedEditVersion:'0'},{expectedEditVersion:0.5},{sourceText:null},{reason:' '},{sourceText:undefined,translatedText:undefined,reason:'only reason'},{loadToken:'short'}])assert.equal(validMessage(message('worker','content.save',{clientRequestId:clientB,loadToken:loaded.loadToken,segmentId:'seg-A',expectedEditVersion:0,sourceText:'改',...patch}),'worker'),false);
});

test('cancel does not suppress late resource denial for the same selected credential and never targets a replacement',async()=>{
 for(const status of [403,404,410]){
  const h=harness(),loaded=await load(h),gate=deferred(),entered=deferred();
  h.intercept=async request=>{if(request.path.endsWith('/edits')){entered.resolve();return gate.promise;}};
  const pending=save(h,loaded);const rejected=assert.rejects(pending,problem=>status===403?problem.code==='content_forbidden':problem.code==='content_expired');
  await entered.promise;await cancel(h,clientB,loaded.loadToken);gate.resolve(new Response('private late denial',{status}));await rejected;
  assert.equal(h.session.data.captionAuth.token,'fixture-private-bearer');assert.equal(h.session.data.captionSelectedSession.permissions.read,false);
  await assert.rejects(save(h,loaded,{},clientC));
 }
 const h=harness(),loaded=await load(h),gate=deferred(),entered=deferred();
 h.intercept=async request=>{if(request.path.endsWith('/edits')){entered.resolve();return gate.promise;}};
 const pending=save(h,loaded);const rejected=assert.rejects(pending);await entered.promise;
 h.session.data.captionAuth={...h.session.data.captionAuth,token:'replacement',generation:'auth-B'};
 h.session.data.captionSelectedSession={...h.session.data.captionSelectedSession,authGeneration:'auth-B'};
 gate.resolve(new Response('old scope denial',{status:403}));await rejected;
 assert.equal(h.session.data.captionAuth.token,'replacement');assert.equal(h.session.data.captionSelectedSession.permissions.read,true);
});

test('content messages remain exact sidepanel capabilities without extra manifest powers',async()=>{
 const h=harness();let listener,handled=0;installMessageHandler({...h.chrome.runtime,onMessage:{addListener:fn=>{listener=fn;}}},'worker',v=>v.type==='track.renew'?'offscreen.html':'sidepanel.html',()=>{handled++;return null;});
 const request=message('worker','content.history',{clientRequestId:clientA,segmentId:'seg-A'});assert.equal(validMessage(request,'worker'),true);
 for(const sender of [{id:'external',url:h.chrome.runtime.getURL('sidepanel.html')},{id:h.chrome.runtime.id,url:h.chrome.runtime.getURL('offscreen.html')},{id:h.chrome.runtime.id,url:h.chrome.runtime.getURL('sidepanel.html'),tab:{id:1}}])assert.equal(listener(request,sender,()=>{}),false);
 assert.equal(handled,0);assert.equal(listener(request,{id:h.chrome.runtime.id,url:h.chrome.runtime.getURL('sidepanel.html')},()=>{}),true);await Promise.resolve();assert.equal(handled,1);
 const manifest=JSON.parse(await readFile(new URL('../../apps/chrome-extension/src/manifest.json',import.meta.url),'utf8'));assert.deepEqual(manifest.permissions,['tabCapture','offscreen','storage','sidePanel']);assert.equal(manifest.content_scripts,undefined);assert.equal(manifest.externally_connectable,undefined);
});
