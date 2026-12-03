/** Synthetic Worker/stream tests only: no browser, sockets, audio, SDK, models or services. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {createWorkerController} from '../../apps/chrome-extension/src/worker-core.mjs';
import {message,validMessage,safeError} from '../../apps/chrome-extension/src/messages.mjs';
import {CONTENT_ERRORS,validateHistory,validateSearch,validateSave,createEditPatch} from '../../apps/chrome-extension/src/transcript-content.mjs';
const base='http://127.0.0.1:18930',sid='session-A',seg='segment-A',client='client-request-0001',client2='client-request-0002',client3='client-request-0003',token='load-token-000001';
const clone=structuredClone,encoder=new TextEncoder(),turn=()=>new Promise(resolve=>setImmediate(resolve));
const deferred=()=>{let resolve;const promise=new Promise(yes=>{resolve=yes;});return {promise,resolve};};
const machine=(patch={})=>({id:seg,session_id:sid,segment_id:seg,track_id:'track-A',start_ms:0,end_ms:1200,source_text:'合成粵語',translated_text:'机器译文',revision:3,source_revision:2,is_final:true,model_profile_version:'synthetic:profile.1',translation_state:'complete',...patch});
const human=(patch={})=>({id:101,session_id:sid,segment_id:seg,edit_version:1,machine_revision:3,source_revision:2,source_text:'人审粵語',translated_text:null,reason:null,created_at:'2026-01-01 00:00:00',...patch});
const history=()=>({session_id:sid,segment_id:seg,machine:machine(),history:[machine({id:7,operation:'baseline',captured_at:'2026-01-01 00:00:00'})],human_edits:[],edit_version:0});
const decorated=(m=machine(),h=null)=>{const source=h?.source_text??m.source_text,translation=h?.translated_text??m.translated_text,version=h?.edit_version??0;return {...m,human_edit:h,edit_version:version,human_edit_version:version,effective_source_text:source,effective_translated_text:translation,reviewed_source_text:source,reviewed_translated_text:translation};};
const page=(query='合成',offset=0)=>({session_id:sid,q:query,limit:50,offset,segments:[decorated()]});
const saved=(patch={})=>({session_id:sid,segment_id:seg,edit_version:1,human_edit:human(),...patch});
function response(value,{status=200,headers={},raw,parts,gate,onRead}={}){
 const bytes=raw??encoder.encode(JSON.stringify(value)),chunks=parts??[bytes];let index=0;const metrics={read:0,cancel:0,json:0};
 const map=new Map(Object.entries({'content-type':'application/json',...headers}).map(([key,value])=>[key.toLowerCase(),value]));
 const reader={async read(){metrics.read++;onRead?.();if(gate)await gate.promise;return index<chunks.length?{done:false,value:chunks[index++]}:{done:true};},async cancel(){metrics.cancel++;},releaseLock(){}};
 return {status,ok:status>=200&&status<300,headers:{get:name=>map.get(name.toLowerCase())??null},body:{getReader:()=>reader,async cancel(){metrics.cancel++;}},async json(){metrics.json++;return JSON.parse(new TextDecoder().decode(bytes));},metrics};
}
const area=initial=>{const data=clone(initial),writes=[];return {data,writes,async get(key){return {[key]:clone(data[key])};},async set(value){writes.push(clone(value));Object.assign(data,clone(value));},async remove(key){writes.push({removed:key});delete data[key];}};};
function harness(){
 const workspace={id:'team-A',name:'Synthetic',role:'member'},auth={base,token:'fixture-private-token',generation:'auth-A',expiresAt:Date.now()+600000,userId:'user-A',tenantId:'team-A',workspace};
 const permissions={read:true,owner:true,edit:true,export:true,capture:false,control:false},selected={id:sid,title:'Synthetic',state:'completed',completed:true,permissions,base,authGeneration:'auth-A'};
 const session=area({captionAuth:auth,captionSelectedSession:selected}),local=area({}),log=[];
 const h={session,local,log,permission:true,exists:false,active:'team-A',snapshot:{...selected,tenant_id:'team-A',expires_at:null},history:history(),page:page(),saved:saved(),intercept:null,postStatus:201};
 const chrome={storage:{session,local},permissions:{async contains(){return h.permission;}},runtime:{getURL:path=>'chrome-extension://fixture/'+path,async getContexts(){return h.exists?[{}]:[];},async sendMessage(){throw new Error('audio must stay idle');}},offscreen:{async createDocument(){throw new Error('no audio');},async closeDocument(){h.exists=false;}}};
 const fetcher=async(url,options)=>{const parsed=new URL(url),entry={path:parsed.pathname,url,options};log.push(entry);if(h.intercept){const result=await h.intercept(entry);if(result!==undefined)return result;}if(entry.path==='/v1/workspaces')return response({workspaces:[workspace],active_tenant_id:h.active});if(entry.path==='/v1/sessions/'+sid)return response(h.snapshot);if(entry.path.endsWith('/history'))return response(h.history);if(entry.path.endsWith('/search'))return response({...h.page,q:parsed.searchParams.get('q'),offset:Number(parsed.searchParams.get('offset'))});if(entry.path.endsWith('/edits'))return response(h.saved,{status:h.postStatus});if(entry.path.endsWith('/transcript/export'))return response(null,{raw:encoder.encode('export fixture'),headers:{'content-type':'text/plain','x-result-version':'a'.repeat(64)}});throw new Error('unexpected fixture route');};
 h.chrome=chrome;h.fetcher=fetcher;h.controller=createWorkerController(chrome,fetcher);h.request=(type,fields={})=>h.controller.handle(message('worker',type,fields));return h;
}
const load=(h,id=client)=>h.request('content.history',{clientRequestId:id,segmentId:seg});
const search=(h,query='合成',offset=0)=>h.request('content.search',{clientRequestId:client2,query,offset});
const save=(h,meta,fields={},id=client2)=>h.request('content.save',{clientRequestId:id,loadToken:meta.loadToken,segmentId:seg,expectedEditVersion:meta.history.edit_version,sourceText:'人审粵語',...fields});
const cancel=(h,id=client,loadToken)=>h.request('content.cancel',{clientRequestId:id,...(loadToken===undefined?{}:{loadToken})});
const calls=(h,suffix)=>h.log.filter(row=>row.path.endsWith(suffix));
const bad=fn=>assert.throws(fn,problem=>CONTENT_ERRORS.includes(problem.code));

test('01 frozen messages accept only exact fields, complete safe ASCII IDs and actual bounded ints',()=>{
 for(const type of ['content.history','content.search','content.save','content.cancel']){const fields={clientRequestId:client,...(type==='content.history'?{segmentId:seg}:type==='content.search'?{query:'%_!+𠮷',offset:1000000}:type==='content.save'?{loadToken:token,segmentId:seg,expectedEditVersion:2147483646,translatedText:'人工'}:{loadToken:token})};assert.equal(validMessage(message('worker',type,fields),'worker'),true);for(const patch of [{url:base},{body:{}},{token:'secret'},{sessionId:sid},{tenantId:'team-A'}])assert.equal(validMessage(message('worker',type,{...fields,...patch}),'worker'),false);}
 for(const id of ['a'.repeat(15),'a'.repeat(129),'é'.repeat(16),'a'.repeat(16)+'\n','a'.repeat(16)+'\r','a'.repeat(16)+'/'])assert.equal(validMessage(message('worker','content.cancel',{clientRequestId:id}),'worker'),false);
 for(const id of [seg+'\n',seg+'\r',true,''])assert.equal(validMessage(message('worker','content.history',{clientRequestId:client,segmentId:id}),'worker'),false);
 for(const expectedEditVersion of ['0',true,NaN,Infinity,-1,0.1,2147483647])assert.equal(validMessage(message('worker','content.save',{clientRequestId:client,segmentId:seg,loadToken:token,sourceText:'改',expectedEditVersion}),'worker'),false);
});

test('02 text messages count Unicode scalars, reject controls/surrogates/coercion and preserve literal formatting',()=>{
 for(const sourceText of ['改\t\r\n\u200d','𠮷'.repeat(20000)])assert.equal(validMessage(message('worker','content.save',{clientRequestId:client,loadToken:token,segmentId:seg,expectedEditVersion:0,sourceText}),'worker'),true);
 for(const sourceText of [null,7,{},'\u200d','\uE000','  \t\n','x\u0000','x\u007f','x\ud800','𠮷'.repeat(20001)])assert.equal(validMessage(message('worker','content.save',{clientRequestId:client,loadToken:token,segmentId:seg,expectedEditVersion:0,sourceText}),'worker'),false);
 for(const query of ['',true,500,' '.repeat(500),'𠮷'.repeat(501),'x\u0001','x\udfff'])assert.equal(validMessage(message('worker','content.search',{clientRequestId:client,query,offset:0}),'worker'),false);
 for(const offset of [true,'0',-1,1.5,1000001])assert.equal(validMessage(message('worker','content.search',{clientRequestId:client,query:'literal',offset}),'worker'),false);
 assert.equal(validMessage(message('worker','content.save',{clientRequestId:client,loadToken:token,segmentId:seg,expectedEditVersion:0,reason:'only reason'}),'worker'),false);
});

test('03 pure history preserves server snake case, numeric history row IDs, explicit nulls and strips unknown secrets',()=>{
 const raw=history();raw.machine.secret='DROP';raw.private='DROP';raw.human_edits=[human({author_id:'DROP',lease:'DROP'})];raw.edit_version=1;const value=validateHistory(raw,sid,seg);assert.equal(value.machine.id,seg);assert.equal(value.history[0].id,7);assert.equal(value.human_edits[0].translated_text,null);assert.ok(!JSON.stringify(value).includes('DROP'));value.machine.source_text='local';assert.notEqual(raw.machine.source_text,'local');
});

test('04 machine validation rejects truthy bools numeric IDs bad timestamps revisions Unicode and sparse arrays',()=>{
 for(const patch of [{id:7},{id:seg+'\n'},{session_id:'other'},{segment_id:'other'},{track_id:'x\r'},{is_final:1},{is_final:false},{revision:'3'},{revision:2**53},{source_revision:4},{start_ms:-1},{end_ms:359999999+1},{start_ms:2,end_ms:1},{source_text:'x\ud800'},{translated_text:undefined},{source_text:'x\u0001'},{model_profile_version:'x\n'},{translation_state:'x\r'}]){const value=history();Object.assign(value.machine,patch);bad(()=>validateHistory(value,sid,seg));}
 const value=history();value.history=new Array(1);bad(()=>validateHistory(value,sid,seg));value.history=Array(201).fill(machine({id:7}));bad(()=>validateHistory(value,sid,seg));bad(()=>validateHistory(new Date(),sid,seg));
});

test('05 history enforces ascending unique row IDs and contiguous edit versions bounded by current revision',()=>{
 for(const change of [v=>{v.history=[machine({id:8}),machine({id:7})];},v=>{v.history=[machine({id:7}),machine({id:7})];},v=>{v.history=[machine({id:8,revision:4})];},v=>{v.human_edits=[human({edit_version:2})];v.edit_version=2;},v=>{v.human_edits=[human(),human({id:101,edit_version:2})];v.edit_version=2;},v=>{v.human_edits=[human({machine_revision:4})];v.edit_version=1;},v=>{v.human_edits=[human()];},v=>{v.human_edits=Array(201).fill(human());}]){const value=history();change(value);bad(()=>validateHistory(value,sid,seg));}
});

test('06 human rows require explicit nullable fields and meaningful Unicode while known null remains null',()=>{
 for(const patch of [{id:true},{source_text:null,translated_text:null},{source_text:'\u200d'},{source_text:'x\u0085'},{source_revision:4},{machine_revision:2**53},{reason:''},{translated_text:undefined},{reason:undefined}]){const value=history();value.human_edits=[human(patch)];value.edit_version=1;bad(()=>validateHistory(value,sid,seg));}
 const value=history();value.human_edits=[human({source_text:'e\u0301\u200d',reason:'理由\t\r\n'})];value.edit_version=1;assert.equal(validateHistory(value,sid,seg).human_edits[0].source_text,'e\u0301\u200d');
});

test('07 search validates exact q offset limit same session IDs, unique rows and decorated human fallback',()=>{
 const q='%_!+e\u0301𠮷',value=page(q,1000000);value.segments=[decorated(machine(),human())];const valid=validateSearch(value,sid,q,1000000);assert.equal(valid.q,q);assert.equal(valid.segments[0].effective_source_text,'人审粵語');assert.equal(valid.segments[0].effective_translated_text,'机器译文');
 for(const change of [v=>{v.q=q.normalize('NFC');},v=>{v.limit='50';},v=>{v.offset='1000000';},v=>{v.segments.push(clone(v.segments[0]));},v=>{v.segments[0].session_id='other';},v=>{v.segments[0].effective_translated_text='forged';},v=>{v.segments[0].reviewed_source_text='forged';},v=>{v.segments[0].human_edit_version=true;},v=>{v.segments=new Array(1);}]){const badPage=clone(value);change(badPage);bad(()=>validateSearch(badPage,sid,q,1000000));}
});

test('08 save validator requires exactly expected plus one, actual integer versions and immutable human row scope',()=>{
 assert.equal(validateSave(saved(),sid,seg,0).edit_version,1);
 for(const value of [saved({edit_version:'1'}),saved({edit_version:true}),saved({edit_version:2}),saved({human_edit:human({edit_version:2})}),saved({human_edit:human({session_id:'other'})}),saved({human_edit:human({source_text:null})})])bad(()=>validateSave(value,sid,seg,0));
 bad(()=>validateSave(saved(),sid,seg,true));bad(()=>validateSave(saved(),sid,seg,2147483647));
 const max=saved({edit_version:2147483647,human_edit:human({edit_version:2147483647})});assert.equal(validateSave(max,sid,seg,2147483646).edit_version,2147483647);
});

test('09 edit patch follows latest nullable human override, changed-only fields and never normalizes drafts',()=>{
 const value=history();value.human_edits=[human()];value.edit_version=1;
 assert.deepEqual(createEditPatch(value,'人审粵語','新译文','理由'),{expected_edit_version:1,translated_text:'新译文',reason:'理由'});
 assert.deepEqual(createEditPatch(value,'e\u0301\u200d',undefined),{expected_edit_version:1,source_text:'e\u0301\u200d'});
 assert.throws(()=>createEditPatch(value,'人审粵語','机器译文','理由'),{code:'content_unchanged'});bad(()=>createEditPatch(value,null,'新译文'));bad(()=>createEditPatch(value,'修改','机器译文',' '.repeat(2)));
});

test('10 raw/projected payload caps fail closed and never truncate whole history',()=>{
 const value=history();value.untrusted='x'.repeat(8*1024*1024);assert.throws(()=>validateHistory(value,sid,seg),{code:'content_too_large'});
 const large=history();large.machine.revision=200;large.history=Array.from({length:200},(_,i)=>machine({id:i+1,source_text:'𠮷'.repeat(20000),translated_text:'𠮷'.repeat(20000),revision:i+1,source_revision:1}));assert.throws(()=>validateHistory(large,sid,seg),{code:'content_too_large'});
});

test('11 history envelope is exact bounded detached memory-only and normal status does not invalidate baseline',async()=>{
 const h=harness(),value=await load(h);assert.deepEqual(Object.keys(value).sort(),['clientRequestId','loadToken','sessionId','tenantId','expiresAtMs','history'].sort());assert.ok(value.expiresAtMs<=Date.now()+300000);assert.match(value.loadToken,/^[A-Za-z0-9_-]{16,128}$/);value.history.machine.source_text='UI forged';
 await h.request('status');const result=await save(h,value);assert.deepEqual(Object.keys(result).sort(),['clientRequestId','sessionId','tenantId','loadToken','result'].sort());assert.deepEqual(JSON.parse(calls(h,'/edits')[0].options.body),{expected_edit_version:0,source_text:'人审粵語'});assert.ok(!JSON.stringify(h.session.data).includes('合成粵語'));assert.ok(!JSON.stringify(h.local.data).includes('合成粵語'));await cancel(h);
});

test('12 selection only never LAST; explicit identity TTL host grant RUN and offscreen required before fetch',async()=>{
 for(const [change,codes] of [[h=>{delete h.session.data.captionSelectedSession;h.session.data.captionLastRun={id:sid};},['content_selection_required']],[h=>{delete h.session.data.captionAuth.userId;},['content_scope_changed']],[h=>{h.session.data.captionAuth.expiresAt=Date.now()-1;},['content_login_required']],[h=>{h.permission=false;},['content_permission_required']],[h=>{h.session.data.captionRun={id:sid};},['content_busy']],[h=>{h.exists=true;},['content_busy']]]){const h=harness();change(h);await assert.rejects(load(h),problem=>codes.includes(problem.code));assert.equal(h.log.length,0);}
});

test('13 fresh owner/read mandatory, save edit extra; cached false does not deny initial load',async()=>{
 for(const permissions of [{read:false,owner:true,edit:true},{read:true,owner:false,edit:true},{read:1,owner:true,edit:true}]){const h=harness();h.snapshot.permissions=permissions;await assert.rejects(load(h),{code:'content_forbidden'});assert.equal(calls(h,'/history').length,0);}
 const h=harness();h.session.data.captionSelectedSession.permissions={read:false,owner:false,edit:false};h.snapshot.permissions.edit=false;const value=await load(h);await assert.rejects(save(h,value),{code:'content_forbidden'});assert.equal(calls(h,'/edits').length,0);await search(h);await cancel(h,client2);
});

test('14 before and after snapshot validate tenant session expiry and late readowner or edit revocation',async()=>{
 for(const patch of [{id:'other'},{tenant_id:'other'},{expires_at:undefined},{expires_at:'9999999999'},{expires_at:-1},{expires_at:Date.now()/1000-1}]){const h=harness();Object.assign(h.snapshot,patch);await assert.rejects(load(h),problem=>CONTENT_ERRORS.includes(problem.code));assert.equal(calls(h,'/history').length,0);}
 const h=harness();h.intercept=entry=>{if(entry.path.endsWith('/history'))h.snapshot.permissions.owner=false;};await assert.rejects(load(h),{code:'content_forbidden'});
 const s=harness(),meta=await load(s);s.intercept=entry=>{if(entry.path.endsWith('/edits'))s.snapshot.permissions.edit=false;};await assert.rejects(save(s,meta),{code:'content_forbidden'});assert.equal(calls(s,'/edits').length,1);
});

test('15 literal search percent underscore exclamation plus combining characters has exact fixed GET page50',async()=>{
 const h=harness(),meta=await load(h),q='%_!+e\u0301𠮷',value=await search(h,q,1000000);assert.deepEqual(Object.keys(value).sort(),['clientRequestId','sessionId','tenantId','page'].sort());const url=new URL(calls(h,'/search')[0].url);assert.equal(url.searchParams.get('q'),q);assert.equal(url.searchParams.get('offset'),'1000000');assert.equal(url.searchParams.get('limit'),'50');assert.equal(value.page.q,q);await assert.rejects(save(h,meta),{code:'content_reload_required'});
});

test('16 saved wire omits forged unchanged fields and >65536 actual UTF8 rejects before any save HTTP',async()=>{
 const h=harness(),meta=await load(h);await save(h,meta,{sourceText:h.history.machine.source_text,translatedText:'修改译文'});assert.deepEqual(JSON.parse(calls(h,'/edits')[0].options.body),{expected_edit_version:0,translated_text:'修改译文'});
 const big=harness(),loaded=await load(big),count=big.log.length;await assert.rejects(save(big,loaded,{sourceText:'𠮷'.repeat(17000)}),{code:'content_too_large'});assert.equal(big.log.length,count);assert.equal(calls(big,'/edits').length,0);await cancel(big);
});

test('17 conflict timeout malformed201 and successful201 consume baseline; one attempt no optimistic success',async()=>{
 for(const mode of ['conflict','malformed','uncertain','success']){const h=harness(),meta=await load(h);if(mode==='conflict')h.postStatus=409;if(mode==='malformed')h.saved.edit_version=9;if(mode==='uncertain')h.intercept=entry=>{if(entry.path.endsWith('/edits'))throw new Error('private transport');};
 if(mode==='success')assert.equal((await save(h,meta)).result.edit_version,1);else await assert.rejects(save(h,meta),problem=>CONTENT_ERRORS.includes(problem.code));const count=h.log.length;await assert.rejects(save(h,meta,{},client3),{code:'content_reload_required'});assert.equal(h.log.length,count);assert.equal(calls(h,'/edits').length,1);assert.equal(calls(h,'/history').length,1);const wire=calls(h,'/edits')[0].options;assert.equal(wire.headers['Idempotency-Key'],undefined);assert.equal(wire.cache,'no-store');assert.equal(wire.credentials,'omit');assert.equal(wire.redirect,'error');await cancel(h);}
});

test('18 current401 cleanup is status-first even cancelled while old credential401 never logs out successor',async()=>{
 for(const newer of [false,true]){const h=harness(),gate=deferred(),entered=deferred();const denied=response(null,{status:401,raw:encoder.encode('private invalidJSON')});h.intercept=async entry=>{if(entry.path.endsWith('/history')){entered.resolve();return gate.promise;}};const pending=load(h),rejected=assert.rejects(pending,problem=>['content_login_required','content_cancelled'].includes(problem.code));await entered.promise;await cancel(h);if(newer)h.session.data.captionAuth={...h.session.data.captionAuth,token:'new-token',generation:'auth-B'};gate.resolve(denied);await rejected;assert.equal(denied.metrics.read,0);assert.equal(denied.metrics.json,0);assert.equal(h.session.data.captionAuth?.token,newer?'new-token':undefined);}
});

test('19 dedicated reader rejects MIME encodings lengths and fatal UTF8 without generic json or raw errors',async()=>{
 for(const options of [{headers:{'content-type':'application/json; charset=latin1'}},{headers:{'content-type':'application/json, application/json'}},{headers:{'content-encoding':'gzip'}},{headers:{'content-encoding':1}},{headers:{'content-length':1}},{headers:{'content-length':'01'}},{headers:{'content-length':'1'}},{headers:{'content-length':String(8*1024*1024+1)}},{raw:new Uint8Array([0xc3,0x28])},{raw:new Uint8Array([0xe2,0x82])}]){const h=harness(),reply=response(h.history,options);h.intercept=entry=>entry.path.endsWith('/history')?reply:undefined;await assert.rejects(load(h),problem=>CONTENT_ERRORS.includes(problem.code));assert.equal(reply.metrics.json,0);assert.ok(reply.metrics.cancel>0);}
 const h=harness(),payload=encoder.encode(JSON.stringify(h.history)),at=payload.findIndex(part=>part>=0xe0),reply=response(null,{parts:[payload.slice(0,at+1),payload.slice(at+1)]});h.intercept=entry=>entry.path.endsWith('/history')?reply:undefined;const meta=await load(h);assert.equal(meta.history.machine.source_text,'合成粵語');await cancel(h);
});

test('20 cancellation nonce cannot clear active save/new load and foreign load token cannot steal baseline',async()=>{
 const h=harness(),old=await load(h),next=await load(h,client2);assert.equal((await cancel(h,client,old.loadToken)).cancelled,false);await assert.rejects(save(h,old),{code:'content_reload_required'});
 const gate=deferred(),entered=deferred();h.intercept=async entry=>{if(entry.path.endsWith('/edits')){entered.resolve();await gate.promise;}};const pending=save(h,next,{},client3);await entered.promise;assert.equal((await cancel(h,client2,next.loadToken)).cancelled,false);assert.equal((await cancel(h,client3,'foreign-load-token-0001')).cancelled,false);gate.resolve();assert.equal((await pending).result.edit_version,1);await cancel(h,client2,next.loadToken);
});

test('21 late cancelled payload cannot overwrite successor and the TTL is finite at auth/content minimum',async()=>{
 const h=harness(),gate=deferred(),entered=deferred();let first=true;h.intercept=async entry=>{if(entry.path.endsWith('/history')&&first){first=false;entered.resolve();return gate.promise;}};const pending=load(h),rejected=assert.rejects(pending,{code:'content_cancelled'});await entered.promise;await cancel(h);const next=await load(h,client2);gate.resolve(response(h.history));await rejected;assert.equal((await save(h,next,{},client3)).result.edit_version,1);await cancel(h,client2);
 const bounded=harness();bounded.snapshot.expires_at=(Date.now()+45000)/1000;bounded.session.data.captionAuth.expiresAt=Date.now()+30000;const loaded=await load(bounded);assert.ok(loaded.expiresAtMs<=bounded.session.data.captionAuth.expiresAt);await cancel(bounded);
});

test('22 read/export are mutually busy; export invalidates baseline without modifying exporter semantics',async()=>{
 const h=harness(),meta=await load(h),receipt=await h.request('export.prepare',{clientRequestId:client,format:'txt',edition:'machine'});await assert.rejects(save(h,meta),{code:'content_reload_required'});await load(h,client2);await assert.rejects(h.request('export.authorize',{clientRequestId:client,receiptId:receipt.receiptId}),{code:'export_receipt_invalid'});
 const gate=deferred(),entered=deferred();h.intercept=async entry=>{if(entry.path.endsWith('/history')){entered.resolve();return gate.promise;}};const pending=load(h,client3),rejected=assert.rejects(pending);await entered.promise;await assert.rejects(h.request('export.prepare',{clientRequestId:client,format:'txt',edition:'machine'}),{code:'export_busy'});await assert.rejects(search(h),{code:'content_busy'});await cancel(h,client3);gate.resolve(response(h.history));await rejected;
});

test('23 normal current snapshot revocation synchronously clears loaded baseline and worker restart requires reload',async()=>{
 for(const permission of ['read','owner','edit']){const h=harness(),meta=await load(h);h.snapshot.permissions[permission]=false;await h.request('snapshot');const count=h.log.length;await assert.rejects(save(h,meta),{code:'content_reload_required'});assert.equal(h.log.length,count);}
 const h=harness(),meta=await load(h),fresh=createWorkerController(h.chrome,h.fetcher);await assert.rejects(fresh.handle(message('worker','content.save',{clientRequestId:client,segmentId:seg,expectedEditVersion:0,loadToken:meta.loadToken,sourceText:'新草稿'})),{code:'content_reload_required'});await cancel(h);
});

test('24 finite errors, Stop and new identity invalidate without transcript persistence or caption polling nonce coupling',async()=>{
 for(const code of CONTENT_ERRORS)assert.equal(safeError({code}),code);for(const code of ['content_raw_private','content_conflict\n','private-token'])assert.equal(safeError({code}),'operation_failed');assert.ok(Object.isFrozen(CONTENT_ERRORS));
 const h=harness(),meta=await load(h);await h.request('stop.all');await assert.rejects(save(h,meta),{code:'content_reload_required'});assert.equal(calls(h,'/edits').length,0);assert.equal(h.log.some(entry=>entry.path.includes('provider')||entry.path.includes('tracks')),false);assert.ok(!JSON.stringify(h.session.writes).includes('合成粵語'));assert.ok(!JSON.stringify(h.local.writes).includes('合成粵語'));
 await turn();
});
