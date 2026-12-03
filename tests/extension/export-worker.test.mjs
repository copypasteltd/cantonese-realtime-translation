import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {createWorkerController} from '../../apps/chrome-extension/src/worker-core.mjs';
import {message,validMessage,safeError,installMessageHandler} from '../../apps/chrome-extension/src/messages.mjs';
import {EXPORT_MIMES,EXPORT_MAX_BYTES,EXPORT_CHUNK_BYTES,EXPORT_ERRORS} from '../../apps/chrome-extension/src/transcript-export.mjs';
const base='http://127.0.0.1:18930',clientRequestId='client-request-0001',version='a'.repeat(64),secret='PRIVATE_TRANSCRIPT_粤语';
const turn=()=>new Promise(resolve=>setImmediate(resolve));
const deferred=()=>{let resolve;const promise=new Promise(yes=>{resolve=yes;});return {promise,resolve};};
const encoder=new TextEncoder(),bytes=value=>typeof value==='string'?encoder.encode(value):value;
const area=initial=>{const data=structuredClone(initial),writes=[];return {data,writes,async get(key){return {[key]:structuredClone(data[key])};},async set(value){writes.push(structuredClone(value));Object.assign(data,structuredClone(value));},async remove(key){writes.push({removed:key});delete data[key];}};};
function reply(body,{status=200,mime='application/json',headers={},fragments,gate,onRead,onCancel}={}){
  const payload=bytes(body),parts=fragments??[payload];let index=0,reads=0,cancelled=0,opened=0;
  const map=new Map(Object.entries({'Content-Type':mime,...headers}).map(([key,value])=>[key.toLowerCase(),value]));
  const reader={async read(){reads++;onRead?.(reads);if(gate)await gate.promise;if(index>=parts.length)return {done:true};return {done:false,value:parts[index++]};},async cancel(){cancelled++;onCancel?.();},releaseLock(){}};
  return {ok:status===200,status,headers:{get:name=>map.get(name.toLowerCase())??null},body:{getReader(){opened++;return reader;},async cancel(){cancelled++;onCancel?.();}},json:async()=>JSON.parse(new TextDecoder().decode(payload)),metrics:()=>({reads,cancelled,opened})};
}
const json=(value,options={})=>reply(JSON.stringify(value),options);
function harness(){
  const workspace={id:'team-A',name:'Alpha',role:'member'},auth={base,token:'token-private-A',generation:'auth-A',expiresAt:Date.now()+600000,userId:'user-A',tenantId:'team-A',workspace};
  const selected={id:'session-A',title:'Fixture title',state:'completed',completed:true,permissions:{read:true,export:true,capture:false,control:false},base,authGeneration:'auth-A',createdByExtension:false};
  const session=area({captionAuth:auth,captionSelectedSession:selected}),local=area({}),log=[];
  const h={session,local,log,permission:true,exists:false,activeTenant:'team-A',snapshot:{id:'session-A',tenant_id:'team-A',title:'Fixture title',state:'completed',completed:true,permissions:{read:true,export:true,capture:false,control:false},expires_at:null},intercept:null,exportOptions:{},payload:secret};
  const chrome={storage:{session,local},permissions:{async contains(){return h.permission;}},runtime:{id:'ours',getURL:path=>'chrome-extension://ours/'+path,async getContexts(){return h.exists?[{}]:[];},async sendMessage(value){log.push({offscreen:value.type});return {ok:true,data:{sources:[],events:[],drainConfirmed:true}};}},offscreen:{async createDocument(){log.push({createDocument:true});h.exists=true;},async closeDocument(){log.push({closeDocument:true});h.exists=false;}},tabs:{async query(){return [{id:7}];}},tabCapture:{async getMediaStreamId(){log.push({audio:true});return 'unused-stream';}}};
  const fetcher=async(url,options)=>{
    const parsed=new URL(url),entry={path:parsed.pathname,search:parsed.search,options};log.push(entry);
    if(h.intercept){const intercepted=await h.intercept(entry);if(intercepted!==undefined)return intercepted;}
    if(entry.path==='/v1/workspaces')return json({workspaces:[workspace,{id:'team-B',name:'Beta',role:'member'}],active_tenant_id:h.activeTenant});
    if(entry.path==='/v1/sessions/session-A')return json(h.snapshot);
    if(entry.path.endsWith('/transcript/export'))return reply(h.payload,{mime:EXPORT_MIMES[parsed.searchParams.get('format')],headers:{'X-Result-Version':version},...h.exportOptions});
    if(entry.path==='/v1/auth/client-login')return json({access_token:'new-login-token',expires_in:300,user:{id:'user-B'},tenant:{id:'team-B',name:'Beta'}});
    if(entry.path==='/v1/sessions'&&options.method==='POST')return json({session:h.snapshot});
    if(entry.path==='/v1/capabilities')return json({provider_ready:false});
    return json({error:{code:'private-secret'}},{status:404});
  };
  Object.assign(h,{chrome,fetcher,controller:createWorkerController(chrome,fetcher)});return h;
}
const request=(h,type,fields={})=>h.controller.handle(message('worker',type,fields));
const prepare=(h,fields={})=>request(h,'export.prepare',{clientRequestId,format:'txt',edition:'machine',...fields});
const cancel=(h,meta)=>request(h,'export.cancel',{clientRequestId:meta?.clientRequestId??clientRequestId,...(meta?.receiptId?{receiptId:meta.receiptId}:{})});
const authorize=(h,meta)=>request(h,'export.authorize',{clientRequestId:meta.clientRequestId,receiptId:meta.receiptId});
const chunk=(h,meta,permit,offset=0)=>request(h,'export.chunk',{clientRequestId:meta.clientRequestId,receiptId:meta.receiptId,permitId:permit.permitId,offset});
const commit=(h,meta,permit)=>request(h,'export.commit',{clientRequestId:meta.clientRequestId,receiptId:meta.receiptId,permitId:permit.permitId});
const calls=(h,path)=>h.log.filter(item=>item.path===path);
const exportCalls=h=>h.log.filter(item=>item.path?.endsWith('/transcript/export'));
async function ready(h){const meta=await prepare(h),permit=await authorize(h,meta);return {meta,permit};}
async function readAll(h,meta,permit){let offset=0;const parts=[];while(true){const frame=await chunk(h,meta,permit,offset);parts.push(Buffer.from(frame.base64,'base64'));if(frame.done)return Buffer.concat(parts);offset=frame.nextOffset;}}

