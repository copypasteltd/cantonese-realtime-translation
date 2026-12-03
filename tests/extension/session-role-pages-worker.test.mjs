/** Actual memory capability functions, strict streaming fetch fixtures; no sockets or Chrome. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {createSessionManagement,validManagementRequest,validateRoleDocument} from '../../apps/chrome-extension/src/session-management.mjs';
import {message,validMessage} from '../../apps/chrome-extension/src/messages.mjs';
const base='https://captions.example.test',sid='session-A',tenant='tenant-A',pin='a'.repeat(64),A='request-A-000000000000',B='request-B-000000000000',C='request-C-000000000000',D='request-D-000000000000';
const clone=structuredClone,encoder=new TextEncoder(),fault=code=>Object.assign(new Error(code),{code});
const deferred=()=>{let resolve;const promise=new Promise(done=>{resolve=done;});return {promise,resolve};};
const row=(i,patch={})=>({user_id:'member-'+i,role:'viewer',revoked:i%2,version:2,...patch});
const glossary=()=>({version:0,entries:null,content_hash:pin,override:false,effective:{version:'tenant1/session0',entries:[],content_hash:pin},applies_to:'future_segments'});
const policy=()=>({session_id:sid,retention_days:30,expires_at:null,version:1,completed:false,exists:true,expired:false,blocked:false,accessible:true,original_audio_stored:false,deletion_scope:'local_sqlite_content',needs_contract:['database_backups','exported_files','object_storage','physical_sqlite_erasure']});
function response(value,{status=200,raw,headers={},parts}={}){
 const bytes=raw??encoder.encode(JSON.stringify(value)),chunks=parts??[bytes],metrics={read:0,json:0,cancel:0};let i=0;
 const map=new Map(Object.entries({'content-type':'application/json',...headers}).map(([k,v])=>[k.toLowerCase(),v]));
 const reader={async read(){metrics.read++;return i<chunks.length?{done:false,value:chunks[i++]}:{done:true};},async cancel(){metrics.cancel++;},releaseLock(){}};
 return {status,ok:status===200,headers:{get:key=>map.get(key.toLowerCase())??null},body:{getReader:()=>reader,async cancel(){metrics.cancel++;}},async json(){metrics.json++;throw new Error('response.json is forbidden');},metrics};
}
const sameCredential=(a,b)=>a.base===b.base&&['token','generation','expiresAt','userId'].every(key=>a.auth[key]===b.auth[key]);
const same=(a,b)=>sameCredential(a,b)&&a.tenantId===b.tenantId&&a.sessionId===b.sessionId;
function harness({count=45}={}){
 const h={log:[],captures:0,guards:0,unauthorized:0,denied:0,allowed:true,authenticated:true,intercept:null,extraRead:null,version:pin,rows:Array.from({length:count},(_,i)=>row(i+1)),context:{base,auth:{token:'private-fixture-bearer',generation:'auth-A',expiresAt:Date.now()+600000,userId:'owner-A'},tenantId:tenant,sessionId:sid}};
 h.snapshot={id:sid,tenant_id:tenant,state:'idle',completed:false,expires_at:null,permissions:{read:true,owner:true},tracks:[]};
 h.document=(after='0')=>{const entries=h.rows.map((value,i)=>({value,cursor:String(i+1)})).filter(entry=>Number(entry.cursor)>Number(after)),selected=entries.slice(0,20),previous=after==='0'?null:String(Math.max(0,Number(after)-20));return {roles:clone(selected.map(entry=>entry.value)),directory_page:{kind:'roles',tenant_id:tenant,session_id:sid,version:h.version,page_size:20,after,next:entries.length>20?selected.at(-1).cursor:null,previous,row_cursors:selected.map(entry=>entry.cursor)}};};
 h.fetcher=async(url,options)=>{
  const parsed=new URL(url),entry={url,path:parsed.pathname,query:parsed.search,options};h.log.push(entry);
  if(h.intercept){const result=await h.intercept(entry);if(result!==undefined)return result;}
  if(entry.path==='/v1/workspaces')return response({workspaces:[{id:tenant,role:'member'}],active_tenant_id:tenant});
  if(entry.path==='/v1/sessions/'+sid)return response(h.snapshot);
  if(entry.path==='/v1/sessions/'+sid+'/roles'){
   if(options.method==='GET'){
    if(!entry.query)return response({roles:clone(h.rows)});
    assert.equal(parsed.searchParams.get('page_size'),'20');assert.deepEqual([...parsed.searchParams.keys()],parsed.searchParams.has('directory_version')?['page_size','after','directory_version']:['page_size','after']);
    const version=parsed.searchParams.get('directory_version');return version!==null&&version!==h.version?response(null,{status:409}):response(h.document(parsed.searchParams.get('after')));
   }
   assert.equal(entry.query,'');const body=JSON.parse(options.body),existing=h.rows.find(item=>item.user_id===body.user_id&&item.role===body.role);
   if(body.expected_version!==(existing?.version??0))return response(null,{status:409});
   return response({role:{user_id:body.user_id,role:body.role,revoked:body.revoked,version:body.expected_version+1}});
  }
  if(entry.path==='/v1/sessions/'+sid+'/glossary')return response(glossary());
  if(entry.path==='/v1/sessions/'+sid+'/retention')return response(policy());
  throw new Error('Unexpected test route');
 };
 h.management=createSessionManagement({fetcher:h.fetcher,capture:async()=>{h.captures++;if(!h.authenticated)throw fault('manage_login_required');if(!h.allowed)throw fault('manage_forbidden');return clone(h.context);},guard:async captured=>{h.guards++;if(!same(captured,h.context))throw fault('manage_scope_changed');if(!h.authenticated)throw fault('manage_login_required');if(!h.allowed)throw fault('manage_forbidden');},identity:async captured=>h.authenticated&&same(captured,h.context),credentialIdentity:async captured=>h.authenticated&&sameCredential(captured,h.context),syncWorkspace:async(captured,read)=>{await read('/v1/workspaces');if(h.extraRead)await read(h.extraRead);},unauthorized:async captured=>{if(!h.authenticated||!sameCredential(captured,h.context))return false;h.unauthorized++;h.authenticated=false;h.management.invalidate();return true;},denied:async captured=>{if(!h.authenticated||!same(captured,h.context))return false;h.denied++;h.allowed=false;h.management.invalidate();return true;},expired:async()=>{}});
 h.request=(type,fields={})=>h.management.handle({type,...fields});h.close=()=>h.management.invalidate();return h;
}
const initial=(h,id=A)=>h.request('manage.roles.load',{clientRequestId:id,pageSize:20,after:'0'});
const flip=(h,loaded,after=loaded.document.directory_page.next,id=B,patch={})=>h.request('manage.roles.load',{clientRequestId:id,pageSize:20,after,directoryVersion:loaded.document.directory_page.version,loadToken:loaded.loadToken,...patch});
const save=(h,loaded,{id=C,userId='member-1',role='viewer',revoked=true,expectedVersion=2}={})=>h.request('manage.roles.save',{clientRequestId:id,loadToken:loaded.loadToken,userId,role,revoked,expectedVersion,confirmed:true});
const cancel=(h,id,loadToken)=>h.request('manage.cancel',{clientRequestId:id,...(loadToken===undefined?{}:{loadToken})});
const roleCalls=h=>h.log.filter(item=>item.path.endsWith('/roles'));
const gets=h=>h.log.filter(item=>item.options.method==='GET');
const snapshotCalls=h=>h.log.filter(item=>item.path==='/v1/sessions/'+sid);
function fakeClock(now=Date.now()){
 const realNow=Date.now,realSet=globalThis.setTimeout,realClear=globalThis.clearTimeout,timers=[];let time=now;
 Date.now=()=>time;globalThis.setTimeout=(fn,ms)=>{const timer={fn,ms,cleared:false,unref(){}};timers.push(timer);return timer;};globalThis.clearTimeout=timer=>{if(timer)timer.cleared=true;};
 return {timers,advance:ms=>{time+=ms;},restore(){Date.now=realNow;globalThis.setTimeout=realSet;globalThis.clearTimeout=realClear;}};
}

test('01 initial paged load uses exact bounded GET and fresh owner reads before and after',async()=>{
 const h=harness();try{
  const loaded=await initial(h);assert.deepEqual(h.log.map(item=>item.path+item.query),['/v1/workspaces','/v1/sessions/'+sid,'/v1/sessions/'+sid+'/roles?page_size=20&after=0','/v1/workspaces','/v1/sessions/'+sid]);
  assert.equal(loaded.clientRequestId,A);assert.equal(loaded.tenantId,tenant);assert.equal(loaded.sessionId,sid);assert.equal(loaded.document.roles.length,20);assert.equal(loaded.document.roles[0].revoked,1);assert.equal(loaded.document.directory_page.next,'20');assert.ok(loaded.expiresAtMs<=Date.now()+300000);
  assert.equal(Object.isFrozen(loaded.document.roles[19]),true);assert.ok(!JSON.stringify(loaded).includes('private-fixture-bearer'));assert.equal(h.management.loadedCard,'roles');
  for(const entry of h.log){assert.equal(entry.options.method,'GET');assert.equal(entry.options.credentials,'omit');assert.equal(entry.options.redirect,'error');assert.equal(entry.options.cache,'no-store');}
 }finally{h.close();}
});
test('02 message and direct-handle exact shapes reject unknown own undefined null and partial paging before I/O',async()=>{
 const h=harness();try{
  const shape={type:'manage.roles.load',clientRequestId:A,pageSize:20,after:'0'},continued={...shape,after:'20',directoryVersion:pin,loadToken:B};
  for(const value of [shape,continued,{...continued,after:'0'},{type:'manage.roles.load',clientRequestId:A}]){assert.equal(validManagementRequest(value),true);assert.equal(validMessage(message('worker',value.type,Object.fromEntries(Object.entries(value).filter(([k])=>k!=='type'))),'worker'),true);}
  const malformed=[null,undefined,[],{},...['\n','\r','\r\n'].map(suffix=>({...shape,type:shape.type+suffix})),{...shape,channel:undefined},{...shape,target:null},{...shape,unknown:true},{...shape,pageSize:undefined},{...shape,pageSize:null},{...shape,pageSize:19},{...shape,after:undefined},{...shape,after:null},{...shape,after:0},{...shape,after:'01'},{...shape,after:'9007199254740992'},{...shape,directoryVersion:undefined},{...shape,directoryVersion:null},{...shape,loadToken:undefined},{...shape,loadToken:null},{...shape,loadToken:B},{...shape,directoryVersion:pin},{...continued,directoryVersion:'A'.repeat(64)},{...continued,after:'1\n'},{...shape,type:'manage.glossary.load'},{...shape,type:'manage.retention.load'}];
  const missing={...shape};delete missing.after;malformed.push(missing);const missingSize={...continued};delete missingSize.pageSize;malformed.push(missingSize);
  for(const value of malformed){assert.equal(validManagementRequest(value),false);if(value&&typeof value==='object'&&!Array.isArray(value))assert.equal(validMessage({channel:'cantonese-captions/v1',target:'worker',...value},'worker'),false);await assert.rejects(h.management.handle(value),{code:'manage_invalid_request'});}
  assert.equal(h.log.length,0);assert.equal(h.captures,0);
 }finally{h.close();}
});
test('03 Next and pinned Previous0 replace one twenty-row page and rotate token and request identity',async()=>{
 const h=harness();try{
  const first=await initial(h),second=await flip(h,first),back=await flip(h,second,'0',C);
  assert.notEqual(first.loadToken,second.loadToken);assert.notEqual(second.loadToken,back.loadToken);assert.equal(second.clientRequestId,B);assert.equal(back.clientRequestId,C);
  assert.equal(second.document.roles.length,20);assert.equal(second.document.roles[0].user_id,'member-21');assert.equal(back.document.roles[0].user_id,'member-1');assert.equal(back.document.roles.length,20);
  assert.equal(roleCalls(h)[1].query,'?page_size=20&after=20&directory_version='+pin);assert.equal(roleCalls(h)[2].query,'?page_size=20&after=0&directory_version='+pin);
  const count=h.log.length;await assert.rejects(flip(h,first,'20',D),{code:'manage_reload_required'});assert.equal(h.log.length,count);
 }finally{h.close();}
});
test('04 wrong stale token pin cursor and same request ID never consume a usable current page',async()=>{
 const h=harness();try{
  const first=await initial(h),before=h.log.length,captured=h.captures;
  for(const patch of [{loadToken:D},{directoryVersion:'b'.repeat(64)},{after:'1'},{after:'0'},{clientRequestId:A}])await assert.rejects(flip(h,first,'20',B,patch),{code:'manage_reload_required'});
  assert.equal(h.log.length,before);assert.equal(h.captures,captured);
  const second=await flip(h,first),after=h.log.length;await assert.rejects(flip(h,first,'20',C),{code:'manage_reload_required'});assert.equal(h.log.length,after);
  assert.equal((await save(h,second,{userId:'member-21'})).document.role.version,3);
 }finally{h.close();}
});
test('05 legacy and wrong-card tokens cannot navigate and rejection leaves their baseline usable',async()=>{
 const legacy=harness();try{const loaded=await legacy.request('manage.roles.load',{clientRequestId:A}),before=legacy.log.length;await assert.rejects(flip(legacy,{...loaded,document:{directory_page:{version:pin,next:'20'}}}),{code:'manage_reload_required'});assert.equal(legacy.log.length,before);assert.equal((await save(legacy,loaded)).document.role.version,3);}finally{legacy.close();}
 const other=harness();try{const loaded=await other.request('manage.glossary.load',{clientRequestId:A}),before=other.log.length;await assert.rejects(flip(other,{...loaded,document:{directory_page:{version:pin,next:'20'}}}),{code:'manage_reload_required'});assert.equal(other.log.length,before);assert.equal((await cancel(other,A)).cancelled,true);}finally{other.close();}
});
test('06 fresh owner and complete scope are required before read and again before publication',async()=>{
 for(const patch of [{id:'other'},{tenant_id:'other'},{permissions:{read:true,owner:false}},{permissions:{read:1,owner:true}},{expires_at:1},{expires_at:undefined}]){
  const h=harness();try{Object.assign(h.snapshot,patch);await assert.rejects(initial(h));assert.equal(roleCalls(h).length,0);}finally{h.close();}
 }
 const h=harness();try{h.intercept=entry=>{if(entry.path.endsWith('/roles'))h.snapshot.permissions.owner=false;};await assert.rejects(initial(h),{code:'manage_forbidden'});assert.equal(h.denied,1);assert.equal(h.management.loadedCard,null);}finally{h.close();}
 const next=harness();try{const first=await initial(next);next.intercept=entry=>{if(entry.path.endsWith('/roles'))next.snapshot.permissions.owner=false;};await assert.rejects(flip(next,first),{code:'manage_forbidden'});assert.equal(next.management.loadedCard,null);}finally{next.close();}
});
test('07 pinned409 has no response-body parse after-GET retry or remaining prior save capability',async()=>{
 const h=harness();try{
  const first=await initial(h),before=h.log.length,conflict=response(null,{status:409,raw:encoder.encode('PRIVATE invalid JSON')});h.intercept=entry=>entry.path.endsWith('/roles')?conflict:undefined;
  await assert.rejects(flip(h,first),{code:'manage_conflict'});assert.deepEqual(h.log.slice(before).map(entry=>entry.path),['/v1/workspaces','/v1/sessions/'+sid,'/v1/sessions/'+sid+'/roles']);assert.equal(conflict.metrics.read,0);assert.equal(conflict.metrics.json,0);
  const count=h.log.length;await assert.rejects(flip(h,first,'20',C),{code:'manage_reload_required'});await assert.rejects(save(h,first),{code:'manage_reload_required'});assert.equal(h.log.length,count);assert.equal(roleCalls(h).length,2);
 }finally{h.close();}
});
test('08 malformed final row metadata or pin rejects the whole page and blocks old authority',async()=>{
 for(const edit of [value=>value.roles[19].revoked=true,value=>value.roles[19].version=0,value=>value.directory_page.tenant_id='other',value=>value.directory_page.row_cursors[19]='19',value=>value.directory_page.version='b'.repeat(64),value=>delete value.directory_page]){
  const h=harness();try{const first=await initial(h),lastSnapshot=snapshotCalls(h).length;h.intercept=entry=>{if(entry.path.endsWith('/roles')){const value=h.document('20');edit(value);return response(value);}};await assert.rejects(flip(h,first),{code:'manage_invalid_response'});assert.equal(snapshotCalls(h).length,lastSnapshot+1);const count=h.log.length;await assert.rejects(save(h,first),{code:'manage_reload_required'});assert.equal(h.log.length,count);assert.equal(h.management.loadedCard,null);}finally{h.close();}
 }
});
test('09 accepted continuation is single-inflight blocked during capture and failure never permits old Save',async()=>{
 const h=harness(),gate=deferred(),entered=deferred();try{
  const first=await initial(h);h.intercept=async entry=>{if(entry.path.endsWith('/roles')){entered.resolve();return gate.promise;}};
  const pending=flip(h,first),rejected=assert.rejects(pending,{code:'manage_cancelled'});await entered.promise;
  await assert.rejects(save(h,first),{code:'manage_busy'});await assert.rejects(flip(h,first,'20',C),{code:'manage_busy'});
  assert.equal((await cancel(h,B,D)).cancelled,false);assert.equal(h.management.busy,true);assert.equal((await cancel(h,B,first.loadToken)).cancelled,true);
  gate.resolve(response(h.document('20')));await rejected;const count=h.log.length;await assert.rejects(save(h,first),{code:'manage_reload_required'});assert.equal(h.log.length,count);
 }finally{h.close();}
});
test('10 flips never renew original loaded deadline or current auth content and300s bounds',async()=>{
 const clock=fakeClock();try{
  for(const limit of ['cap','auth','content']){const h=harness();try{if(limit==='auth')h.context.auth.expiresAt=Date.now()+70000;if(limit==='content')h.snapshot.expires_at=(Date.now()+90000)/1000;const first=await initial(h),expected=Date.now()+(limit==='auth'?70000:limit==='content'?90000:300000);assert.equal(first.expiresAtMs,expected);clock.advance(10000);const second=await flip(h,first);assert.equal(second.expiresAtMs,first.expiresAtMs);clock.advance(10000);const back=await flip(h,second,'0',C);assert.equal(back.expiresAtMs,first.expiresAtMs);clock.advance(first.expiresAtMs-Date.now());const count=h.log.length;await assert.rejects(flip(h,back,'20',D),{code:'manage_reload_required'});assert.equal(h.log.length,count);}finally{h.close();}}
 }finally{clock.restore();}
});
test('11 old expiry callback cannot clear a successor page while the new timer owns its token',async()=>{
 const clock=fakeClock(),h=harness();try{
  const first=await initial(h),old=clock.timers.filter(timer=>timer.ms===300000).at(-1);clock.advance(1000);const second=await flip(h,first),current=clock.timers.filter(timer=>timer.ms===299000).at(-1);assert.ok(old&&current);assert.equal(old.cleared,true);
  old.fn();assert.equal((await save(h,second,{userId:'member-21'})).document.role.version,3);h.close();
  const again=await initial(h,C),latest=clock.timers.filter(timer=>timer.ms===300000).at(-1);latest.fn();const count=h.log.length;await assert.rejects(save(h,again),{code:'manage_reload_required'});assert.equal(h.log.length,count);
 }finally{h.close();clock.restore();}
});
test('12 old cancel and tokenless loaded-page cancellation cannot clear current or reused-request successor',async()=>{
 const h=harness();try{
  const first=await initial(h),second=await flip(h,first),back=await flip(h,second,'0',A);
  for(const [id,token] of [[A,first.loadToken],[B,second.loadToken],[A,undefined],[B,undefined]])assert.equal((await cancel(h,id,token)).cancelled,false);
  assert.equal((await save(h,back)).document.role.version,3);assert.equal((await cancel(h,A,back.loadToken)).cancelled,true);assert.equal(h.management.loadedCard,null);
 }finally{h.close();}
});
test('13 cancelled late page success cannot publish or release a newer inflight owner',async()=>{
 const h=harness(),oldGate=deferred(),newGate=deferred(),oldEntered=deferred(),newEntered=deferred();let n=0;
 try{
  const first=await initial(h);h.intercept=async entry=>{if(entry.path.endsWith('/roles')){if(++n===1){oldEntered.resolve();return oldGate.promise;}if(n===2){newEntered.resolve();return newGate.promise;}}};
  const old=flip(h,first),oldRejected=assert.rejects(old,{code:'manage_cancelled'});await oldEntered.promise;await cancel(h,B,first.loadToken);
  const pending=initial(h,C);await newEntered.promise;oldGate.resolve(response(h.document('20')));await oldRejected;assert.equal(h.management.busy,true);await assert.rejects(initial(h,D),{code:'manage_busy'});
  newGate.resolve(response(h.document()));const next=await pending;assert.equal((await cancel(h,B,first.loadToken)).cancelled,false);assert.equal((await save(h,next)).document.role.version,3);
 }finally{h.close();}
});
test('14 current credential401 still revokes before cancellation and SID fence while old credentials preserve successor',async()=>{
 for(const mode of ['same','sid','credential']){
  const h=harness(),gate=deferred(),entered=deferred();try{
   const first=await initial(h),reply=response(null,{status:401,raw:encoder.encode('PRIVATE invalid JSON')});h.intercept=async entry=>{if(entry.path.endsWith('/roles')){entered.resolve();return gate.promise;}};
   const pending=flip(h,first),rejected=assert.rejects(pending,{code:mode==='credential'?'manage_scope_changed':'manage_login_required'});await entered.promise;await cancel(h,B,first.loadToken);
   if(mode==='sid')h.context.sessionId='session-B';if(mode==='credential'){h.context.auth.token='replacement';h.context.auth.generation='auth-B';}
   gate.resolve(reply);await rejected;assert.equal(reply.metrics.read,0);assert.equal(reply.metrics.json,0);assert.equal(h.unauthorized,mode==='credential'?0:1);assert.equal(h.authenticated,mode==='credential');
  }finally{h.close();}
 }
});
test('15 same-scope late403404410 invalidates successor but foreign resource identity never does',async()=>{
 for(const status of [403,404,410]){
  const h=harness(),gate=deferred(),entered=deferred();let n=0;try{
   const first=await initial(h),reply=response(null,{status,raw:encoder.encode('PRIVATE invalid JSON')});h.intercept=async entry=>{if(entry.path.endsWith('/roles')&&++n===1){entered.resolve();return gate.promise;}};
   const pending=flip(h,first),rejected=assert.rejects(pending,{code:status===403?'manage_forbidden':status===410?'manage_expired':'manage_scope_changed'});await entered.promise;await cancel(h,B,first.loadToken);const next=await initial(h,C);gate.resolve(reply);await rejected;assert.equal(h.denied,1);assert.equal(reply.metrics.read,0);await assert.rejects(save(h,next),{code:'manage_reload_required'});
  }finally{h.close();}
 }
 const h=harness(),gate=deferred(),entered=deferred();try{const first=await initial(h);h.intercept=async entry=>{if(entry.path.endsWith('/roles')){entered.resolve();return gate.promise;}};const pending=flip(h,first),rejected=assert.rejects(pending,{code:'manage_scope_changed'});await entered.promise;await cancel(h,B,first.loadToken);h.context.auth.token='replacement';gate.resolve(response(null,{status:403}));await rejected;assert.equal(h.denied,0);assert.equal(h.allowed,true);}finally{h.close();}
});
test('16 accepted continuation checks full captured context without HTTP and consumes only its own old page',async()=>{
 for(const change of [h=>h.context.base='https://other.example.test',h=>h.context.auth.token='replacement',h=>h.context.auth.generation='auth-B',h=>h.context.auth.expiresAt+=1,h=>h.context.auth.userId='other',h=>h.context.tenantId='tenant-B',h=>h.context.sessionId='session-B']){
  const h=harness();try{const first=await initial(h),before=h.log.length;change(h);await assert.rejects(flip(h,first),{code:'manage_reload_required'});assert.equal(h.log.length,before);await assert.rejects(save(h,first),{code:'manage_reload_required'});}finally{h.close();}
 }
});
test('17 JSON adapter accepts only exact validated GET path and never widens query or POST routes',async()=>{
 for(const extraRead of ['/v1/sessions/'+sid+'/roles?page_size=20&after=0&extra=1','/v1/sessions/'+sid+'/roles?after=0&page_size=20','/v1/sessions/'+sid+'/glossary?page_size=20','/v1/sessions/other/roles?page_size=20&after=0','https://other.example.test/']){
  const h=harness();try{h.extraRead=extraRead;await assert.rejects(initial(h),{code:'manage_invalid_request'});assert.equal(h.log.length,1);assert.equal(h.log[0].path,'/v1/workspaces');}finally{h.close();}
 }
 const h=harness();try{const loaded=await initial(h);await save(h,loaded);const post=h.log.find(entry=>entry.options.method==='POST');assert.equal(post.url,base+'/v1/sessions/'+sid+'/roles');assert.equal(post.query,'');assert.equal(post.options.headers['Idempotency-Key'],undefined);}finally{h.close();}
});
test('18 paged stream retains1MiB MIME UTF8 exact-length and12second deadline without response.json',async()=>{
 const cases=[[{raw:new Uint8Array(1024*1024+1)},'manage_too_large'],[{headers:{'content-length':String(1024*1024+1)}},'manage_too_large'],[{headers:{'content-type':'text/plain'}},'manage_invalid_response'],[{headers:{'content-encoding':'gzip'}},'manage_invalid_response'],[{headers:{'content-length':'01'}},'manage_invalid_response'],[{headers:{'content-length':'2'}},'manage_invalid_response'],[{raw:new Uint8Array([0xc3,0x28])},'manage_invalid_response']];
 for(const [options,code] of cases){const h=harness();try{let reply;h.intercept=entry=>{if(entry.path.endsWith('/roles'))return reply=response(h.document(),options);};await assert.rejects(initial(h),{code});assert.equal(reply.metrics.json,0);}finally{h.close();}}
 const clock=fakeClock(),h=harness(),entered=deferred(),gate=deferred();try{h.intercept=async entry=>{if(entry.path.endsWith('/roles')){entered.resolve();return gate.promise;}};const pending=initial(h),rejected=assert.rejects(pending,{code:'manage_timeout'});await entered.promise;const timeout=clock.timers.filter(timer=>timer.ms===12000&&!timer.cleared).at(-1);assert.ok(timeout);timeout.fn();await rejected;assert.equal(roleCalls(h).at(-1).options.signal.aborted,true);gate.resolve(response(h.document()));assert.equal(h.management.loadedCard,null);}finally{h.close();clock.restore();}
 const large=harness();try{await assert.rejects(large.request('manage.glossary.save',{clientRequestId:B,loadToken:C,expectedVersion:0,entries:Array.from({length:51},()=>({source:'x',target:'y'}))}),{code:'manage_invalid_request'});assert.equal(large.log.length,0);}finally{large.close();}
});
test('19 current-page row CAS offpage0 and saved receipts never become navigation or retry authority',async()=>{
 const h=harness();try{
  const first=await initial(h),second=await flip(h,first),before=h.log.length;await assert.rejects(save(h,second),{code:'manage_reload_required'});assert.equal(h.log.length,before);
  const saved=await save(h,second,{userId:'member-21'});assert.deepEqual(saved.document.role,row(21,{revoked:true,version:3}));const count=h.log.length;await assert.rejects(flip(h,second,'0',D),{code:'manage_reload_required'});await assert.rejects(save(h,second,{userId:'member-21',id:D}),{code:'manage_reload_required'});assert.equal(h.log.length,count);
 }finally{h.close();}
 const unknown=harness();try{const loaded=await initial(unknown),before=gets(unknown).length;await assert.rejects(save(unknown,loaded,{userId:'member-30',expectedVersion:0}),{code:'manage_conflict'});const post=roleCalls(unknown).at(-1);assert.equal(JSON.parse(post.options.body).expected_version,0);assert.equal(gets(unknown).length,before+2);const count=unknown.log.length;await assert.rejects(save(unknown,loaded,{userId:'member-30',expectedVersion:0,id:D}),{code:'manage_reload_required'});assert.equal(unknown.log.length,count);}finally{unknown.close();}
 const absent=harness();try{const loaded=await initial(absent);assert.equal((await save(absent,loaded,{userId:'new-target',expectedVersion:0})).document.role.version,1);}finally{absent.close();}
});
test('20 legacy roles200 fixed documents and lifecycle invalidation remain supported without paged fallback',async()=>{
 const h=harness({count:200});try{
  const loaded=await h.request('manage.roles.load',{clientRequestId:A});assert.equal(loaded.document.roles.length,200);assert.equal(roleCalls(h)[0].query,'');assert.equal(validateRoleDocument(loaded.document).roles[0].revoked,true);assert.equal((await cancel(h,A)).cancelled,true);
  const terms=await h.request('manage.glossary.load',{clientRequestId:B});assert.equal(terms.document.version,0);const retention=await h.request('manage.retention.load',{clientRequestId:C});assert.equal(retention.document.retention_days,30);assert.equal(retention.document.directory_page,undefined);
  h.close();const count=h.log.length;await assert.rejects(save(h,loaded),{code:'manage_reload_required'});assert.equal(h.log.length,count);
 }finally{h.close();}
 const missing=harness();try{missing.intercept=entry=>entry.path.endsWith('/roles')?response({roles:[row(1)]}):undefined;await assert.rejects(initial(missing),{code:'manage_invalid_response'});assert.equal(roleCalls(missing).length,1);assert.equal(roleCalls(missing)[0].query,'?page_size=20&after=0');}finally{missing.close();}
 const tooMany=harness({count:201});try{await assert.rejects(tooMany.request('manage.roles.load',{clientRequestId:A}),{code:'manage_invalid_response'});}finally{tooMany.close();}
});
