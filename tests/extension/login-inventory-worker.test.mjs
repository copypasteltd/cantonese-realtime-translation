/** Synthetic source/mock account credentials only: no browser, listener, socket or audio. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createWorkerController} from '../../apps/chrome-extension/src/worker-core.mjs';
import {validateLoginPage,validateLoginRevocation,validLoginPassword,LOGIN_ERRORS,createLoginInventory} from '../../apps/chrome-extension/src/login-inventory.mjs';
import {message,validMessage,installMessageHandler,safeError} from '../../apps/chrome-extension/src/messages.mjs';
const base='https://captions.example.test',A='login-request-A-000000000',B='login-request-B-000000000',C='login-request-C-000000000',D='login-request-D-000000000';
const clone=structuredClone,deferred=()=>{let resolve;const promise=new Promise(r=>{resolve=r;});return {promise,resolve};};
const row=(login_id,is_current=false)=>({login_id,kind:is_current?'bearer':'cookie',created_at:null,expires_at:253402300799,is_current});
const page=(logins=[row('credential-A',true),row('credential-B')],next_after=null)=>({logins,limit:50,next_after,scope:'account_credentials',device_identity:'not_attested'});
const receipt=(loginId,isCurrent=false)=>({ok:true,revoked_login_id:loginId,requires_login:isCurrent,revoked_tracks:0,scope:'selected_credential_only'});
const area=initial=>{const data=clone(initial),reads=[],writes=[];return {data,reads,writes,get:async key=>{reads.push(key);return {[key]:clone(data[key])};},set:async value=>{writes.push(clone(value));Object.assign(data,clone(value));},remove:async key=>{writes.push({removed:key});delete data[key];}};};
function harness(){
 const auth={base,token:'fixture-private-bearer-A',expiresAt:Date.now()+600000,generation:'auth-A',userId:'account-A',tenantId:'tenant-A'};
 const session=area({captionAuth:auth}),local=area({captionSettings:{base}}),h={session,local,log:[],offscreen:false,granted:true,sourceStops:0,page:page(),intercept:null};
 h.chrome={storage:{session,local},permissions:{contains:async()=>h.granted},runtime:{id:'own-extension',getURL:path=>'chrome-extension://own-extension/'+path,getContexts:async()=>h.offscreen?[{}]:[],sendMessage:async value=>{if(value.type==='offscreen.stopAll')h.sourceStops++;return {ok:true,data:{sources:[],events:[],drainConfirmed:true}};}},offscreen:{closeDocument:async()=>{h.offscreen=false;}}};
 h.fetcher=async(url,options)=>{
  const request={url,options,path:new URL(url).pathname};h.log.push(request);if(h.intercept){const result=await h.intercept(request);if(result!==undefined)return result;}
  if(request.path==='/v1/auth/logins'&&options.method==='GET')return Response.json(h.page);
  if(request.path==='/v1/auth/logins/revoke'&&options.method==='POST'){const body=JSON.parse(options.body);return Response.json(receipt(body.login_id,body.login_id==='credential-A'));}
  throw new Error('Unexpected fixture route');
 };
 h.controller=createWorkerController(h.chrome,h.fetcher);h.request=(type,fields={})=>h.controller.handle(message('worker',type,fields));return h;
}
const load=(h,clientRequestId=A,after)=>h.request('login.list',{clientRequestId,...(after===undefined?{}:{after})});
const revoke=(h,loaded,loginId='credential-B',clientRequestId=B,extra={})=>h.request('login.revoke',{clientRequestId,loadToken:loaded.loadToken,loginId,currentPassword:' literal 密碼 ',confirmed:true,...extra});
const cancel=(h,clientRequestId,loadToken)=>h.request('login.cancel',{clientRequestId,...(loadToken===undefined?{}:{loadToken})});
function syntheticResponse({status=200,headers={},chunks=[new TextEncoder().encode('{}')]}={}){
 let index=0,cancelled=false,reads=0;const reader={read:async()=>{reads++;return index<chunks.length?{done:false,value:chunks[index++]}:{done:true};},cancel:async()=>{cancelled=true;},releaseLock(){}};
 const response={status,ok:status===200,headers:new Headers({'Content-Type':'application/json',...headers}),body:{getReader:()=>reader,cancel:async()=>{cancelled=true;}}};
 return {response,get cancelled(){return cancelled;},get reads(){return reads;}};
}

test('1 pure page projection is strict, idempotent and accepts unknown creation metadata',()=>{
 const value=page(),out=validateLoginPage(value);assert.deepEqual(out,value);assert.deepEqual(validateLoginPage(out),out);assert.notEqual(out.logins[0],value.logins[0]);
 for(const bad of [{...value,token:'secret'},{...value,scope:'devices'},{...value,device_identity:'attested'},{...value,limit:'50'},{...value,logins:[{...row('id'),user_id:'private'}]}])assert.throws(()=>validateLoginPage(bad),{code:'login_invalid_response'});
});
test('2 page ordering, current Bool, expiry and cursor constraints reject coercion or duplicates',()=>{
 for(const rows of [[row('z'),row('a')],[row('a'),row('a')],[row('a',true),row('b',true)],[{...row('a'),is_current:1}],[{...row('a'),expires_at:'1'}],[{...row('a'),expires_at:Infinity}],[{...row('a'),expires_at:253402300800}],[{...row('a'),created_at:253402300800}],[{...row('a'),kind:'device'}],Array.from({length:51},(_,i)=>row(String(i).padStart(3,'0')))])assert.throws(()=>validateLoginPage(page(rows)),{code:'login_invalid_response'});
 assert.throws(()=>validateLoginPage(page([row('b')],'a')));assert.throws(()=>validateLoginPage(page([row('a')]),'a'));assert.throws(()=>validateLoginPage(page(),'a\n'));
 assert.throws(()=>validateLoginPage(page([row('b')],'b'),'a'),{code:'login_invalid_response'});const full=Array.from({length:50},(_,i)=>row('b'+String(i).padStart(2,'0')));assert.deepEqual(validateLoginPage(page(full,'b49'),'a').logins,full);
});
test('3 selected revocation receipt requires exact target, actual types and current flag',()=>{
 const good=receipt('credential-A',true);assert.deepEqual(validateLoginRevocation(good,'credential-A',true),good);
 for(const value of [{...good,revoked_login_id:'credential-B'},{...good,requires_login:false},{...good,requires_login:1},{...good,revoked_tracks:0.1},{...good,revoked_tracks:-1},{...good,revoked_tracks:Number.MAX_SAFE_INTEGER+1},{...good,token:'private'},{...good,ok:1}])assert.throws(()=>validateLoginRevocation(value,'credential-A',true),{code:'login_invalid_response'});
});
test('4 literal password constraints reject blank, control, surrogate and scalar overflow without normalization',()=>{
 for(const value of ['', '   ','\n','x\u0000','x\ud800','x'.repeat(1025),null])assert.equal(validLoginPassword(value),false);
 for(const value of [' 密碼 ','e\u0301','😀'.repeat(1024)])assert.equal(validLoginPassword(value),true);
});
test('5 exact login extension protocol and own sidepanel sender reject tab/offscreen/extra fields',async()=>{
 const valid=[message('worker','login.list',{clientRequestId:A}),message('worker','login.revoke',{clientRequestId:B,loadToken:C,loginId:'id',currentPassword:'p',confirmed:true}),message('worker','login.cancel',{clientRequestId:A})];
 for(const value of valid)assert.equal(validMessage(value,'worker'),true);
 for(const value of [{...valid[0],after:'id\n'},{...valid[0],sessionId:'sid'},{...valid[1],confirmed:1},{...valid[1],currentPassword:' '},{...valid[2],loadToken:'short'}])assert.equal(validMessage(value,'worker'),false);
 let listener,handled=0;const runtime={id:'own',getURL:p=>'chrome-extension://own/'+p,onMessage:{addListener:fn=>{listener=fn;}}};installMessageHandler(runtime,'worker','sidepanel.html',async()=>{handled++;return {};});
 for(const sender of [{id:'other',url:runtime.getURL('sidepanel.html')},{id:'own',tab:{id:1},url:runtime.getURL('sidepanel.html')},{id:'own',url:runtime.getURL('offscreen.html')}]){let reply;assert.equal(listener(valid[0],sender,value=>{reply=value;}),false);assert.equal(reply.error,'invalid_extension_message');}
 assert.equal(handled,0);const result=await new Promise(resolve=>{assert.equal(listener(valid[0],{id:'own',url:runtime.getURL('sidepanel.html')},resolve),true);});assert.equal(result.ok,true);assert.equal(handled,1);
 for(const code of LOGIN_ERRORS)assert.equal(safeError({code}),code);assert.equal(safeError(new Error('password private')),'operation_failed');
});
test('6 explicit account load requires no workspace/SID/content and exposes no private bearer',async()=>{
 const h=harness();assert.equal(h.log.length,0);const loaded=await load(h);assert.deepEqual(loaded.page,page());assert.ok(loaded.expiresAtMs<=Date.now()+300000);assert.ok(loaded.expiresAtMs<=h.session.data.captionAuth.expiresAt);
 assert.deepEqual(h.log.map(r=>r.path),['/v1/auth/logins']);assert.equal(new URL(h.log[0].url).search,'?limit=50');assert.ok(h.session.reads.every(k=>['captionAuth','captionRun'].includes(k)));assert.ok(!JSON.stringify(loaded).includes('fixture-private-bearer'));assert.deepEqual(h.session.writes,[]);assert.deepEqual(h.local.writes,[]);
});
test('7 keyset Next replaces loaded IDs and stale page token cannot delete previous page',async()=>{
 const h=harness(),full=[row('credential-A',true),...Array.from({length:49},(_,i)=>row('credential-A'+String(i).padStart(2,'0')))];h.page=page(full,'credential-A48');const first=await load(h);h.page=page([row('credential-B')]);const second=await load(h,B,first.page.next_after);assert.equal(new URL(h.log[1].url).search,'?limit=50&after=credential-A48');
 await assert.rejects(revoke(h,first,'credential-A',C),{code:'login_reload_required'});await assert.rejects(revoke(h,second,'credential-A',C),{code:'login_reload_required'});assert.equal(h.log.length,2);assert.equal((await revoke(h,second,'credential-B',C)).result.requires_login,false);
});
test('8 revoke posts exact literal secret once and receipt consumes token without retry',async()=>{
 const h=harness(),loaded=await load(h),result=await revoke(h,loaded);assert.deepEqual(result,{clientRequestId:B,loadToken:loaded.loadToken,result:receipt('credential-B')});
 const post=h.log[1];assert.deepEqual(JSON.parse(post.options.body),{login_id:'credential-B',current_password:' literal 密碼 ',confirmed:true});assert.equal(post.options.credentials,'omit');assert.equal(post.options.redirect,'error');assert.equal(post.options.cache,'no-store');assert.equal(post.options.headers['Idempotency-Key'],undefined);assert.ok(new TextEncoder().encode(post.options.body).byteLength<=65536);
 await assert.rejects(revoke(h,loaded,'credential-B',C),{code:'login_reload_required'});assert.equal(h.log.length,2);assert.equal(h.session.data.captionAuth.token,'fixture-private-bearer-A');assert.deepEqual(h.session.writes,[]);
});
test('9 wrong password403 is fixed error, never body parsed nor current login/resource denial',async()=>{
 const h=harness(),loaded=await load(h);let touched=false;h.intercept=async r=>r.options.method==='POST'?{status:403,ok:false,get headers(){touched=true;throw new Error('secret');},body:{cancel:async()=>{}}}:undefined;
 await assert.rejects(revoke(h,loaded),{code:'login_wrong_password'});assert.equal(touched,false);assert.equal(h.session.data.captionAuth.token,'fixture-private-bearer-A');assert.deepEqual(h.session.writes,[]);await assert.rejects(revoke(h,loaded,'credential-B',C),{code:'login_reload_required'});
});
test('10 missing404 and security409 preserve login and require an explicit Refresh',async()=>{
 for(const [status,code]of [[404,'login_not_found'],[409,'login_conflict']]){const h=harness(),loaded=await load(h);h.intercept=async r=>r.options.method==='POST'?new Response('private untrusted error',{status}):undefined;await assert.rejects(revoke(h,loaded),{code});await assert.rejects(revoke(h,loaded,'credential-B',C),{code:'login_reload_required'});assert.equal(h.log.length,2);assert.ok(h.session.data.captionAuth);h.intercept=null;assert.ok((await load(h,C)).loadToken);}
});
test('11 status-first current401 clears full account and local sources without HTTP logout',async()=>{
 const h=harness();h.session.data.captionSelectedSession={id:'expired-SID'};h.session.data.captionLastRun={id:'private-history'};let bodyRead=false;
 h.intercept=async()=>{h.session.data.captionRun={id:'own-run',tracks:[]};h.offscreen=true;return {status:401,ok:false,get headers(){bodyRead=true;throw new Error('do not parse');},body:{cancel:async()=>{}}};};
 await assert.rejects(load(h),{code:'login_required'});await h.controller.stopAll({cancel:false,complete:false});assert.equal(bodyRead,false);for(const key of ['captionAuth','captionSelectedSession','captionLastRun','captionRun'])assert.equal(h.session.data[key],undefined);assert.equal(h.sourceStops,1);assert.deepEqual(h.log.map(r=>r.path),['/v1/auth/logins']);
});
test('12 old credential401 cannot clear changed token/user/generation/expiry/base',async()=>{
 for(const field of ['token','userId','generation','expiresAt','base']){const h=harness(),entered=deferred(),gate=deferred();h.intercept=async()=>{entered.resolve();await gate.promise;return new Response('not json',{status:401});};const pending=load(h);await entered.promise;h.session.data.captionAuth[field]=field==='expiresAt'?Date.now()+700000:'new-'+field;gate.resolve();await assert.rejects(pending,{code:'login_scope_changed'});assert.ok(h.session.data.captionAuth);assert.deepEqual(h.session.writes,[]);}
});
test('13 same-credential401 wins Cancel without erasing a later different account',async()=>{
 const h=harness(),entered=deferred(),gate=deferred();h.intercept=async()=>{entered.resolve();await gate.promise;return new Response('',{status:401});};const pending=load(h);await entered.promise;assert.deepEqual(await cancel(h,A),{cancelled:true});gate.resolve();await assert.rejects(pending,{code:'login_required'});assert.equal(h.session.data.captionAuth,undefined);
});
test('14 verified self receipt clears all private state yet returns result after induced generation change',async()=>{
 const h=harness(),loaded=await load(h);h.session.data.captionSelectedSession={id:'old-content'};h.session.data.captionLastRun={id:'old-history'};
 h.intercept=async r=>{if(r.options.method==='POST'){h.session.data.captionRun={id:'own-source'};h.offscreen=true;return Response.json(receipt('credential-A',true));}};
 const result=await revoke(h,loaded,'credential-A');assert.deepEqual(result.result,receipt('credential-A',true));for(const key of ['captionAuth','captionSelectedSession','captionLastRun','captionRun'])assert.equal(h.session.data[key],undefined);await h.controller.stopAll({cancel:false,complete:false});assert.equal(h.sourceStops,1);assert.equal(h.log.length,2);
});
test('15 verified self success wins same-credential Cancel and later explicit load',async()=>{
 const h=harness(),loaded=await load(h),entered=deferred(),gate=deferred();h.intercept=async r=>{if(r.options.method==='POST'){entered.resolve();await gate.promise;return Response.json(receipt('credential-A',true));}};
 const pending=revoke(h,loaded,'credential-A');await entered.promise;assert.equal((await cancel(h,B,loaded.loadToken)).cancelled,true);const newer=await load(h,C);assert.ok(newer.loadToken);gate.resolve();assert.equal((await pending).result.requires_login,true);assert.equal(h.session.data.captionAuth,undefined);
});
test('16 old self success after replacement login cannot clear new AUTH or local capture',async()=>{
 const h=harness(),loaded=await load(h),entered=deferred(),gate=deferred();h.intercept=async r=>{if(r.options.method==='POST'){entered.resolve();await gate.promise;return Response.json(receipt('credential-A',true));}};
 const pending=revoke(h,loaded,'credential-A');await entered.promise;h.session.data.captionAuth={...h.session.data.captionAuth,token:'new-login',generation:'new-generation'};h.session.data.captionRun={id:'new-capture'};gate.resolve();await assert.rejects(pending,{code:'login_scope_changed'});assert.equal(h.session.data.captionAuth.token,'new-login');assert.equal(h.session.data.captionRun.id,'new-capture');assert.equal(h.sourceStops,0);
});
test('17 mismatched current flag or target receipt cannot cause optimistic global teardown',async()=>{
 for(const [target,response]of [['credential-B',receipt('credential-B',true)],['credential-A',receipt('credential-A',false)],['credential-A',receipt('foreign-target',true)]]){const h=harness(),loaded=await load(h);h.intercept=async r=>r.options.method==='POST'?Response.json(response):undefined;await assert.rejects(revoke(h,loaded,target),{code:'login_invalid_response'});assert.ok(h.session.data.captionAuth);assert.deepEqual(h.session.writes,[]);}
});
test('18 wrong token, unloaded ID, and old Cancel cannot erase a later valid baseline',async()=>{
 const h=harness(),first=await load(h);await cancel(h,A,first.loadToken);const second=await load(h,B);assert.equal((await cancel(h,A,first.loadToken)).cancelled,false);
 await assert.rejects(revoke(h,first,'credential-B',C),{code:'login_reload_required'});await assert.rejects(revoke(h,second,'unloaded-ID',C),{code:'login_reload_required'});assert.equal((await revoke(h,second,'credential-B',D)).result.requires_login,false);
});
test('19 loaded capability expires at min five minutes/current auth TTL and identity changes bind it',async()=>{
 const realNow=Date.now;let now=realNow();Date.now=()=>now;
 try{const h=harness();h.session.data.captionAuth.expiresAt=now+10000;const loaded=await load(h);assert.equal(loaded.expiresAtMs,now+10000);now+=10001;await assert.rejects(revoke(h,loaded),{code:'login_reload_required'});assert.equal(h.log.length,1);
 const fresh=harness(),loaded2=await load(fresh);fresh.session.data.captionAuth.token='changed-token';await assert.rejects(revoke(fresh,loaded2),{code:'login_reload_required'});assert.equal(fresh.log.length,1);
 }finally{Date.now=realNow;}
});
test('20 content/export/manage/start/scope/read interlocks reject concurrently; Stop invalidates baseline',async()=>{
 const h=harness(),entered=deferred(),gate=deferred();h.intercept=async()=>{entered.resolve();await gate.promise;return Response.json(page());};const pending=load(h);await entered.promise;
 for(const [type,fields,code]of [['content.search',{clientRequestId:B,query:'q',offset:0},'content_busy'],['export.prepare',{clientRequestId:B,format:'txt',edition:'machine'},'export_busy'],['manage.roles.load',{clientRequestId:B},'manage_busy'],['start.mic',{},'busy'],['workspaces.select',{tenantId:'another'},'busy'],['sessions.list',{},'busy'],['snapshot',{},'busy']])await assert.rejects(h.request(type,fields),{code});
 await h.request('status');assert.equal(h.log.length,1);gate.resolve();const loaded=await pending;await h.request('stop.all');await assert.rejects(revoke(h,loaded),{code:'login_reload_required'});
 const active=harness();active.session.data.captionRun={id:'own-active'};await assert.rejects(load(active),{code:'login_busy'});assert.equal(active.log.length,0);const offscreen=harness();offscreen.offscreen=true;await assert.rejects(load(offscreen),{code:'login_busy'});assert.equal(offscreen.sourceStops,0);const denied=harness();denied.granted=false;await assert.rejects(load(denied),{code:'login_scope_changed'});assert.equal(denied.log.length,0);
});
test('21 bounded transport strictly rejects MIME, encoding, length and malformed UTF8/JSON',async()=>{
 const scenarios=[{headers:{'Content-Type':'text/html'}},{headers:{'Content-Type':'application/json; charset=latin1'}},{headers:{'Content-Encoding':'gzip'}},{headers:{'Content-Length':'01'}},{headers:{'Content-Length':'1'}},{headers:{'Content-Length':'9007199254740992'}},{chunks:[Uint8Array.of(0xff)]},{chunks:[new TextEncoder().encode('{invalid')] }];
 for(const options of scenarios){const h=harness(),transport=syntheticResponse(options);h.intercept=async()=>transport.response;await assert.rejects(load(h),{code:'login_invalid_response'});assert.equal(transport.cancelled,true);assert.ok(h.session.data.captionAuth);}
});
test('22 response header or cumulative stream exceeding 256KiB cancels without parsing body fallback',async()=>{
 for(const options of [{headers:{'Content-Length':String(256*1024+1)}},{chunks:[new Uint8Array(256*1024),Uint8Array.of(32)]}]){const h=harness(),transport=syntheticResponse(options);h.intercept=async()=>transport.response;await assert.rejects(load(h),{code:'login_too_large'});assert.equal(transport.cancelled,true);assert.ok(h.session.data.captionAuth);}
 const h=harness(),bytes=new TextEncoder().encode(JSON.stringify(page())),transport=syntheticResponse({headers:{'Content-Type':'application/json; charset="utf-8"','Content-Encoding':'identity','Content-Length':String(bytes.length)},chunks:[bytes.subarray(0,7),bytes.subarray(7)]});h.intercept=async()=>transport.response;assert.deepEqual((await load(h)).page,page());
});
test('23 failed and timed-out POST never retries or stores secret and require explicit reload',async()=>{
 const h=harness(),loaded=await load(h);h.intercept=async r=>{if(r.options.method==='POST')throw new Error('echo literal 密碼');};await assert.rejects(revoke(h,loaded),{code:'login_failed'});await assert.rejects(revoke(h,loaded,'credential-B',C),{code:'login_reload_required'});assert.equal(h.log.length,2);assert.deepEqual(h.session.writes,[]);
 const timeout=harness(),loaded2=await load(timeout),realSet=globalThis.setTimeout;let fire;globalThis.setTimeout=(fn,ms,...args)=>ms===12000?(fire=fn,{unref(){}}):realSet(fn,ms,...args);
 try{const entered=deferred();timeout.intercept=async r=>{if(r.options.method==='POST'){entered.resolve();return new Promise(()=>{});}};const pending=revoke(timeout,loaded2);await entered.promise;fire();await assert.rejects(pending,{code:'login_timeout'});await assert.rejects(revoke(timeout,loaded2,'credential-B',C),{code:'login_reload_required'});assert.ok(timeout.session.data.captionAuth);assert.equal(timeout.log.length,2);}finally{globalThis.setTimeout=realSet;}
});
test('24 source contracts preserve account-only startup gate, finite errors and no login storage/autoload',async()=>{
 const source=await readFile(new URL('../../apps/chrome-extension/src/login-inventory.mjs',import.meta.url),'utf8'),worker=await readFile(new URL('../../apps/chrome-extension/src/worker-core.mjs',import.meta.url),'utf8'),entry=await readFile(new URL('../../apps/chrome-extension/src/service-worker.mjs',import.meta.url),'utf8');
 assert.match(source,/MAX_BYTES=256\*1024,BODY_BYTES=65536/);assert.doesNotMatch(source,/localStorage|sessionStorage|console\.|chrome\.storage|setInterval/);assert.doesNotMatch(source,/\/logout|revoke-all|Idempotency-Key/);
 const capture=worker.slice(worker.indexOf('  async function loginCredentialIdentity'),worker.indexOf('  async function managementUnauthorized'));assert.doesNotMatch(capture,/requireWorkspace|syncWorkspace|sessionId|get\(SCOPE\)/);assert.match(entry,/account=\['login.list','login.revoke','login.cancel'\]/);assert.match(entry,/value.type==='track.renew'\|\|account\?trusted:ready/);assert.match(entry,/reconciliationError&&!account/);assert.match(entry,/value.type==='track.renew'\?'offscreen.html':'sidepanel.html'/);
 // The account gate bypasses selected-content reconciliation only, not trusted sender,
 // host permission, credential identity or local idle checks (all remain in worker).
 assert.match(capture,/chrome.permissions.contains/);assert.match(capture,/if\(run\)throw fail\('login_busy'\)/);assert.ok(LOGIN_ERRORS.includes('login_wrong_password'));
});