test('export messages enforce exact whitelist, ASCII identifier lengths, eight enum combinations and offset bounds',()=>{
  const receiptId='receipt-request-0001',permitId='permit-request-0001';
  for(const format of Object.keys(EXPORT_MIMES))for(const edition of ['machine','reviewed'])assert.equal(validMessage(message('worker','export.prepare',{clientRequestId,format,edition}),'worker'),true);
  for(const type of ['export.authorize','export.chunk','export.commit','export.cancel']){const fields={clientRequestId,receiptId,...(['export.chunk','export.commit'].includes(type)?{permitId}:{}),...(type==='export.chunk'?{offset:0}:{})};assert.equal(validMessage(message('worker',type,fields),'worker'),true);assert.equal(validMessage(message('worker',type,{...fields,token:'SECRET'}),'worker'),false);}
  for(const id of ['', 'x'.repeat(15),'x'.repeat(129),'a'.repeat(16)+'\n','a'.repeat(16)+'\r','é'.repeat(16),'a'.repeat(16)+'/'])assert.equal(validMessage(message('worker','export.prepare',{clientRequestId:id,format:'txt',edition:'machine'}),'worker'),false);
  for(const id of ['a'.repeat(16),'z'.repeat(128)])assert.equal(validMessage(message('worker','export.prepare',{clientRequestId:id,format:'txt',edition:'machine'}),'worker'),true);
  for(const offset of [-1,0.5,NaN,Infinity,'0',EXPORT_MAX_BYTES+1])assert.equal(validMessage(message('worker','export.chunk',{clientRequestId,receiptId,permitId,offset}),'worker'),false);
  for(const patch of [{format:'html'},{edition:'owner'},{url:base},{sessionId:'session-A'},{preview:true},{auth:'SECRET'},{receiptId}])assert.equal(validMessage(message('worker','export.prepare',{clientRequestId,format:'txt',edition:'machine',...patch}),'worker'),false);
});

