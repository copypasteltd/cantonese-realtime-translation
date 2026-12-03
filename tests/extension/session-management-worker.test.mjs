import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createWorkerController} from '../../apps/chrome-extension/src/worker-core.mjs';
import {message,validMessage,safeError,installMessageHandler} from '../../apps/chrome-extension/src/messages.mjs';
import {MANAGEMENT_ERRORS,validateRoleDocument,validateGlossaryDocument,validateRetentionDocument,parseGlossaryText,formatGlossaryText,parseRetentionDays} from '../../apps/chrome-extension/src/session-management.mjs';
const base='https://captions.example.test',sid='session-A',client='request-A-000000000000',client2='request-B-000000000000',client3='request-C-000000000000',encoder=new TextEncoder();
const clone=value=>structuredClone(value),turn=()=>new Promise(resolve=>setImmediate(resolve));
const deferred=()=>{let resolve;const promise=new Promise(done=>{resolve=done;});return {promise,resolve};};
const row=(patch={})=>({user_id:'reader-A',role:'viewer',revoked:0,version:2,...patch});
const glossary=(entries=null,version=0)=>({version,entries,content_hash:'a'.repeat(64),override:entries!==null,effective:{version:'tenant3/session'+version,entries:entries??[{source:'Workspace',target:'工作区'}],content_hash:entries===null?'b'.repeat(64):'a'.repeat(64)},applies_to:'future_segments'});
const retention=(patch={})=>({session_id:sid,retention_days:30,expires_at:null,version:4,completed:false,exists:true,expired:false,blocked:false,accessible:true,original_audio_stored:false,deletion_scope:'local_sqlite_content',needs_contract:['database_backups','exported_files','object_storage','physical_sqlite_erasure'],...patch});
function response(value,{status=200,headers={},raw,parts,onRead}={}){
 const bytes=raw??encoder.encode(JSON.stringify(value)),chunks=parts??[bytes],metrics={read:0,json:0,cancel:0};let index=0;
 const map=new Map(Object.entries({'content-type':'application/json',...headers}).map(([key,item])=>[key.toLowerCase(),item]));
 const reader={async read(){metrics.read++;onRead?.();return index<chunks.length?{done:false,value:chunks[index++]}:{done:true};},async cancel(){metrics.cancel++;},releaseLock(){}};
 return {status,ok:status>=200&&status<300,headers:{get:key=>map.get(key.toLowerCase())??null},body:{getReader:()=>reader,async cancel(){metrics.cancel++;}},async json(){metrics.json++;return JSON.parse(new TextDecoder().decode(bytes));},metrics};
}
const area=initial=>{const data=clone(initial),writes=[];return {data,writes,async get(key){return {[key]:clone(data[key])};},async set(value){writes.push(clone(value));Object.assign(data,clone(value));},async remove(key){writes.push({removed:key});delete data[key];}};};
function harness(){
 const workspace={id:'team-A',name:'Synthetic workspace',role:'member'},auth={base,token:'fixture-private-token',generation:'auth-A',expiresAt:Date.now()+600000,userId:'owner-A',tenantId:'team-A',workspace};
 const permissions={read:true,owner:true,edit:true,export:true,capture:false,control:false},selected={id:sid,title:'Synthetic',state:'idle',completed:false,permissions,base,authGeneration:'auth-A'};
 const session=area({captionAuth:auth,captionSelectedSession:selected}),local=area({captionSettings:{base}}),log=[];
 const h={session,local,log,workspace,active:'team-A',permission:true,exists:false,roles:{roles:[row()]},glossary:glossary(),retention:retention(),snapshot:{...selected,tenant_id:'team-A',expires_at:null,version:91,tracks:[{id:'track-A',state:'ended'}]},intercept:null};
 const chrome={storage:{session,local},permissions:{async contains(){return h.permission;}},runtime:{id:'fixture',getURL:path=>'chrome-extension://fixture/'+path,async getContexts(){return h.exists?[{}]:[];},async sendMessage(){throw new Error('No native capture in source mock');}},offscreen:{async createDocument(){throw new Error('No native capture in source mock');},async closeDocument(){h.exists=false;}}};
 const fetcher=async(url,options)=>{
   const entry={path:new URL(url).pathname,url,options};log.push(entry);if(h.intercept){const value=await h.intercept(entry);if(value!==undefined)return value;}
   if(entry.path==='/v1/workspaces')return response({workspaces:[workspace],active_tenant_id:h.active});
   if(entry.path==='/v1/sessions/'+sid)return response(h.snapshot);
   if(entry.path==='/v1/sessions')return response({sessions:[h.snapshot]});
   for(const card of ['roles','glossary','retention'])if(entry.path.endsWith('/'+card)){
     if(options.method==='GET')return response(h[card]);const body=JSON.parse(options.body);
     if(card==='roles')return response({role:row({user_id:body.user_id,role:body.role,revoked:body.revoked,version:body.expected_version+1})});
     if(card==='glossary')return response(glossary(body.entries,body.expected_version+1));
     return response(retention({retention_days:body.retention_days,version:body.expected_version+1}));
   }
   if(entry.path.endsWith('/search'))return response({session_id:sid,q:new URL(url).searchParams.get('q'),offset:0,limit:50,segments:[]});
   if(entry.path.endsWith('/transcript/export'))return response(null,{raw:encoder.encode('synthetic export'),headers:{'content-type':'text/plain','x-result-version':'a'.repeat(64)}});
   throw new Error('Unexpected mock route');
 };
 h.chrome=chrome;h.fetcher=fetcher;h.controller=createWorkerController(chrome,fetcher);h.request=(type,fields={})=>h.controller.handle(message('worker',type,fields));return h;
}
const load=(h,card='roles',id=client)=>h.request('manage.'+card+'.load',{clientRequestId:id});
const save=(h,card,meta,fields={},id=client2)=>h.request('manage.'+card+'.save',{clientRequestId:id,loadToken:meta.loadToken,expectedVersion:card==='roles'?2:meta.document.version,...(card==='roles'?{userId:'reader-A',role:'viewer',revoked:true,confirmed:true}:card==='glossary'?{entries:[]}:{retentionDays:7}),...fields});
const cancel=(h,id=client,loadToken)=>h.request('manage.cancel',{clientRequestId:id,...(loadToken===undefined?{}:{loadToken})});
const calls=(h,suffix,method)=>h.log.filter(entry=>entry.path.endsWith(suffix)&&(!method||entry.options.method===method));
const invalid=fn=>assert.throws(fn,{code:'manage_invalid_response'});

 test('01 roles GET integers and POST booleans are route-strict and normalized without unknown fields',()=>{
  const raw={roles:[row({private:'DROP'}),row({user_id:'reader-B',revoked:1})],token:'DROP'};
  assert.deepEqual(validateRoleDocument(raw),{roles:[row({revoked:false}),row({user_id:'reader-B',revoked:true})]});
  assert.deepEqual(validateRoleDocument({role:row({revoked:true})},true),{role:row({revoked:true})});
  for(const revoked of [true,false,'0','1',null,2])invalid(()=>validateRoleDocument({roles:[row({revoked})]}));
  for(const revoked of [0,1,'true',null])invalid(()=>validateRoleDocument({role:row({revoked})},true));
 });
 test('02 roles enforce safe identities closed roles unique compound keys and complete bounded lists',()=>{
  for(const patch of [{user_id:'x\n'},{user_id:''},{role:'owner'},{version:0},{version:true},{version:2**53}])invalid(()=>validateRoleDocument({roles:[row(patch)]}));
  invalid(()=>validateRoleDocument({roles:[row(),row()]}));invalid(()=>validateRoleDocument({roles:Array.from({length:201},(_,n)=>row({user_id:'r'+n}))}));invalid(()=>validateRoleDocument({roles:new Array(1)}));
  assert.equal(validateRoleDocument({roles:[row(),row({role:'collector'})]}).roles.length,2);
 });
 test('03 glossary null inheritance and explicit empty override preserve spelling and effective future version',()=>{
  const inherited=validateGlossaryDocument(glossary()),empty=validateGlossaryDocument(glossary([],1)),entries=[{source:'  Ａ詞 e\u0301 ',target:'原樣𠮷'}],override=validateGlossaryDocument(glossary(entries,2));
  assert.equal(inherited.entries,null);assert.equal(inherited.override,false);assert.deepEqual(empty.entries,[]);assert.equal(empty.override,true);assert.deepEqual(override.entries,entries);
  assert.equal(override.effective.version,'tenant3/session2');assert.equal(override.applies_to,'future_segments');
  assert.equal(override.content_hash,'a'.repeat(64));
 });
 test('04 glossary rejects malformed versions mode payload hash syntax and mismatching effective override',()=>{
  for(const edit of [v=>v.version=true,v=>v.effective.version='tenant03/session0',v=>v.effective.version+='\n',v=>v.effective.version='tenant3/session1',v=>v.effective.version='tenant9007199254740992/session0',v=>v.content_hash='A'.repeat(64),v=>v.effective.content_hash='not-hash',v=>v.override=true,v=>v.applies_to='all_segments']){const value=glossary();edit(value);invalid(()=>validateGlossaryDocument(value));}
  const v=glossary([],1);v.effective.entries=[{source:'X',target:'Y'}];invalid(()=>validateGlossaryDocument(v));
  const unknown=glossary();unknown.private='DROP';unknown.effective.private='DROP';assert.ok(!JSON.stringify(validateGlossaryDocument(unknown)).includes('DROP'));
 });
 test('05 glossary TSV enforces 50 terms 80 scalar lengths total4000 controls and honest ASCII collision checks',()=>{
  const entries=[{source:'  ＡBC ',target:'原樣 e\u0301𠮷'}];assert.deepEqual(parseGlossaryText(formatGlossaryText(entries)+'\r\n'),entries);assert.deepEqual(parseGlossaryText(''),[]);assert.equal(formatGlossaryText(null),'');
  for(const text of ['x','x\ty\textra','\tword','x\t','ＡBC\tx\n abc \ty','x\ty\n\n','x\t\u200d','x\t\ud800','x\t\u2028','x\t'+'𠮷'.repeat(81),'\ufdfa'.repeat(5)+'\ty'])assert.throws(()=>parseGlossaryText(text),{code:'manage_invalid_request'});
  assert.equal(parseGlossaryText(Array.from({length:50},(_,i)=>'s'+i+'\t目標').join('\n')).length,50);
  assert.throws(()=>parseGlossaryText(Array.from({length:51},(_,i)=>'s'+i+'\t目標').join('\n')),{code:'manage_invalid_request'});
  assert.throws(()=>parseGlossaryText(Array.from({length:50},(_,i)=>('s'+i).padEnd(80,'x')+'\t'+'y'.repeat(80)).join('\n')),{code:'manage_invalid_request'});
  // JS does not certify Python casefold: server must reject this Unicode collision.
  assert.equal(parseGlossaryText('Straße\tx\nSTRASSE\ty').length,2);
 });
 test('06 retention metadata preserves literal status and strict decimal parser excludes misleading values',()=>{
  for(const value of ['0','1','365'])assert.equal(parseRetentionDays(value),Number(value));
  for(const value of ['',true,0,'01',' 1','1 ','1.0','1e2','+1','-1','NaN','366','1\n'])assert.throws(()=>parseRetentionDays(value),{code:'manage_invalid_request'});
  const raw=retention({private:'DROP',state:'DROP'}),valid=validateRetentionDocument(raw,sid);assert.ok(!JSON.stringify(valid).includes('DROP'));assert.equal(valid.version,4);
  for(const patch of [{session_id:'other'},{version:0},{retention_days:true},{expires_at:Infinity},{completed:0},{accessible:false},{original_audio_stored:true},{deletion_scope:'everything'},{needs_contract:['database_backups']},{expired:true}])invalid(()=>validateRetentionDocument(retention(patch),sid));
  assert.equal(validateRetentionDocument(retention({expired:true,accessible:false,expires_at:1}),sid).expired,true);
 });
 test('07 management protocol exact fields sidepanel sender restriction and finite error surface',async()=>{
  for(const card of ['roles','glossary','retention']){
    const fields={clientRequestId:client,loadToken:client2,expectedVersion:0,...(card==='roles'?{userId:'user-A',role:'viewer',revoked:false,confirmed:true}:card==='glossary'?{entries:null}:{retentionDays:0})};
    assert.equal(validMessage(message('worker','manage.'+card+'.save',fields),'worker'),true);
    for(const patch of [{url:base},{body:{}},{tenantId:'team-A'},{expectedVersion:true},{expectedVersion:Number.MAX_SAFE_INTEGER},{loadToken:client2+'\n'}])assert.equal(validMessage(message('worker','manage.'+card+'.save',{...fields,...patch}),'worker'),false);
  }
  for(const clientRequestId of ['a'.repeat(15),client+'\r','é'.repeat(16)])assert.equal(validMessage(message('worker','manage.roles.load',{clientRequestId}),'worker'),false);
  let listener,handled=0;const runtime={id:'fixture',getURL:path=>'chrome-extension://fixture/'+path,onMessage:{addListener(fn){listener=fn;}}};installMessageHandler(runtime,'worker','sidepanel.html',()=>{handled++;});
  for(const sender of [{id:'fixture',url:runtime.getURL('offscreen.html')},{id:'fixture',url:runtime.getURL('sidepanel.html')+'?x=1'},{id:'other',url:runtime.getURL('sidepanel.html')},{id:'fixture',url:runtime.getURL('sidepanel.html'),tab:{id:1}}]){let reply;assert.equal(listener(message('worker','manage.roles.load',{clientRequestId:client}),sender,value=>{reply=value;}),false);assert.equal(reply.error,'invalid_extension_message');}
  assert.equal(handled,0);for(const code of MANAGEMENT_ERRORS)assert.equal(safeError({code}),code);assert.equal(safeError({code:'manage_private_body'}),'operation_failed');assert.equal(Object.isFrozen(MANAGEMENT_ERRORS),true);
 });
 test('08 selected full identity host grant local idle and actual auth TTL are required before HTTP',async()=>{
  for(const [change,code] of [[h=>delete h.session.data.captionSelectedSession,'manage_selection_required'],[h=>delete h.session.data.captionAuth.userId,'manage_scope_changed'],[h=>h.session.data.captionAuth.expiresAt=Date.now()-1,'manage_login_required'],[h=>h.permission=false,'manage_permission_required'],[h=>h.exists=true,'manage_busy'],[h=>h.session.data.captionRun={id:sid},'manage_busy']]){const h=harness();change(h);await assert.rejects(load(h),{code});assert.equal(h.log.length,0);}
  const h=harness();h.session.data.captionSelectedSession.permissions={read:false,owner:false};const result=await load(h);assert.equal(result.document.roles[0].revoked,0);await cancel(h);
 });
 test('09 explicit loads use bounded detached envelopes no policy polling or private persistence',async()=>{
  const h=harness();await h.request('status');assert.equal(h.log.some(entry=>/\/(roles|glossary|retention)$/.test(entry.path)),false);
  const value=await load(h);assert.deepEqual(Object.keys(value).sort(),['clientRequestId','loadToken','sessionId','tenantId','expiresAtMs','document'].sort());assert.match(value.loadToken,/^[A-Za-z0-9_-]{16,128}$/);assert.ok(value.expiresAtMs<=Date.now()+300000);assert.equal(validateRoleDocument(value.document).roles[0].revoked,false);
  value.document.roles[0].version=77;await save(h,'roles',value);assert.equal(calls(h,'/roles','POST').length,1);assert.ok(!JSON.stringify(h.session.writes).includes('reader-A'));assert.ok(!JSON.stringify(h.local.writes).includes('reader-A'));
 });
 test('10 every roles glossary load has fresh current owner read tenant SID explicit expiry before and after',async()=>{
  for(const patch of [{id:'other'},{tenant_id:'other'},{expires_at:undefined},{expires_at:'1'},{expires_at:Date.now()/1000-1},{permissions:{read:1,owner:true}},{permissions:{read:true,owner:false}}]){const h=harness();Object.assign(h.snapshot,patch);await assert.rejects(load(h),problem=>MANAGEMENT_ERRORS.includes(problem.code));assert.equal(calls(h,'/roles').length,0);}
  for(const card of ['roles','glossary']){const h=harness();h.intercept=entry=>{if(entry.path.endsWith('/'+card))h.snapshot.permissions.owner=false;};await assert.rejects(load(h,card),{code:'manage_forbidden'});assert.equal(h.session.data.captionSelectedSession.permissions.owner,false);}
 });
 test('11 all mutations require fresh idle state all known tracks ended and glossary incomplete',async()=>{
  for(const card of ['roles','glossary','retention'])for(const change of [h=>h.snapshot.state='capturing',h=>h.snapshot.tracks=[{id:'active',state:'draining'}],h=>delete h.snapshot.tracks]){const h=harness(),meta=await load(h,card);change(h);await assert.rejects(save(h,card,meta),problem=>['manage_busy','manage_invalid_response'].includes(problem.code));assert.equal(calls(h,'/'+card,'POST').length,0);await cancel(h);}
  const h=harness(),meta=await load(h,'glossary');h.snapshot.completed=true;await assert.rejects(save(h,'glossary',meta),{code:'manage_busy'});assert.equal(calls(h,'/glossary','POST').length,0);await cancel(h);
 });
 test('12 retention GET after expiry reads no content snapshot and token remains bounded only by authTTL',async()=>{
  const h=harness();h.snapshot.expires_at=1;h.session.data.captionSelectedSession.expires_at=1;h.retention=retention({expires_at:1,expired:true,accessible:false});h.intercept=entry=>{if(entry.path==='/v1/sessions/'+sid)throw new Error('Forbidden content snapshot');};
  const loaded=await load(h,'retention');assert.equal(loaded.document.expired,true);assert.equal(calls(h,'/'+sid).length,0);assert.ok(loaded.expiresAtMs>Date.now());assert.ok(loaded.expiresAtMs<=Date.now()+300000);assert.ok(loaded.expiresAtMs<=h.session.data.captionAuth.expiresAt);const count=h.log.length;await assert.rejects(save(h,'retention',loaded),{code:'manage_expired'});assert.equal(h.log.length,count);await cancel(h);
 });
 test('13 roles save CAS uses selected compound row version or explicit newgrant0 and checks returned Bool payload',async()=>{
  const h=harness(),meta=await load(h);await assert.rejects(save(h,'roles',meta,{expectedVersion:0}),{code:'manage_reload_required'});assert.equal(calls(h,'/roles','POST').length,0);
  const result=await save(h,'roles',meta);assert.deepEqual(result.document,{role:row({revoked:true,version:3})});assert.deepEqual(JSON.parse(calls(h,'/roles','POST')[0].options.body),{user_id:'reader-A',role:'viewer',revoked:true,expected_version:2});
  const next=await load(h,'roles',client3);const added=await save(h,'roles',next,{userId:'new-user',role:'collector',expectedVersion:0,revoked:false});assert.equal(added.document.role.version,1);
 });
 test('14 glossary saved null empty and original terms verified with expected+1 and allow_active false',async()=>{
  for(const entries of [null,[],[{target:'繁體原樣',source:' Ａ詞 e\u0301 '}]]){const h=harness(),meta=await load(h,'glossary');const result=await save(h,'glossary',meta,{entries});assert.equal(result.document.version,1);assert.deepEqual(result.document.entries,entries);assert.deepEqual(JSON.parse(calls(h,'/glossary','POST')[0].options.body),{expected_version:0,entries,allow_active:false});}
 });
 test('15 retention loaded policy version separate from caption version and immediate expiry returns confirmed metadata',async()=>{
  const h=harness(),meta=await load(h,'retention');await assert.rejects(save(h,'retention',meta,{expectedVersion:91}),{code:'manage_reload_required'});const before=calls(h,'/'+sid).length;
  h.intercept=entry=>entry.path.endsWith('/retention')&&entry.options.method==='POST'?response(retention({retention_days:1,version:5,expires_at:1,expired:true,accessible:false})):undefined;
  const result=await save(h,'retention',meta,{retentionDays:1});assert.equal(result.document.expired,true);assert.equal(result.document.version,5);assert.equal(calls(h,'/'+sid).length-before,1);assert.equal(h.session.data.captionSelectedSession.permissions.read,false);assert.deepEqual(JSON.parse(calls(h,'/retention','POST')[0].options.body),{retention_days:1,expected_version:4});
 });
 test('16 dedicated JSON reader caps each response1MiB rejects MIME encoding canonical lengths no generic json',async()=>{
  for(const options of [{headers:{'content-type':'application/json; charset=latin1'}},{headers:{'content-type':'application/json, application/json'}},{headers:{'content-encoding':'gzip'}},{headers:{'content-encoding':1}},{headers:{'content-length':'01'}},{headers:{'content-length':1}},{headers:{'content-length':'1'}},{headers:{'content-length':String(1024*1024+1)}}]){const h=harness(),reply=response(h.roles,options);h.intercept=entry=>entry.path.endsWith('/roles')?reply:undefined;await assert.rejects(load(h),problem=>['manage_invalid_response','manage_too_large'].includes(problem.code));assert.equal(reply.metrics.json,0);assert.ok(reply.metrics.cancel>0);}
  const h=harness(),reply=response(null,{parts:[new Uint8Array(600000).fill(32),new Uint8Array(600000).fill(32)]});h.intercept=entry=>entry.path.endsWith('/roles')?reply:undefined;await assert.rejects(load(h),{code:'manage_too_large'});assert.ok(reply.metrics.cancel>0);
 });
 test('17 fatal UTF8 complete streams split Unicode and actual header/body lengths verified for fresh authority too',async()=>{
  for(const raw of [new Uint8Array([0xc3,0x28]),new Uint8Array([0xe2,0x82])]){const h=harness(),reply=response(null,{raw});h.intercept=entry=>entry.path.endsWith('/roles')?reply:undefined;await assert.rejects(load(h),{code:'manage_invalid_response'});assert.equal(reply.metrics.json,0);}
  const h=harness(),payload=encoder.encode(JSON.stringify(h.glossary)),at=payload.findIndex(byte=>byte>=0xe0),reply=response(null,{parts:[payload.slice(0,at+1),payload.slice(at+1)],headers:{'content-length':String(payload.length),'content-type':'application/json; charset="utf-8"'}});h.intercept=entry=>entry.path.endsWith('/glossary')?reply:undefined;assert.equal((await load(h,'glossary')).document.effective.entries[0].target,'工作区');await cancel(h);
  const bad=harness();bad.snapshot.private='x'.repeat(1024*1024);await assert.rejects(load(bad),{code:'manage_too_large'});assert.equal(calls(bad,'/roles').length,0);
 });
 test('18 conflict uncertain transport and malformed success freeze loaded token with no GET retry or optimistic echo',async()=>{
  for(const mode of ['conflict','uncertain','version','payload','roleType']){const h=harness(),meta=await load(h);h.intercept=entry=>{if(!entry.path.endsWith('/roles')||entry.options.method!=='POST')return;if(mode==='uncertain')throw new Error('PRIVATE transport body');return response(mode==='version'?{role:row({revoked:true,version:9})}:mode==='payload'?{role:row({revoked:false,version:3})}:mode==='roleType'?{role:row({revoked:1,version:3})}:null,{status:mode==='conflict'?409:200});};await assert.rejects(save(h,'roles',meta),problem=>MANAGEMENT_ERRORS.includes(problem.code));const count=h.log.length;await assert.rejects(save(h,'roles',meta,{},client3),{code:'manage_reload_required'});assert.equal(h.log.length,count);assert.equal(calls(h,'/roles','GET').length,1);assert.equal(calls(h,'/roles','POST').length,1);assert.equal(calls(h,'/roles','POST')[0].options.headers['Idempotency-Key'],undefined);await cancel(h);}
 });
 test('19 foreign tokens wrongcard and priorCancel never erase current loaded policy',async()=>{
  const h=harness(),old=await load(h),next=await load(h,'retention',client2);assert.equal((await cancel(h,client,old.loadToken)).cancelled,false);await assert.rejects(save(h,'roles',old),{code:'manage_reload_required'});await assert.rejects(save(h,'glossary',next,{expectedVersion:4}),{code:'manage_reload_required'});assert.equal((await save(h,'retention',next)).document.version,5);
 });
 test('20 current401 before body afterCancel revokes credential while old full identity never clears successor',async()=>{
  for(const [change,preservesAuth] of [[null,false],[h=>h.session.data.captionAuth={...h.session.data.captionAuth,token:'next-token',generation:'auth-B'},true],[h=>h.session.data.captionAuth.expiresAt+=1,true],[h=>h.session.data.captionSelectedSession.id='session-B',false]]){const h=harness(),gate=deferred(),entered=deferred(),reply=response(null,{status:401,raw:encoder.encode('PRIVATE invalid JSON')});h.intercept=async entry=>{if(entry.path.endsWith('/roles')){entered.resolve();return gate.promise;}};const pending=load(h),rejected=assert.rejects(pending,problem=>['manage_login_required','manage_scope_changed'].includes(problem.code));await entered.promise;await cancel(h);change?.(h);gate.resolve(reply);await rejected;assert.equal(reply.metrics.read,0);assert.equal(reply.metrics.json,0);assert.equal(!!h.session.data.captionAuth,preservesAuth);await turn();}
 });
 test('21 same-scope late403404410 afterCancel still invalidates successor through fullidentity before nonce',async()=>{
  for(const status of [403,404,410]){const h=harness(),gate=deferred(),entered=deferred();let first=true;const reply=response(null,{status,raw:encoder.encode('PRIVATE invalid JSON')});h.intercept=async entry=>{if(entry.path.endsWith('/roles')&&first){first=false;entered.resolve();return gate.promise;}};const pending=load(h),rejected=assert.rejects(pending,{code:status===403?'manage_forbidden':status===410?'manage_expired':'manage_scope_changed'});await entered.promise;await cancel(h);const next=await load(h,'roles',client2);gate.resolve(reply);await rejected;assert.equal(reply.metrics.read,0);assert.equal(h.session.data.captionSelectedSession.permissions.owner,false);await assert.rejects(save(h,'roles',next),{code:'manage_reload_required'});}
  const h=harness(),gate=deferred(),entered=deferred();h.intercept=async entry=>{if(entry.path.endsWith('/roles')){entered.resolve();return gate.promise;}};const pending=load(h),rejected=assert.rejects(pending,{code:'manage_scope_changed'});await entered.promise;await cancel(h);h.session.data.captionAuth.token='next-token';gate.resolve(response(null,{status:403}));await rejected;assert.equal(h.session.data.captionSelectedSession.permissions.owner,true);
 });
 test('22 cancelled late success cannot replace next baseline or release next operation busy owner',async()=>{
  const h=harness(),oldGate=deferred(),newGate=deferred(),oldEntered=deferred(),newEntered=deferred();let count=0;h.intercept=async entry=>{if(entry.path.endsWith('/roles')){if(++count===1){oldEntered.resolve();return oldGate.promise;}if(count===2){newEntered.resolve();return newGate.promise;}}};
  const old=load(h),oldRejected=assert.rejects(old,{code:'manage_cancelled'});await oldEntered.promise;await cancel(h);const next=load(h,'roles',client2);await newEntered.promise;oldGate.resolve(response(h.roles));await oldRejected;await assert.rejects(load(h,'retention',client3),{code:'manage_busy'});newGate.resolve(response(h.roles));const loaded=await next;assert.equal((await cancel(h,client)).cancelled,false);assert.equal((await save(h,'roles',loaded)).document.role.version,3);
 });
 test('23 content export directory lifecycle work excludes management and clears management before awaits',async()=>{
  const h=harness(),gate=deferred(),entered=deferred();h.intercept=async entry=>{if(entry.path.endsWith('/roles')){entered.resolve();return gate.promise;}};const pending=load(h),rejected=assert.rejects(pending);await entered.promise;
  await assert.rejects(h.request('content.search',{clientRequestId:client2,query:'fixture',offset:0}),{code:'content_busy'});await assert.rejects(h.request('export.prepare',{clientRequestId:client2,format:'txt',edition:'machine'}),{code:'export_busy'});await assert.rejects(h.request('sessions.list'),{code:'busy'});await h.request('stop.all');gate.resolve(response(h.roles));await rejected;
  const d=harness(),directoryGate=deferred(),directoryEntered=deferred();d.intercept=async entry=>{if(entry.path==='/v1/workspaces'){directoryEntered.resolve();return directoryGate.promise;}};const directory=d.request('workspaces.list');await directoryEntered.promise;await assert.rejects(load(d),{code:'manage_busy'});directoryGate.resolve(response({workspaces:[d.workspace],active_tenant_id:'team-A'}));await directory;
  const c=harness(),meta=await load(c);await c.request('content.search',{clientRequestId:client2,query:'fixture',offset:0});await assert.rejects(save(c,'roles',meta),{code:'manage_reload_required'});
 });
 test('24 normal polls preserve baseline fresh ownerloss invalidates restart reloads and source stays memory only',async()=>{
  const h=harness(),meta=await load(h);await h.request('snapshot');await h.request('status');assert.equal((await save(h,'roles',meta)).document.role.version,3);
  for(const patch of [{permissions:{read:false,owner:true}},{permissions:{read:true,owner:false}},{expires_at:1}]){const current=harness(),loaded=await load(current);Object.assign(current.snapshot,patch);await current.request('snapshot');await assert.rejects(save(current,'roles',loaded),{code:'manage_reload_required'});}
  const restarted=harness(),loaded=await load(restarted),controller=createWorkerController(restarted.chrome,restarted.fetcher);await assert.rejects(controller.handle(message('worker','manage.roles.save',{clientRequestId:client2,loadToken:loaded.loadToken,userId:'reader-A',role:'viewer',revoked:true,expectedVersion:2,confirmed:true})),{code:'manage_reload_required'});await cancel(restarted);
  const source=await readFile(new URL('../../apps/chrome-extension/src/session-management.mjs',import.meta.url),'utf8');assert.doesNotMatch(source,/localStorage|sessionStorage|chrome\.storage|console\.|clipboard|writeFile|innerHTML/);assert.match(source,/BODY_BYTES=65536/);assert.match(source,/MAX_BYTES=1024\*1024/);
 });
