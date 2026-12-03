/** Actual Worker/pure modules plus fake Chrome/fetch; no browser, listener or audio. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {createWorkerController} from '../../apps/chrome-extension/src/worker-core.mjs';
import {message,validMessage,installMessageHandler} from '../../apps/chrome-extension/src/messages.mjs';
const base='https://captions.example.test',A='request-A-000000000000000',B='request-B-000000000000000',C='request-C-000000000000000';
const clone=structuredClone,deferred=()=>{let resolve;const promise=new Promise(r=>resolve=r);return{promise,resolve};};
const area=initial=>{const data=clone(initial);return{data,get:async k=>({[k]:clone(data[k])}),set:async v=>Object.assign(data,clone(v)),remove:async k=>{delete data[k];}};};
function harness(){
 const rights={read:true,owner:true,edit:true,export:true,capture:false,control:false};
 const auth={base,token:'private-fixture-bearer',expiresAt:Date.now()+600000,generation:'auth-A',userId:'owner-A',tenantId:'tenant-A',workspace:{id:'tenant-A',name:'Fixture',role:'org_admin',version:1}};
 const session=area({captionAuth:auth,captionSelectedSession:{id:'session-A',title:'Synthetic title',state:'idle',completed:false,permissions:rights,base,authGeneration:'auth-A'}}),local=area({captionSettings:{base}});
 const h={session,local,log:[],intercept:null,roles:[{user_id:'member-A',role:'viewer',revoked:0,version:1}],glossary:{version:0,entries:null,content_hash:'a'.repeat(64),override:false,effective:{version:'tenant1/session0',entries:[{source:'鄧生',target:'邓先生'}],content_hash:'b'.repeat(64)},applies_to:'future_segments'},policy:{session_id:'session-A',retention_days:30,expires_at:null,version:5,completed:false,exists:true,expired:false,blocked:false,accessible:true,original_audio_stored:false,deletion_scope:'local_sqlite_content',needs_contract:['database_backups','exported_files','object_storage','physical_sqlite_erasure']}};
 h.snapshot={id:'session-A',tenant_id:'tenant-A',owner_id:'owner-A',title:'fixture',version:5,state:'idle',completed:false,expires_at:null,permissions:rights,tracks:[],segments:[]};
 h.chrome={storage:{session,local},runtime:{id:'fixture-extension',getURL:p=>'chrome-extension://fixture-extension/'+p,getContexts:async()=>[],sendMessage:async()=>({ok:true,data:{sources:[],events:[],drainConfirmed:true}})},permissions:{contains:async()=>true},offscreen:{closeDocument:async()=>{}},tabs:{query:async()=>[{id:1}]}};
 h.fetcher=async(url,options)=>{
  const path=new URL(url).pathname,request={path,url,options};h.log.push(request);if(h.intercept){const r=await h.intercept(request);if(r!==undefined)return r;}
  if(options.headers.Authorization!=='Bearer '+session.data.captionAuth?.token)return new Response('invalid auth',{status:401});
  if(path==='/v1/workspaces')return Response.json({workspaces:[session.data.captionAuth.workspace],active_tenant_id:session.data.captionAuth.tenantId});
  if(path==='/v1/sessions/session-A')return h.policy.expired?Response.json({error:{code:'content_expired'}},{status:410}):Response.json(h.snapshot);
  const card=path.split('/').at(-1);if(!['roles','glossary','retention'].includes(card))throw new Error('Unexpected fixture path '+path);
  if(options.method==='GET')return Response.json(card==='roles'?{roles:h.roles}:card==='glossary'?h.glossary:h.policy);
  const body=JSON.parse(options.body);let version=card==='roles'?(h.roles.find(r=>r.user_id===body.user_id&&r.role===body.role)?.version??0):card==='glossary'?h.glossary.version:h.policy.version;
  if(body.expected_version!==version)return Response.json({error:{code:'version_conflict'}},{status:409});
  if(card==='roles'){const row={user_id:body.user_id,role:body.role,revoked:body.revoked,version:version+1};h.roles=h.roles.filter(r=>r.user_id!==row.user_id||r.role!==row.role);h.roles.push({...row,revoked:row.revoked?1:0});return Response.json({role:row});}
  if(card==='glossary'){const inherited=body.entries===null,entries=inherited?[{source:'鄧生',target:'邓先生'}]:body.entries;h.glossary={version:version+1,entries:body.entries,content_hash:(inherited?'a':'c').repeat(64),override:!inherited,effective:{version:'tenant1/session'+(version+1),entries,content_hash:(inherited?'b':'c').repeat(64)},applies_to:'future_segments'};return Response.json(h.glossary);}
  h.policy={...h.policy,version:version+1,retention_days:body.retention_days,...(h.expireOnSave?{expires_at:1,expired:true,accessible:false}:{})};return Response.json(h.policy);
 };
 h.controller=createWorkerController(h.chrome,h.fetcher);h.request=(type,fields={})=>h.controller.handle(message('worker',type,fields));return h;
}
const load=(h,card,id=A)=>h.request('manage.'+card+'.load',{clientRequestId:id});
const save=(h,card,loaded,fields,id=B)=>h.request('manage.'+card+'.save',{clientRequestId:id,loadToken:loaded.loadToken,...fields});
const cancel=(h,id,token)=>h.request('manage.cancel',{clientRequestId:id,...(token?{loadToken:token}:{})});

test('role GET int wire survives pure revalidation; explicit confirmed save uses row CAS and actual Bool response',async()=>{
 const h=harness(),loaded=await load(h,'roles');assert.equal(loaded.document.roles[0].revoked,0);
 assert.ok(!JSON.stringify(loaded).includes('private-fixture-bearer'));assert.equal(loaded.sessionId,'session-A');
 const result=await save(h,'roles',loaded,{userId:'member-A',role:'viewer',revoked:true,expectedVersion:1,confirmed:true});
 assert.deepEqual(result.document.role,{user_id:'member-A',role:'viewer',revoked:true,version:2});
 const post=h.log.find(r=>r.options.method==='POST');assert.deepEqual(JSON.parse(post.options.body),{user_id:'member-A',role:'viewer',revoked:true,expected_version:1});assert.equal(post.options.headers['Idempotency-Key'],undefined);
 await assert.rejects(save(h,'roles',loaded,{userId:'member-A',role:'viewer',revoked:false,expectedVersion:2,confirmed:true},C));
});

test('glossary inheritance, explicit empty override and future-segment effective policy stay distinct',async()=>{
 const h=harness(),initial=await load(h,'glossary');assert.equal(initial.document.override,false);assert.equal(initial.document.entries,null);assert.equal(initial.document.effective.entries[0].source,'鄧生');
 const empty=await save(h,'glossary',initial,{entries:[],expectedVersion:0});assert.equal(empty.document.override,true);assert.deepEqual(empty.document.effective.entries,[]);assert.equal(empty.document.applies_to,'future_segments');
 const next=await load(h,'glossary',C);const inherited=await save(h,'glossary',next,{entries:null,expectedVersion:1},A);assert.equal(inherited.document.entries,null);assert.equal(inherited.document.effective.version,'tenant1/session2');
});

test('expired retention metadata loads without ever reading inaccessible content snapshot',async()=>{
 const h=harness();h.policy={...h.policy,expired:true,accessible:false,expires_at:1};h.snapshot.expires_at=1;
 const loaded=await load(h,'retention');assert.equal(loaded.document.expired,true);assert.equal(h.log.some(r=>r.path==='/v1/sessions/session-A'),false);
 await assert.rejects(save(h,'retention',loaded,{retentionDays:30,expectedVersion:5}));assert.equal(h.log.filter(r=>r.options.method==='POST').length,0);
});

test('valid policy shortening may immediately expire content while keeping a confirmed read-only receipt',async()=>{
 const h=harness(),loaded=await load(h,'retention');h.expireOnSave=true;
 const result=await save(h,'retention',loaded,{retentionDays:1,expectedVersion:5});assert.equal(result.document.version,6);assert.equal(result.document.retention_days,1);assert.equal(result.document.expired,true);
 assert.equal(h.session.data.captionAuth.token,'private-fixture-bearer');assert.equal(h.session.data.captionSelectedSession.permissions.read,false);
 const postIndex=h.log.findIndex(r=>r.options.method==='POST');assert.equal(h.log.slice(postIndex+1).some(r=>r.path==='/v1/sessions/session-A'),false);
});

test('stale CAS posts once and blocked token cannot silently resubmit or reload',async()=>{
 const h=harness(),loaded=await load(h,'glossary');h.glossary.version=1;
 await assert.rejects(save(h,'glossary',loaded,{entries:[],expectedVersion:0}),{code:'manage_conflict'});
 const n=h.log.length;await assert.rejects(save(h,'glossary',loaded,{entries:[],expectedVersion:0},C));assert.equal(h.log.length,n);assert.equal(h.log.filter(r=>r.options.method==='POST').length,1);
});

test('fresh owner and idle ended-track rules beat cached UI hints before any policy POST',async()=>{
 for(const mutation of [h=>h.snapshot.permissions={...h.snapshot.permissions,owner:false},h=>h.snapshot.state='live',h=>h.snapshot.tracks=[{id:'active-track',state:'active'}]]){
  const h=harness(),loaded=await load(h,'roles');mutation(h);await assert.rejects(save(h,'roles',loaded,{userId:'member-A',role:'viewer',revoked:true,expectedVersion:1,confirmed:true}));assert.equal(h.log.some(r=>r.options.method==='POST'),false);
 }
 const h=harness();h.snapshot.completed=true;const policy=await load(h,'retention');assert.equal((await save(h,'retention',policy,{retentionDays:0,expectedVersion:5})).document.retention_days,0);
});

test('old cancelled token and wrong-card save cannot erase a later baseline',async()=>{
 const h=harness(),first=await load(h,'roles');await cancel(h,A,first.loadToken);const next=await load(h,'glossary',B);await cancel(h,A,first.loadToken);
 await assert.rejects(save(h,'roles',first,{userId:'member-A',role:'viewer',revoked:true,expectedVersion:1,confirmed:true},C));
 const result=await save(h,'glossary',next,{entries:[],expectedVersion:0},C);assert.equal(result.document.version,1);
});

test('current status-first401 clears credentials without parsing body while old credential403 preserves successor',async()=>{
 const h=harness();h.intercept=async r=>r.path.endsWith('/roles')?new Response('malformed private401',{status:401}):undefined;
 await assert.rejects(load(h,'roles'),{code:'manage_login_required'});assert.equal(h.session.data.captionAuth,undefined);
 const old=harness(),gate=deferred(),entered=deferred();old.intercept=async r=>{if(r.path.endsWith('/roles')){entered.resolve();return gate.promise;}};
 const pending=load(old,'roles'),rejected=assert.rejects(pending);await entered.promise;
 old.session.data.captionAuth={...old.session.data.captionAuth,token:'replacement',generation:'auth-B'};old.session.data.captionSelectedSession.authGeneration='auth-B';gate.resolve(new Response('old denied',{status:403}));await rejected;
 assert.equal(old.session.data.captionAuth.token,'replacement');assert.equal(old.session.data.captionSelectedSession.permissions.read,true);
});

test('same-selected-scope resource denial after Cancel still cleans current private management state',async()=>{
 const h=harness(),loaded=await load(h,'roles'),gate=deferred(),entered=deferred();h.intercept=async r=>{if(r.options.method==='POST'){entered.resolve();return gate.promise;}};
 const pending=save(h,'roles',loaded,{userId:'member-A',role:'viewer',revoked:true,expectedVersion:1,confirmed:true}),rejected=assert.rejects(pending,{code:'manage_forbidden'});await entered.promise;await cancel(h,B,loaded.loadToken);
 gate.resolve(new Response('late resource denied',{status:403}));await rejected;assert.equal(h.session.data.captionAuth.token,'private-fixture-bearer');assert.equal(h.session.data.captionSelectedSession.permissions.owner,false);
});

test('strict message/sender whitelist adds no arbitrary API scope or body storage',async()=>{
 const h=harness();let listener,called=0;installMessageHandler({...h.chrome.runtime,onMessage:{addListener:f=>listener=f}},'worker',m=>m.type==='track.renew'?'offscreen.html':'sidepanel.html',()=>{called++;return null;});
 const request=message('worker','manage.glossary.load',{clientRequestId:A});assert.equal(validMessage(request,'worker'),true);
 for(const sender of [{id:'foreign',url:h.chrome.runtime.getURL('sidepanel.html')},{id:h.chrome.runtime.id,url:h.chrome.runtime.getURL('offscreen.html')},{id:h.chrome.runtime.id,url:h.chrome.runtime.getURL('sidepanel.html'),tab:{id:1}}])assert.equal(listener(request,sender,()=>{}),false);
 assert.equal(called,0);
 for(const extra of [{path:'/private'},{clientRequestId:A+'\n'}])assert.equal(validMessage({...request,...extra},'worker'),false);
 assert.equal(validMessage(message('worker','manage.roles.save',{clientRequestId:A,loadToken:B,userId:'member-A',role:'owner',revoked:true,expectedVersion:0,confirmed:true}),'worker'),false);
 const loaded=await load(h,'glossary');assert.ok(!JSON.stringify(h.session.data).includes('鄧生'));assert.ok(!JSON.stringify(h.local.data).includes(loaded.loadToken));
});