test('exact sidepanel routing is retained; offscreen/content/external cannot export; safe errors are finite',async()=>{
  const h=harness();let listener,executions=0;installMessageHandler({...h.chrome.runtime,onMessage:{addListener:fn=>{listener=fn;}}},'worker',value=>value.type==='track.renew'?'offscreen.html':'sidepanel.html',()=>{executions++;});
  const value=message('worker','export.prepare',{clientRequestId,format:'txt',edition:'machine'});
  for(const sender of [{id:'ours',url:h.chrome.runtime.getURL('offscreen.html')},{id:'other',url:h.chrome.runtime.getURL('sidepanel.html')},{id:'ours',url:h.chrome.runtime.getURL('sidepanel.html'),tab:{id:1}},{id:'ours',url:h.chrome.runtime.getURL('sidepanel.html?x')}])assert.equal(listener(value,sender,()=>{}),false);
  assert.equal(listener(value,{id:'ours',url:h.chrome.runtime.getURL('sidepanel.html')},()=>{}),true);await turn();assert.equal(executions,1);
  for(const code of EXPORT_ERRORS)assert.equal(safeError({code}),code);for(const code of ['export_PRIVATE_SECRET',secret,'export_forbidden\n'])assert.equal(safeError({code}),'operation_failed');
});

test('all eight format editions round-trip exact bytes with canonical metadata and no audio/provider/control calls',async()=>{
  for(const format of Object.keys(EXPORT_MIMES))for(const edition of ['machine','reviewed']){
    const h=harness(),meta=await prepare(h,{format,edition});
    assert.deepEqual(Object.keys(meta).sort(),['receiptId','clientRequestId','sessionId','tenantId','format','edition','mime','filename','bytes','payloadSha256','resultVersion','expiresAtMs'].sort());
    assert.match(meta.receiptId,/^[a-f0-9-]{36}$/);assert.equal(meta.mime,EXPORT_MIMES[format]);assert.equal(meta.filename,'transcript-session-A-'+edition+'.'+format);assert.equal(meta.bytes,bytes(secret).length);assert.equal(meta.payloadSha256,createHash('sha256').update(secret).digest('hex'));assert.equal(meta.resultVersion,version);assert.ok(Number.isSafeInteger(meta.expiresAtMs));assert.ok(!JSON.stringify(meta).includes(secret));
    const permit=await authorize(h,meta);assert.deepEqual(Object.keys(permit).sort(),['receiptId','permitId','authorizedUntilMs'].sort());assert.ok(permit.authorizedUntilMs<=Date.now()+5000);
    assert.equal((await readAll(h,meta,permit)).toString(),secret);const result=await commit(h,meta,permit);assert.equal(result.payloadSha256,meta.payloadSha256);assert.equal(result.resultVersion,meta.resultVersion);assert.equal(result.authorizedUntilMs,permit.authorizedUntilMs);assert.equal(result.clientRequestId,undefined);
    await assert.rejects(commit(h,meta,permit),{code:'export_receipt_invalid'});assert.equal(exportCalls(h).length,1);assert.equal(calls(h,'/v1/sessions/session-A').length,4);assert.equal(h.log.some(item=>item.audio||item.offscreen||item.createDocument||item.path==='/v1/capabilities'||item.options?.method!=='GET'),false);
    for(const entry of h.log.filter(item=>item.path)){assert.equal(entry.options.credentials,'omit');assert.equal(entry.options.redirect,'error');assert.equal(entry.options.cache,'no-store');assert.equal(entry.options.body,undefined);assert.ok(!entry.path.includes('token'));}
  }
});

