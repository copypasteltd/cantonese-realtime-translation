/** Real extension Worker with synthetic Chrome/fetch. No network, audio or browser. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createWorkerController} from '../../apps/chrome-extension/src/worker-core.mjs';
import {message,validMessage,installMessageHandler} from '../../apps/chrome-extension/src/messages.mjs';
const base='https://captions.example.test',A='request-A-000000000000000',B='request-B-000000000000000',C='request-C-000000000000000';
const clone=structuredClone,deferred=()=>{let resolve;const promise=new Promise(r=>resolve=r);return{promise,resolve};};
const area=initial=>{const data=clone(initial);return{data,get:async k=>({[k]:clone(data[k])}),set:async v=>Object.assign(data,clone(v)),remove:async k=>{delete data[k];}};};
function harness(){
 const auth={base,token:'private-fixture-bearer',expiresAt:Date.now()+600000,generation:'auth-A',userId:'user-A',tenantId:'tenant-A'};
 const session=area({captionAuth:auth}),local=area({captionSettings:{base}});
 const h={session,local,log:[],intercept:null,offscreen:false,grant:true,rows:[{login_id:'login_A',kind:'bearer',created_at:null,expires_at:Date.now()/1000+600,is_current:true},{login_id:'login_B',kind:'cookie',created_at:100,expires_at:Date.now()/1000+600,is_current:false}]};
 h.chrome={storage:{session,local},runtime:{id:'fixture-extension',getURL:p=>'chrome-extension://fixture-extension/'+p,getContexts:async()=>h.offscreen?[{}]:[],sendMessage:async()=>({ok:true,data:{sources:[],events:[],drainConfirmed:true}})},permissions:{contains:async()=>h.grant},offscreen:{closeDocument:async()=>{h.offscreen=false;}},tabs:{query:async()=>[{id:1}]}};
 h.fetcher=async(url,options)=>{
  const parsed=new URL(url),request={url,path:parsed.pathname,options};h.log.push(request);
  if(h.intercept){const response=await h.intercept(request);if(response!==undefined)return response;}
  if(options.headers.Authorization!=='Bearer '+session.data.captionAuth?.token)return new Response('private malformed401',{status:401});
  if(request.path==='/v1/auth/logins'){
   const after=parsed.searchParams.get('after'),rows=h.rows.filter(r=>after===null||r.login_id>after),page=rows.slice(0,50);
   return Response.json({logins:page,limit:50,next_after:rows.length>50?page.at(-1).login_id:null,scope:'account_credentials',device_identity:'not_attested'});
  }
  if(request.path==='/v1/auth/logins/revoke'){
   const body=JSON.parse(options.body);
   if(body.current_password!=='fixture current password')return new Response('do not expose private password message',{status:403});
   const row=h.rows.find(r=>r.login_id===body.login_id);if(!row)return Response.json({error:{code:'login_not_found'}},{status:404});
   h.rows=h.rows.filter(r=>r!==row);return Response.json({ok:true,revoked_login_id:row.login_id,requires_login:row.is_current,revoked_tracks:row.is_current?1:2,scope:'selected_credential_only'});
  }
  throw new Error('Unexpected account fixture endpoint '+request.path);
 };
 h.controller=createWorkerController(h.chrome,h.fetcher);h.request=(type,fields={})=>h.controller.handle(message('worker',type,fields));return h;
}
const load=(h,id=A,after)=>h.request('login.list',{clientRequestId:id,...(after?{after}:{})});
const revoke=(h,loaded,target='login_B',id=B,password='fixture current password')=>h.request('login.revoke',{clientRequestId:id,loadToken:loaded.loadToken,loginId:target,currentPassword:password,confirmed:true});
const cancel=(h,id,token)=>h.request('login.cancel',{clientRequestId:id,...(token?{loadToken:token}:{})});

test('account listing needs no selected workspace or content and emits only secret-free login metadata',async()=>{
 const h=harness(),loaded=await load(h);assert.equal(loaded.page.device_identity,'not_attested');assert.equal(loaded.page.logins[0].created_at,null);assert.equal(loaded.page.logins[0].is_current,true);
 assert.deepEqual(h.log.map(r=>r.path),['/v1/auth/logins']);assert.equal(h.session.data.captionSelectedSession,undefined);
 for(const text of ['private-fixture-bearer','tenant-A','user-A','csrf','source_text'])assert.ok(!JSON.stringify(loaded).includes(text));
 assert.ok(!JSON.stringify(h.session.data).includes(loaded.loadToken));assert.ok(!JSON.stringify(h.local.data).includes('login_A'));
 await cancel(h,A,loaded.loadToken);
});

test('listing keyset pages replaces fifty rows and preserves exact opaque after boundary',async()=>{
 const h=harness();h.rows=Array.from({length:73},(_,i)=>({login_id:'login_'+String(i).padStart(3,'0'),kind:'bearer',created_at:null,expires_at:9999999999,is_current:i===0}));
 const first=await load(h);assert.equal(first.page.logins.length,50);assert.equal(first.page.next_after,'login_049');
 const next=await load(h,B,first.page.next_after);assert.equal(next.page.logins.length,23);assert.equal(next.page.logins[0].login_id,'login_050');assert.equal(next.page.next_after,null);
 assert.equal(new URL(h.log.at(-1).url).searchParams.get('after'),'login_049');await cancel(h,B,next.loadToken);
});

test('target-other revocation is one POST and leaves current auth and unrelated login intact',async()=>{
 const h=harness(),loaded=await load(h),result=await revoke(h,loaded);
 assert.equal(result.result.requires_login,false);assert.equal(result.result.revoked_login_id,'login_B');assert.equal(h.session.data.captionAuth.token,'private-fixture-bearer');assert.deepEqual(h.rows.map(r=>r.login_id),['login_A']);
 assert.equal(h.log.filter(r=>r.options.method==='POST').length,1);assert.equal(h.log.some(r=>/logout|revoke-all|complete/.test(r.path)),false);
 const post=h.log.find(r=>r.options.method==='POST');assert.deepEqual(JSON.parse(post.options.body),{login_id:'login_B',current_password:'fixture current password',confirmed:true});assert.equal(post.options.headers['Idempotency-Key'],undefined);
 await assert.rejects(revoke(h,loaded,'login_A',C));assert.equal(h.log.filter(r=>r.options.method==='POST').length,1);
});

test('wrong current password403 is not account/resource revocation and cannot automatically retry',async()=>{
 const h=harness(),loaded=await load(h);await assert.rejects(revoke(h,loaded,'login_B',B,'incorrect fixture'),{code:'login_wrong_password'});
 assert.equal(h.session.data.captionAuth.token,'private-fixture-bearer');assert.equal(h.rows.length,2);const before=h.log.length;
 await assert.rejects(revoke(h,loaded,'login_B',C));assert.equal(h.log.length,before);
});

test('valid current-login receipt clears local account without issuing logout or touching unrelated credentials',async()=>{
 const h=harness(),loaded=await load(h),result=await revoke(h,loaded,'login_A');
 assert.equal(result.result.requires_login,true);assert.equal(h.session.data.captionAuth,undefined);assert.equal(h.session.data.captionSelectedSession,undefined);assert.deepEqual(h.rows.map(r=>r.login_id),['login_B']);
 assert.equal(h.log.some(r=>/logout|revoke-all|complete/.test(r.path)),false);
});

test('confirmed self success after Cancel remains authoritative while new-login replacement is protected',async()=>{
 for(const replace of [false,true]){
  const h=harness(),loaded=await load(h),gate=deferred(),entered=deferred();
  h.intercept=async request=>{if(request.path.endsWith('/revoke')){entered.resolve();return gate.promise;}};
  const pending=revoke(h,loaded,'login_A');const outcome=pending.then(value=>({value}),error=>({error}));await entered.promise;await cancel(h,B,loaded.loadToken);
  if(replace)h.session.data.captionAuth={...h.session.data.captionAuth,token:'new-account-bearer',generation:'auth-B'};
  gate.resolve(Response.json({ok:true,revoked_login_id:'login_A',requires_login:true,revoked_tracks:1,scope:'selected_credential_only'}));
  const result=await outcome;
  if(replace){assert.ok(result.error);assert.equal(h.session.data.captionAuth.token,'new-account-bearer');}
  else{assert.equal(result.value.result.requires_login,true);assert.equal(h.session.data.captionAuth,undefined);}
 }
});

test('current401 is status-first but old-account401 never clears a replacement login',async()=>{
 const h=harness();h.intercept=async()=>new Response('malformed secret401',{status:401});await assert.rejects(load(h),{code:'login_required'});assert.equal(h.session.data.captionAuth,undefined);
 const old=harness(),gate=deferred(),entered=deferred();old.intercept=async()=>{entered.resolve();return gate.promise;};const pending=load(old);const rejected=assert.rejects(pending);await entered.promise;
 old.session.data.captionAuth={...old.session.data.captionAuth,token:'successor',generation:'auth-B'};gate.resolve(new Response('old401',{status:401}));await rejected;assert.equal(old.session.data.captionAuth.token,'successor');
});

test('foreign token or unloaded ID cannot erase/use successor baseline and old Cancel does not affect it',async()=>{
 const h=harness(),first=await load(h);await cancel(h,A,first.loadToken);const next=await load(h,B);await cancel(h,A,first.loadToken);
 await assert.rejects(revoke(h,first,'login_B',C));await assert.rejects(revoke(h,next,'not-loaded',C));const result=await revoke(h,next,'login_B',C);assert.equal(result.result.revoked_login_id,'login_B');
});

test('malformed self claim, login page metadata and invalid body fields fail closed without guessed teardown',async()=>{
 const h=harness(),loaded=await load(h);h.intercept=async request=>request.path.endsWith('/revoke')?Response.json({ok:true,revoked_login_id:'login_B',requires_login:true,revoked_tracks:0,scope:'selected_credential_only'}):undefined;
 await assert.rejects(revoke(h,loaded,'login_B'),{code:'login_invalid_response'});assert.equal(h.session.data.captionAuth.token,'private-fixture-bearer');
 for(const fields of [{loginId:'not-loaded'},{currentPassword:' '},{confirmed:false},{confirmed:1},{path:'/v1/private'},{loadToken:'short'}])assert.equal(validMessage(message('worker','login.revoke',{clientRequestId:A,loadToken:B,loginId:'login_A',currentPassword:'fixture',confirmed:true,...fields}),'worker'),fields.loginId==='not-loaded');
});

test('account messages stay exact sidepanel capabilities and startup bypass waits only trusted storage, not content reconcile',async()=>{
 const h=harness();let listener,called=0;installMessageHandler({...h.chrome.runtime,onMessage:{addListener:fn=>listener=fn}},'worker',m=>m.type==='track.renew'?'offscreen.html':'sidepanel.html',()=>{called++;return null;});const value=message('worker','login.list',{clientRequestId:A});
 for(const sender of [{id:'external',url:h.chrome.runtime.getURL('sidepanel.html')},{id:h.chrome.runtime.id,url:h.chrome.runtime.getURL('offscreen.html')},{id:h.chrome.runtime.id,url:h.chrome.runtime.getURL('sidepanel.html'),tab:{id:1}}])assert.equal(listener(value,sender,()=>{}),false);
 assert.equal(called,0);assert.equal(listener(value,{id:h.chrome.runtime.id,url:h.chrome.runtime.getURL('sidepanel.html')},()=>{}),true);await Promise.resolve();assert.equal(called,1);
 const entry=await readFile(new URL('../../apps/chrome-extension/src/service-worker.mjs',import.meta.url),'utf8');assert.match(entry,/login\.list.*login\.revoke.*login\.cancel/);assert.match(entry,/account\?trusted:ready/);
 const manifest=JSON.parse(await readFile(new URL('../../apps/chrome-extension/src/manifest.json',import.meta.url),'utf8'));assert.deepEqual(manifest.permissions,['tabCapture','offscreen','storage','sidePanel']);assert.equal(manifest.content_scripts,undefined);
});
