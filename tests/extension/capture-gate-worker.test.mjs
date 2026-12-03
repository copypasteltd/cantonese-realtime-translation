/** Synthetic source/mock evidence only: no listeners, browser, audio or real network. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createWorkerController} from '../../apps/chrome-extension/src/worker-core.mjs';
import {validateCaptureGate,CAPTURE_GATE_ERRORS} from '../../apps/chrome-extension/src/capture-gate.mjs';
import {message,validMessage,installMessageHandler,safeError} from '../../apps/chrome-extension/src/messages.mjs';
const base='https://captions.example.test',sid='session-A',A='gate-request-A-00000000',B='gate-request-B-00000000',C='gate-request-C-00000000',D='gate-request-D-00000000';
const clone=structuredClone,encoder=new TextEncoder(),turn=()=>new Promise(resolve=>setImmediate(resolve));
const deferred=()=>{let resolve;const promise=new Promise(done=>{resolve=done;});return {promise,resolve};};
const document=(paused=false,version=0,session_id=sid)=>({session_id,paused,version,scope:'new_tracks_only',requires_explicit_start:true,applies_after_all_tracks_ended:true});
const area=initial=>{const data=clone(initial),writes=[];return {data,writes,get:async key=>({[key]:clone(data[key])}),set:async value=>{writes.push(clone(value));Object.assign(data,clone(value));},remove:async key=>{writes.push({removed:key});delete data[key];}};};
function response(value,{status=200,headers={},chunks,raw}={}){
  const bytes=raw??encoder.encode(JSON.stringify(value)),parts=chunks??[bytes],metrics={read:0,cancel:0,json:0};let index=0;
  const map=new Map(Object.entries({'content-type':'application/json',...headers}).map(([key,v])=>[key.toLowerCase(),v]));
  const reader={async read(){metrics.read++;return index<parts.length?{done:false,value:parts[index++]}:{done:true};},async cancel(){metrics.cancel++;},releaseLock(){}};
  return {status,ok:status===200,headers:{get:key=>map.get(key.toLowerCase())??null},body:{getReader:()=>reader,async cancel(){metrics.cancel++;}},async json(){metrics.json++;return JSON.parse(new TextDecoder().decode(bytes));},metrics};
}
function harness(){
  const workspace={id:'tenant-A',name:'Synthetic workspace',role:'member'},auth={base,token:'fixture-private-bearer',generation:'auth-A',expiresAt:Date.now()+600000,userId:'controller-A',tenantId:workspace.id,workspace};
  const rights={read:true,control:true,owner:false,capture:false,edit:false,export:false},selected={id:sid,title:'Synthetic',state:'idle',completed:false,expires_at:null,capture_paused:false,permissions:rights,base,authGeneration:auth.generation};
  const session=area({captionAuth:auth,captionSelectedSession:selected}),local=area({captionSettings:{base}}),h={session,local,workspace,log:[],document:document(),granted:true,offscreen:false,sourceRequests:0,sourceStops:0,intercept:null,snapshot:{...selected,tenant_id:workspace.id,tracks:[{id:'track-A',state:'ended'}],segments:[],version:91}};
  h.chrome={storage:{session,local},permissions:{contains:async()=>h.granted},runtime:{id:'own',getURL:path=>'chrome-extension://own/'+path,getContexts:async()=>h.offscreen?[{}]:[],sendMessage:async value=>{if(value.type==='offscreen.stopAll')h.sourceStops++;else h.sourceRequests++;return {ok:true,data:{sources:[],events:[],drainConfirmed:true}};}},offscreen:{createDocument:async()=>{h.sourceRequests++;throw new Error('No physical capture permitted in mock');},closeDocument:async()=>{h.offscreen=false;}},tabs:{query:async()=>[{id:7}]},tabCapture:{getMediaStreamId:async()=>{h.sourceRequests++;throw new Error('No physical source in mock');}}};
  h.fetcher=async(url,options)=>{
    const entry={url,path:new URL(url).pathname,options};h.log.push(entry);if(h.intercept){const r=await h.intercept(entry);if(r!==undefined)return r;}
    if(entry.path==='/v1/sessions/'+sid+'/capture-gate'){
      if(options.method==='GET')return response(h.document);
      const body=JSON.parse(options.body);h.document=document(body.paused,body.expected_version+1);h.snapshot.capture_paused=body.paused;h.snapshot.permissions.capture=!body.paused;return response(h.document);
    }
    if(entry.path==='/v1/workspaces')return response({workspaces:[h.workspace],active_tenant_id:h.workspace.id});
    if(entry.path==='/v1/sessions/'+sid)return response(h.snapshot);
    if(entry.path==='/v1/sessions')return response({sessions:[h.snapshot]});
    if(entry.path==='/v1/capabilities')return response({provider_ready:false});
    if(entry.path==='/v1/auth/logins')return response({logins:[],limit:50,next_after:null,scope:'account_credentials',device_identity:'not_attested'});
    throw new Error('Unexpected synthetic route');
  };
  h.controller=createWorkerController(h.chrome,h.fetcher);h.request=(type,fields={})=>h.controller.handle(message('worker',type,fields));return h;
}
const load=(h,id=A)=>h.request('captureGate.load',{clientRequestId:id});
const save=(h,loaded,paused=true,id=B,extra={})=>h.request('captureGate.save',{clientRequestId:id,loadToken:loaded.loadToken,paused,expectedVersion:loaded.document.version,confirmed:true,...extra});
const cancel=(h,id=A,loadToken)=>h.request('captureGate.cancel',{clientRequestId:id,...(loadToken===undefined?{}:{loadToken})});
const gateCalls=h=>h.log.filter(row=>row.path.endsWith('/capture-gate'));

test('01 pure exact six-field gate validates zero/MAX versions, actual Bool, strict SID and detached projection',()=>{
  const input=document(),out=validateCaptureGate(input,sid);assert.deepEqual(out,input);assert.notEqual(out,input);assert.deepEqual(validateCaptureGate(out,sid),out);
  assert.equal(validateCaptureGate(document(true,Number.MAX_SAFE_INTEGER),sid).version,Number.MAX_SAFE_INTEGER);
  for(const patch of [{session_id:'other'},{paused:0},{paused:'false'},{version:true},{version:'0'},{version:-1},{version:0.1},{version:Number.MAX_SAFE_INTEGER+1},{scope:'live_pause'},{requires_explicit_start:1},{applies_after_all_tracks_ended:false},{token:'private'}])assert.throws(()=>validateCaptureGate({...input,...patch},sid),{code:'gate_invalid_response'});
  for(const key of Object.keys(input)){const bad={...input};delete bad[key];assert.throws(()=>validateCaptureGate(bad,sid),{code:'gate_invalid_response'});}
  for(const id of ['',sid+'\n','粤语','x'.repeat(129)])assert.throws(()=>validateCaptureGate(document(false,0,id),id),{code:'gate_invalid_response'});
});
test('02 frozen message fields, source routing, IDs, confirmation and finite errors fail closed',async()=>{
  const messages=[message('worker','captureGate.load',{clientRequestId:A}),message('worker','captureGate.save',{clientRequestId:B,loadToken:C,paused:true,expectedVersion:0,confirmed:true}),message('worker','captureGate.cancel',{clientRequestId:A})];
  for(const value of messages)assert.equal(validMessage(value,'worker'),true);
  for(const value of [{...messages[0],sessionId:sid},{...messages[0],clientRequestId:'short'},{...messages[0],clientRequestId:A+'\n'},{...messages[1],expectedVersion:true},{...messages[1],expectedVersion:Number.MAX_SAFE_INTEGER},{...messages[1],expectedVersion:'0'},{...messages[1],confirmed:1},{...messages[1],paused:1},{...messages[1],paused:undefined},{...messages[1],loadToken:'wrong'},{...messages[2],document:document()}])assert.equal(validMessage(value,'worker'),false);
  let listener,handled=0;const runtime={id:'own',getURL:p=>'chrome-extension://own/'+p,onMessage:{addListener:fn=>{listener=fn;}}};installMessageHandler(runtime,'worker','sidepanel.html',async()=>{handled++;return {};});
  for(const sender of [{id:'other',url:runtime.getURL('sidepanel.html')},{id:'own',url:runtime.getURL('offscreen.html')},{id:'own',tab:{id:1},url:runtime.getURL('sidepanel.html')}]){let reply;assert.equal(listener(messages[0],sender,r=>{reply=r;}),false);assert.equal(reply.error,'invalid_extension_message');}
  assert.equal(handled,0);assert.equal((await new Promise(resolve=>listener(messages[0],{id:'own',url:runtime.getURL('sidepanel.html')},resolve))).ok,true);
  for(const code of [...CAPTURE_GATE_ERRORS,'session_capture_paused'])assert.equal(safeError({code}),code);assert.equal(safeError(new Error('server private details')),'operation_failed');
});
test('03 explicit load only calls gate endpoint: controller not owner, capture=false and paused=true are controllable',async()=>{
  const h=harness();h.session.data.captionSelectedSession.capture_paused=true;h.document=document(true,7);assert.equal(h.log.length,0);
  const loaded=await load(h);assert.deepEqual(Object.keys(loaded).sort(),['clientRequestId','document','expiresAtMs','loadToken','sessionId','tenantId'].sort());assert.deepEqual(loaded.document,h.document);assert.equal(loaded.sessionId,sid);assert.equal(loaded.tenantId,'tenant-A');assert.ok(loaded.expiresAtMs<=Date.now()+300000);assert.ok(loaded.expiresAtMs<=h.session.data.captionAuth.expiresAt);
  assert.deepEqual(h.log.map(r=>r.path),['/v1/sessions/'+sid+'/capture-gate']);assert.equal(h.sourceRequests,0);assert.equal(h.sourceStops,0);assert.deepEqual(h.session.writes,[]);assert.deepEqual(h.local.writes,[]);assert.ok(!JSON.stringify(loaded).includes('fixture-private-bearer'));await cancel(h,A,loaded.loadToken);
});
test('04 selected account/tenant/host and idle local resources are mandatory, not LAST or org-admin role',async()=>{
  const variants=[['gate_scope_changed',h=>{delete h.session.data.captionSelectedSession;h.session.data.captionLastRun={id:sid};}],['gate_login_required',h=>{delete h.session.data.captionAuth;}],['gate_scope_changed',h=>{h.session.data.captionAuth.tenantId='bad\n';}],['gate_permission_required',h=>{h.granted=false;}],['gate_busy',h=>{h.session.data.captionRun={id:sid};}],['gate_busy',h=>{h.offscreen=true;}],['gate_forbidden',h=>{h.session.data.captionSelectedSession.permissions.control=false;h.session.data.captionAuth.workspace.role='org_admin';}],['gate_forbidden',h=>{h.session.data.captionSelectedSession.permissions.read=false;}],['gate_expired',h=>{h.session.data.captionSelectedSession.expires_at=1;}],['gate_invalid_response',h=>{delete h.session.data.captionSelectedSession.expires_at;}]];
  for(const [code,patch]of variants){const h=harness();patch(h);await assert.rejects(load(h),{code});assert.equal(h.log.length,0);assert.equal(h.sourceRequests,0);assert.equal(h.sourceStops,0);}
  const completed=harness();completed.session.data.captionSelectedSession.completed=true;const loaded=await load(completed);await assert.rejects(save(completed,loaded),{code:'gate_busy'});assert.equal(gateCalls(completed).length,1);await cancel(completed,A,loaded.loadToken);
});
test('05 save uses exactly loaded independent version once; success stores only Bool and never grants capture or auto starts',async()=>{
  const h=harness();h.document=document(false,4);const loaded=await load(h),result=await save(h,loaded);assert.deepEqual(result,{clientRequestId:B,loadToken:loaded.loadToken,sessionId:sid,tenantId:'tenant-A',document:document(true,5)});
  const post=h.log[1];assert.deepEqual(JSON.parse(post.options.body),{expected_version:4,paused:true,confirmed:true});assert.equal(post.options.cache,'no-store');assert.equal(post.options.credentials,'omit');assert.equal(post.options.redirect,'error');assert.equal(post.options.headers.Accept,'application/json');assert.equal(post.options.headers['Content-Type'],'application/json');assert.equal(post.options.headers['Idempotency-Key'],undefined);assert.ok(encoder.encode(post.options.body).length<=4096);
  assert.equal(h.session.data.captionSelectedSession.capture_paused,true);assert.equal(h.session.data.captionSelectedSession.permissions.capture,false);assert.ok(!JSON.stringify(h.session.writes).includes(loaded.loadToken));assert.ok(!JSON.stringify(h.session.writes).includes('requires_explicit_start'));assert.equal(h.log.length,2);assert.equal(h.sourceRequests,0);
  await assert.rejects(save(h,loaded,false,C),{code:'gate_reload_required'});const newer=await load(h,C);const resumed=await save(h,newer,false,D);assert.deepEqual(resumed.document,document(false,6));assert.equal(h.session.data.captionSelectedSession.permissions.capture,false);assert.equal(h.log.length,4);
  await h.request('snapshot');assert.equal(h.session.data.captionSelectedSession.permissions.capture,true);assert.equal(h.sourceRequests,0);
});
test('06 conflicts uncertain failure and mismatched successful receipts consume POST without retry or hidden GET',async()=>{
  const cases=[['gate_conflict',()=>response(null,{status:409})],['gate_failed',()=>{throw new Error('private network body');}],['gate_invalid_response',()=>response(document(false,1))],['gate_invalid_response',()=>response(document(true,2))],['gate_invalid_response',()=>response({...document(true,1),token:'private'})]];
  for(const [code,reply]of cases){const h=harness(),loaded=await load(h);h.intercept=async r=>r.options.method==='POST'?reply():undefined;await assert.rejects(save(h,loaded),{code});await assert.rejects(save(h,loaded,true,C),{code:'gate_reload_required'});assert.equal(h.log.length,2);assert.equal(h.session.data.captionSelectedSession.capture_paused,false);assert.equal(h.session.writes.length,0);}
});
test('07 wrong token/version and old Cancel are rejected before erasing a newer loaded baseline',async()=>{
  const h=harness(),old=await load(h);await cancel(h,A,old.loadToken);const newer=await load(h,B);assert.deepEqual(await cancel(h,A,old.loadToken),{cancelled:false});await assert.rejects(save(h,old,true,C),{code:'gate_reload_required'});await assert.rejects(save(h,newer,true,C,{expectedVersion:1}),{code:'gate_reload_required'});assert.equal(h.log.length,2);assert.deepEqual((await save(h,newer,true,D)).document,document(true,1));
  const untouched=harness(),card=await load(untouched);card.document.version=30;await assert.rejects(save(untouched,card),{code:'gate_reload_required'});card.document.version=0;assert.equal((await save(untouched,card)).document.version,1);
});
test('08 memory baseline expires at auth/content/five-minute minimum and binds every credential/scope field',async()=>{
  const realNow=Date.now;let now=realNow();Date.now=()=>now;
  try{for(const ttl of ['auth','content','five']){const h=harness();if(ttl==='auth')h.session.data.captionAuth.expiresAt=now+10000;if(ttl==='content')h.session.data.captionSelectedSession.expires_at=(now+7000)/1000;const loaded=await load(h);assert.equal(loaded.expiresAtMs,now+(ttl==='auth'?10000:ttl==='content'?7000:300000));now=loaded.expiresAtMs+1;await assert.rejects(save(h,loaded),{code:'gate_reload_required'});assert.equal(h.log.length,1);await cancel(h,A,loaded.loadToken);}}
  finally{Date.now=realNow;}
  for(const field of ['token','generation','userId','expiresAt','tenantId','base']){const h=harness(),loaded=await load(h);h.session.data.captionAuth[field]=field==='expiresAt'?Date.now()+700000:'changed-'+field;await assert.rejects(save(h,loaded),err=>CAPTURE_GATE_ERRORS.includes(err.code));assert.equal(h.log.length,1);await cancel(h,A,loaded.loadToken);}
  const h=harness(),loaded=await load(h);const restarted=createWorkerController(h.chrome,h.fetcher);await assert.rejects(restarted.handle(message('worker','captureGate.save',{clientRequestId:B,loadToken:loaded.loadToken,paused:true,expectedVersion:0,confirmed:true})),{code:'gate_reload_required'});await cancel(h,A,loaded.loadToken);
});
test('09 current401 wins Cancel and SID change before body and clears credential; old account401 cannot clear successor',async()=>{
  for(const change of ['cancel','sid']){const h=harness(),entered=deferred(),wait=deferred();let bodyTouched=false;h.intercept=async()=>{entered.resolve();await wait.promise;return {status:401,ok:false,get headers(){bodyTouched=true;throw new Error('must not parse');},body:{cancel:async()=>{}}};};const pending=load(h);await entered.promise;if(change==='cancel')assert.equal((await cancel(h,A)).cancelled,true);else h.session.data.captionSelectedSession.id='new-SID';wait.resolve();await assert.rejects(pending,{code:'gate_login_required'});assert.equal(bodyTouched,false);assert.equal(h.session.data.captionAuth,undefined);assert.equal(h.session.data.captionSelectedSession,undefined);await h.controller.stopAll({cancel:false,complete:false});assert.equal(h.log.length,1);}
  for(const field of ['token','generation','userId','expiresAt','base']){const h=harness(),entered=deferred(),wait=deferred();h.intercept=async()=>{entered.resolve();await wait.promise;return response(null,{status:401});};const pending=load(h);await entered.promise;h.session.data.captionAuth[field]=field==='expiresAt'?Date.now()+700000:'new-'+field;wait.resolve();await assert.rejects(pending,{code:'gate_scope_changed'});assert.ok(h.session.data.captionAuth);assert.equal(h.session.writes.length,0);}
});
test('10 currentresource403404410 wins cancellation/newer nonce but old resource denial never clears successor',async()=>{
  for(const [status,code]of [[403,'gate_forbidden'],[404,'gate_scope_changed'],[410,'gate_expired']]){
    const h=harness(),entered=deferred(),wait=deferred();let touched=false;h.intercept=async()=>{entered.resolve();await wait.promise;return {status,ok:false,get headers(){touched=true;throw new Error('no body');},body:{cancel:async()=>{}}};};const pending=load(h);await entered.promise;await cancel(h,A);h.intercept=null;const newer=await load(h,B);wait.resolve();await assert.rejects(pending,{code});assert.equal(touched,false);assert.ok(h.session.data.captionAuth);assert.equal(h.session.data.captionSelectedSession.permissions.read,false);await assert.rejects(save(h,newer,true,C),{code:'gate_reload_required'});
    const old=harness(),started=deferred(),release=deferred();old.intercept=async()=>{started.resolve();await release.promise;return response(null,{status});};const op=load(old);await started.promise;old.session.data.captionSelectedSession.id='new-SID';release.resolve();await assert.rejects(op,{code:'gate_scope_changed'});assert.equal(old.session.data.captionSelectedSession.permissions.read,true);assert.equal(old.session.writes.length,0);
  }
});
test('11 normal status and same-scope metadata polling preserve gate baseline; current read/control/expiry loss invalidates',async()=>{
  const h=harness(),loaded=await load(h);await h.request('status');h.snapshot.title='Ordinary metadata update';h.snapshot.version=199;await h.request('snapshot');assert.equal(gateCalls(h).length,1);assert.equal((await save(h,loaded)).document.version,1);
  for(const patch of [{permissions:{read:false,control:true}},{permissions:{read:true,control:false}},{expires_at:1}]){const x=harness(),card=await load(x);Object.assign(x.snapshot,patch);await x.request('snapshot');await assert.rejects(save(x,card),{code:'gate_reload_required'});assert.equal(gateCalls(x).length,1);}
});
test('12 gate busy interlocks other private operations and exclusive mutations; Stop and Logout remain cancellation escapes',async()=>{
  const h=harness(),entered=deferred(),wait=deferred();h.intercept=async()=>{entered.resolve();await wait.promise;return response(document());};const pending=load(h);await entered.promise;
  for(const [type,fields,code]of [['login.list',{clientRequestId:B},'login_busy'],['manage.roles.load',{clientRequestId:B},'manage_busy'],['content.search',{clientRequestId:B,query:'q',offset:0},'content_busy'],['export.prepare',{clientRequestId:B,format:'txt',edition:'machine'},'export_busy'],['captureGate.load',{clientRequestId:B},'gate_busy'],['start.mic',{},'busy'],['workspaces.select',{tenantId:'other'},'busy'],['sessions.list',{},'busy'],['snapshot',{},'busy']])await assert.rejects(h.request(type,fields),{code});
  await h.request('status');assert.equal(h.log.length,1);const rejected=assert.rejects(pending,{code:'gate_cancelled'});await h.request('stop.all');wait.resolve();await rejected;assert.equal(h.sourceRequests,0);
  const x=harness(),started=deferred(),release=deferred();x.intercept=async()=>{started.resolve();await release.promise;return response(document());};const old=load(x);await started.promise;const failed=assert.rejects(old,err=>['gate_scope_changed','gate_cancelled'].includes(err.code));await x.request('logout');release.resolve();await failed;assert.equal(x.session.data.captionAuth,undefined);
  const y=harness(),accountEntered=deferred(),accountWait=deferred();y.intercept=async r=>{if(r.path==='/v1/auth/logins'){accountEntered.resolve();await accountWait.promise;return response({logins:[],limit:50,next_after:null,scope:'account_credentials',device_identity:'not_attested'});}};const account=y.request('login.list',{clientRequestId:A});await accountEntered.promise;await assert.rejects(load(y),{code:'gate_busy'});accountWait.resolve();await account;await y.request('login.cancel',{clientRequestId:A});
});
test('13 dedicated bounded reader enforces strict MIME/identity/length and fatal UTF8 without generic body fallback',async()=>{
  const options=[{headers:{'content-type':'text/html'}},{headers:{'content-type':'application/json; charset=latin1'}},{headers:{'content-type':'application/json\r\nX: injected'}},{headers:{'content-encoding':'gzip'}},{headers:{'content-length':'01'}},{headers:{'content-length':'9007199254740992'}},{headers:{'content-length':'1'}},{raw:Uint8Array.of(0xff)},{raw:encoder.encode('{invalid')}];
  for(const option of options){const h=harness(),r=response(document(),option);h.intercept=async()=>r;await assert.rejects(load(h),{code:'gate_invalid_response'});assert.equal(r.metrics.json,0);assert.ok(r.metrics.cancel>0);assert.ok(h.session.data.captionAuth);}
  const h=harness(),bytes=encoder.encode(JSON.stringify(document())),r=response(null,{headers:{'content-type':'application/json; charset="utf-8"','content-encoding':'identity','content-length':String(bytes.length)},chunks:[bytes.subarray(0,7),bytes.subarray(7)]});h.intercept=async()=>r;assert.deepEqual((await load(h)).document,document());assert.equal(r.metrics.json,0);await cancel(h);
});
test('14 actual streaming128KiB cap and twelve-second uncertain POST timeout cancel without retry',async()=>{
  for(const options of [{headers:{'content-length':String(128*1024+1)}},{chunks:[new Uint8Array(128*1024),Uint8Array.of(32)]}]){const h=harness(),r=response(null,options);h.intercept=async()=>r;await assert.rejects(load(h),{code:'gate_too_large'});assert.ok(r.metrics.cancel>0);assert.equal(r.metrics.json,0);}
  const h=harness(),loaded=await load(h),realSet=globalThis.setTimeout;let fire;globalThis.setTimeout=(fn,ms,...args)=>ms===12000?(fire=fn,{unref(){}}):realSet(fn,ms,...args);
  try{const entered=deferred();h.intercept=async r=>{if(r.options.method==='POST'){entered.resolve();return new Promise(()=>{});}};const pending=save(h,loaded);await entered.promise;fire();await assert.rejects(pending,{code:'gate_timeout'});await assert.rejects(save(h,loaded,true,C),{code:'gate_reload_required'});assert.equal(h.log.length,2);assert.equal(h.session.writes.length,0);}
  finally{globalThis.setTimeout=realSet;}
});
test('15 Start fails paused/invalid-present snapshot before capabilities or source even when permissions.capture=true',async()=>{
  for(const flag of [true,null,'false',0,1]){const h=harness();h.snapshot.capture_paused=flag;h.snapshot.permissions.capture=true;await assert.rejects(h.request('start.mic'),{code:flag===true?'session_capture_paused':'invalid_response'});assert.equal(h.log.some(r=>r.path==='/v1/capabilities'),false);assert.equal(h.sourceRequests,0);assert.equal(h.log.some(r=>r.path.endsWith('/tracks')),false);}
  const legacy=harness();delete legacy.snapshot.capture_paused;legacy.snapshot.permissions.capture=true;await assert.rejects(legacy.request('start.mic'),{code:'provider_not_ready'});assert.ok(legacy.log.some(r=>r.path==='/v1/capabilities'));assert.equal(legacy.session.data.captionSelectedSession.capture_paused,false);assert.equal(legacy.sourceRequests,0);
  const stored=harness();stored.session.data.captionSelectedSession.capture_paused=true;stored.session.data.captionSelectedSession.permissions.capture=true;assert.equal((await stored.controller.status(false)).selectedSession.permissions.capture,false);
});
test('17 optional raw tenant metadata accepts omission but rejects null invalid or mismatched scope before projection',async()=>{
  const omitted=harness();delete omitted.snapshot.tenant_id;assert.equal((await omitted.request('snapshot')).id,sid);assert.equal((await omitted.request('sessions.list')).sessions[0].id,sid);
  for(const tenant_id of [null,123,'','tenant-B','tenant-A\n'])for(const route of ['snapshot','sessions.list','sessions.select']){
    const h=harness();h.snapshot.tenant_id=tenant_id;await assert.rejects(h.request(route,route==='sessions.select'?{sessionId:sid}:{}),{code:'invalid_response'});
    assert.equal(h.session.data.captionSelectedSession.title,'Synthetic');assert.equal(h.sourceRequests,0);
  }
});
test('16 source boundary is fixed gate-only transport and metadata-only projection, with unchanged startup/content protocols',async()=>{
  const source=await readFile(new URL('../../apps/chrome-extension/src/capture-gate.mjs',import.meta.url),'utf8'),worker=await readFile(new URL('../../apps/chrome-extension/src/worker-core.mjs',import.meta.url),'utf8'),entry=await readFile(new URL('../../apps/chrome-extension/src/service-worker.mjs',import.meta.url),'utf8');
  assert.match(source,/MAX_BYTES=128\*1024,BODY_BYTES=4096/);assert.match(source,/,12000\)/);assert.doesNotMatch(source,/localStorage|sessionStorage|chrome\.storage|console\.|clipboard|writeFile|setInterval|Idempotency-Key|\/v1\/capabilities/);assert.match(source,/scope:'new_tracks_only'/);
  const capture=worker.slice(worker.indexOf('  function gateError'),worker.indexOf('  function managementError'));assert.doesNotMatch(capture,/readSession\(|owner!==true|provider_ready|\/v1\/sessions/);assert.match(capture,/capture:false/);assert.match(entry,/value.type==='track.renew'\?'offscreen.html':'sidepanel.html'/);assert.doesNotMatch(entry,/captureGate/);
  const h=harness(),loaded=await load(h);assert.deepEqual(h.session.writes,[]);await cancel(h,A,loaded.loadToken);await turn();assert.equal(h.sourceRequests,0);
});