test('no selected SCOPE never uses LAST or auto-creates; legacy/unsafe identities fail closed',async()=>{
  for(const change of [h=>{delete h.session.data.captionSelectedSession;h.session.data.captionLastRun={id:'session-A',base,authGeneration:'auth-A'};},h=>{delete h.session.data.captionAuth.tenantId;},h=>{h.session.data.captionSelectedSession.id='session-A\n';},h=>{h.session.data.captionAuth.tenantId='team-A\n';}]){const h=harness();change(h);await assert.rejects(prepare(h),problem=>['export_selection_required','export_scope_changed'].includes(problem.code));assert.equal(h.log.length,0);}
});

test('fresh read and export permissions are explicit; cached UI hints cannot grant or deny authority',async()=>{
  for(const patch of [{read:false,export:true},{read:true,export:false},{read:1,export:true},{read:true,export:'true'}]){const h=harness();h.snapshot.permissions=patch;await assert.rejects(prepare(h),{code:'export_forbidden'});assert.equal(exportCalls(h).length,0);}
  const h=harness();h.session.data.captionSelectedSession.permissions={read:false,export:false};const meta=await prepare(h);await cancel(h,meta);assert.equal(exportCalls(h).length,1);
});

test('fresh snapshot IDs tenant expiry presence and finite safe bounds fail closed, completed owner is allowed',async()=>{
  for(const patch of [{id:'wrong'},{tenant_id:'other'},{expires_at:undefined},{expires_at:'9999999999'},{expires_at:'Infinity'},{expires_at:-1},{expires_at:2**53},{expires_at:Date.now()/1000-1}]){const h=harness();Object.assign(h.snapshot,patch);await assert.rejects(prepare(h),problem=>['export_scope_changed','export_invalid_response','export_content_expired'].includes(problem.code));assert.equal(exportCalls(h).length,0);}
  const h=harness();h.snapshot.expires_at=Number.MAX_SAFE_INTEGER;const meta=await prepare(h);await cancel(h,meta);
});

test('prepare performs fresh authority after payload and rejects late read/export revocation or content expiry',async()=>{
  for(const patch of [{permissions:{read:true,export:false}},{expires_at:0},{tenant_id:'other'}]){const h=harness();h.intercept=entry=>{if(entry.path.endsWith('/transcript/export'))Object.assign(h.snapshot,patch);};await assert.rejects(prepare(h),problem=>EXPORT_ERRORS.includes(problem.code));assert.equal(exportCalls(h).length,1);}
});

test('host revocation expired auth RUN offscreen and pending scope mutation reject export without stopping audio',async()=>{
  for(const change of [h=>{h.permission=false;},h=>{h.session.data.captionAuth.expiresAt=Date.now()-1;},h=>{h.session.data.captionRun={id:'session-A',drainConfirmed:true};},h=>{h.exists=true;}]){const h=harness();change(h);await assert.rejects(prepare(h),problem=>['export_permission_required','export_login_required','export_busy'].includes(problem.code));assert.equal(h.log.length,0);}
  const h=harness(),gate=deferred();h.intercept=async entry=>{if(entry.path==='/v1/auth/client-login')await gate.promise;};const login=request(h,'login',{email:'x@example.test',password:'fixture'});await turn();await assert.rejects(prepare(h),{code:'export_busy'});gate.resolve();await login;
});

test('strict MIME/version/identity encoding reject folded duplicate and injected headers before reading',async()=>{
  for(const options of [{mime:'text/html'},{mime:'text/plain; charset=latin1'},{mime:'text/plain, text/plain'},{mime:'text/plain; charset=utf-8\n'},{mime:'text/plain; charset=utf-8; x=1'},{headers:{'X-Result-Version':version+', '+version}},{headers:{'X-Result-Version':version.toUpperCase()}},{headers:{'X-Result-Version':version+'\n'}},{headers:{'X-Result-Version':''}},{headers:{'X-Result-Version':version,'Content-Encoding':'gzip'}},{headers:{'X-Result-Version':version,'Content-Encoding':'identity,identity'}}]){
    const h=harness(),response=reply(secret,{mime:'text/plain',headers:{'X-Result-Version':version},...options});h.intercept=entry=>entry.path.endsWith('/transcript/export')?response:undefined;await assert.rejects(prepare(h),{code:'export_invalid_response'});assert.equal(response.metrics().reads,0);assert.ok(response.metrics().cancelled>=1);
  }
  for(const mime of ['text/plain; charset=UTF-8','text/plain;charset="utf-8"','text/plain']){const h=harness();h.exportOptions={mime};const meta=await prepare(h);await cancel(h,meta);}
});

test('Content-Length declared and actual caps reject oversized inconsistent or malformed bodies incrementally',async()=>{
  for(const length of [String(EXPORT_MAX_BYTES+1),'01','-1','NaN','1,1','1\n','0','999']){const h=harness();h.exportOptions={headers:{'X-Result-Version':version,'Content-Length':length}};await assert.rejects(prepare(h),problem=>['export_invalid_response','export_too_large'].includes(problem.code));}
  const h=harness();h.payload=new Uint8Array(EXPORT_MAX_BYTES+1).fill(65);await assert.rejects(prepare(h),{code:'export_too_large'});
});

test('exact 8MiB payload is accepted and each response frame is at most 32KiB bounded base64 without fetch',async()=>{
  const h=harness();h.payload=new Uint8Array(EXPORT_MAX_BYTES).fill(65);const {meta,permit}=await ready(h),count=h.log.length;
  const first=await chunk(h,meta,permit,0);assert.equal(first.nextOffset,EXPORT_CHUNK_BYTES);assert.equal(first.totalBytes,EXPORT_MAX_BYTES);assert.equal(first.base64.length,43692);assert.ok(JSON.stringify(first).length<44500);assert.equal(first.done,false);assert.equal(h.log.length,count);await cancel(h,meta);
});

test('fatal UTF8 detects invalid and truncated sequences but accepts a multibyte codepoint split between reader frames',async()=>{
  for(const payload of [new Uint8Array([0xc3,0x28]),new Uint8Array([0xe7,0xb2])]){const h=harness();h.payload=payload;await assert.rejects(prepare(h),{code:'export_invalid_response'});}
  const h=harness(),payload=bytes('粤语');h.exportOptions={fragments:[payload.subarray(0,1),payload.subarray(1,4),payload.subarray(4)]};const {meta,permit}=await ready(h);assert.equal((await readAll(h,meta,permit)).toString(),'粤语');await commit(h,meta,permit);
});

test('zero-byte files return one empty done chunk; chunks are strictly sequential and commit cannot skip reading',async()=>{
  const h=harness();h.payload='';const {meta,permit}=await ready(h);assert.deepEqual(await chunk(h,meta,permit),{receiptId:meta.receiptId,permitId:permit.permitId,offset:0,nextOffset:0,totalBytes:0,base64:'',done:true});await commit(h,meta,permit);
  const incomplete=harness(),a=await ready(incomplete);await assert.rejects(commit(incomplete,a.meta,a.permit),{code:'export_incomplete'});
  for(const offset of [1,EXPORT_CHUNK_BYTES]){const invalid=harness(),a=await ready(invalid);await assert.rejects(chunk(invalid,a.meta,a.permit,offset),{code:'export_offset_invalid'});}
  const replay=harness(),b=await ready(replay);await chunk(replay,b.meta,b.permit);await assert.rejects(chunk(replay,b.meta,b.permit),{code:'export_offset_invalid'});
});

test('receipt/client/permit mismatches cannot access data and a foreign cancel cannot invalidate current receipt',async()=>{
  const h=harness(),{meta,permit}=await ready(h);assert.deepEqual(await request(h,'export.cancel',{clientRequestId:'other-client-0001',receiptId:meta.receiptId}),{cancelled:false});
  await assert.rejects(authorize(h,{...meta,clientRequestId:'other-client-0001'}),{code:'export_receipt_invalid'});await assert.rejects(authorize(h,{...meta,receiptId:'other-receipt-0001'}),{code:'export_receipt_invalid'});
  assert.equal((await chunk(h,meta,permit)).done,true);await commit(h,meta,permit);
  const other=harness(),a=await ready(other);await assert.rejects(chunk(other,a.meta,{permitId:'other-permit-0001'}),{code:'export_permit_invalid'});
});

test('authorize is fresh and rotates its single permit, restarting read offset; revoke before authorize fails',async()=>{
  const h=harness(),{meta,permit}=await ready(h);await chunk(h,meta,permit);const next=await authorize(h,meta);assert.notEqual(next.permitId,permit.permitId);assert.equal((await chunk(h,meta,next)).offset,0);await commit(h,meta,next);
  const denied=harness(),receipt=await prepare(denied);denied.snapshot.permissions.export=false;await assert.rejects(authorize(denied,receipt),{code:'export_forbidden'});
});

test('commit performs fresh authoritative GET and revocation denies terminal return even after every byte read',async()=>{
  const h=harness(),{meta,permit}=await ready(h);await readAll(h,meta,permit);h.snapshot.permissions.export=false;await assert.rejects(commit(h,meta,permit),{code:'export_forbidden'});await assert.rejects(authorize(h,meta),{code:'export_receipt_invalid'});
});

test('permit and receipt expiry deadlines bound actual auth/content lifetime and survive no worker restart',async t=>{
  t.mock.timers.enable({apis:['setTimeout','Date'],now:100000});const h=harness();h.session.data.captionAuth.expiresAt=102500;h.snapshot.expires_at=101.75;const {meta,permit}=await ready(h);assert.equal(permit.authorizedUntilMs,101750);t.mock.timers.tick(1750);await assert.rejects(chunk(h,meta,permit),problem=>['export_content_expired','export_permit_expired'].includes(problem.code));
  const expired=harness(),receipt=await prepare(expired);t.mock.timers.tick(60000);await assert.rejects(authorize(expired,receipt),{code:'export_receipt_invalid'});
  const restarted=harness(),saved=await prepare(restarted);restarted.controller=createWorkerController(restarted.chrome,restarted.fetcher);await assert.rejects(authorize(restarted,saved),{code:'export_receipt_invalid'});await cancel({...restarted,controller:createWorkerController(restarted.chrome,restarted.fetcher)},saved);
});

test('host identity SCOPE RUN and offscreen are rechecked before chunks with no server fetch per frame',async()=>{
  for(const change of [h=>{h.permission=false;},h=>{h.session.data.captionAuth.generation='changed';},h=>{h.session.data.captionSelectedSession.id='changed';},h=>{h.session.data.captionRun={id:'session-A'};},h=>{h.exists=true;}]){const h=harness(),{meta,permit}=await ready(h),count=h.log.length;change(h);await assert.rejects(chunk(h,meta,permit),problem=>EXPORT_ERRORS.includes(problem.code));assert.equal(h.log.length,count);}
});

test('scope actions invalidate synchronously before await; unchanged status reconciliation leaves receipt intact',async()=>{
  for(const type of ['sessions.select','sessions.create','login','logout','configure','start.mic','start.tab','workspaces.select']){
    const h=harness(),meta=await prepare(h),fields={ 'sessions.select':{sessionId:'session-A'},'sessions.create':{title:'New title',scenario:'meeting'},login:{email:'fixture@example.test',password:'fixture'},configure:{base},'start.tab':{tabId:7},'workspaces.select':{tenantId:'team-A'}}[type]??{};
    const changing=request(h,type,fields).catch(()=>{});await assert.rejects(authorize(h,meta),{code:'export_receipt_invalid'});await changing;
  }
  const h=harness(),meta=await prepare(h);await request(h,'status');const permit=await authorize(h,meta);await readAll(h,meta,permit);await commit(h,meta,permit);
});

test('known current snapshot permission revocation invalidates an issued permit before more chunks without fetching per chunk',async()=>{
  for(const key of ['read','export']){
    const h=harness(),{meta,permit}=await ready(h);h.snapshot.permissions[key]=false;
    const snapshot=await request(h,'snapshot');assert.equal(snapshot.permissions[key],false);const count=h.log.length;
    await assert.rejects(chunk(h,meta,permit),{code:'export_receipt_invalid'});assert.equal(h.log.length,count);assert.equal(h.session.data.captionSelectedSession.permissions[key],false);
  }
});

test('external active workspace changes synchronize existing workspaceList auth and clear stale export selection',async()=>{
  const h=harness(),meta=await prepare(h);h.activeTenant='team-B';await assert.rejects(authorize(h,meta),problem=>['export_scope_changed','export_cancelled'].includes(problem.code));assert.equal(h.session.data.captionAuth.tenantId,'team-B');assert.equal(h.session.data.captionSelectedSession,undefined);assert.notEqual(h.session.data.captionAuth.generation,'auth-A');
});

test('cancelled late prepare cannot touch successor; old 403 only tombstones matching current scope and no bearer logout',async()=>{
  const h=harness(),gate=deferred();let intercepted=false;h.intercept=async entry=>{if(entry.path.endsWith('/transcript/export')&&!intercepted){intercepted=true;await gate.promise;return json({secret},{status:403});}};
  const pending=prepare(h),rejected=assert.rejects(pending,{code:'export_cancelled'});await turn();await cancel(h);const next=await prepare(h,{clientRequestId:'client-request-0002'});gate.resolve();await rejected;assert.equal(h.session.data.captionAuth.token,'token-private-A');assert.deepEqual(await cancel(h,{clientRequestId,receiptId:'old-receipt-0001'}),{cancelled:false});const permit=await authorize(h,next);await readAll(h,next,permit);await commit(h,next,permit);
  const denied=harness();denied.intercept=entry=>entry.path.endsWith('/transcript/export')?json({private:secret},{status:403}):undefined;await assert.rejects(prepare(denied),{code:'export_forbidden'});assert.equal(denied.session.data.captionAuth.token,'token-private-A');assert.equal(denied.session.data.captionSelectedSession.permissions.export,false);
});

test('status-first 401 clears current credentials before body access even after cancellation, not a newer login',async()=>{
  for(const newer of [false,true]){
    const h=harness(),gate=deferred();let intercepted=false,bodyRead=false;h.intercept=async entry=>{if(entry.path.endsWith('/transcript/export')&&!intercepted){intercepted=true;await gate.promise;return {status:401,ok:false,get headers(){bodyRead=true;assert.fail('headers after 401');},body:{async cancel(){}},json(){bodyRead=true;assert.fail('body after 401');}};}};
    const pending=prepare(h),failed=assert.rejects(pending,problem=>['export_login_required','export_cancelled'].includes(problem.code));await turn();await cancel(h);if(newer)await request(h,'login',{email:'new@example.test',password:'fixture'});gate.resolve();await failed;await turn();assert.equal(bodyRead,false);assert.equal(h.session.data.captionAuth?.token,newer?'new-login-token':undefined);if(!newer)assert.equal(h.session.data.captionSelectedSession,undefined);
  }
});

test('bounded fetch timeout cancels reader; cancelled late chunks never leak and export content never enters storage/status',async t=>{
  t.mock.timers.enable({apis:['setTimeout']});const h=harness(),gate=deferred(),opened=deferred();const stalled=reply(secret,{mime:'text/plain',headers:{'X-Result-Version':version},gate,onRead:()=>opened.resolve()});h.intercept=entry=>entry.path.endsWith('/transcript/export')?stalled:undefined;
  const pending=prepare(h),failed=assert.rejects(pending,{code:'export_timeout'});await opened.promise;t.mock.timers.tick(12000);await failed;assert.ok(stalled.metrics().cancelled>=1);gate.resolve();await turn();
  const clean=harness(),{meta,permit}=await ready(clean);await readAll(clean,meta,permit);const state=await request(clean,'status');assert.ok(!JSON.stringify({session:clean.session.data,local:clean.local.data,writes:clean.session.writes,state}).includes(secret));await commit(clean,meta,permit);assert.ok(!JSON.stringify(clean.session.writes).includes(meta.receiptId));
});
