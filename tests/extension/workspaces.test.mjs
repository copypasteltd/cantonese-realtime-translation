import test from 'node:test';
import assert from 'node:assert/strict';
import {createWorkerController} from '../../apps/chrome-extension/src/worker-core.mjs';
import {message,validMessage,validCursor,installMessageHandler} from '../../apps/chrome-extension/src/messages.mjs';

const base='http://127.0.0.1:18930';
const turn=()=>new Promise(resolve=>setImmediate(resolve));
const deferred=()=>{let resolve;const promise=new Promise(yes=>{resolve=yes;});return {promise,resolve};};
const area=initial=>{const data=structuredClone(initial);return {data,get:async key=>({[key]:structuredClone(data[key])}),set:async values=>Object.assign(data,structuredClone(values)),remove:async key=>{delete data[key];}};};
const scopes=(role)=>({read:true,capture:['owner','collector'].includes(role),control:['owner','controller'].includes(role),owner:role==='owner',export:role==='owner',edit:role==='owner'});
const response=(data,status=200)=>({ok:status>=200&&status<300,status,json:async()=>structuredClone(data)});
function mockChrome({role='collector',legacy=false}={}){
  const log=[],credentials=new Map([['token-A',{userId:'user-A',tenantId:'team-A'}]]),workspaces=[{id:'team-A',name:'Alpha',role:'member'},{id:'team-B',name:'Beta',role:'org_admin'}];
  const session=area({captionAuth:{base,token:'token-A',expiresAt:Date.now()+600000,generation:'auth-A',...(legacy?{}:{userId:'user-A',tenantId:'team-A',workspace:workspaces[0]})}}),local=area({});
  const snapshots=new Map([['shared-A',{id:'shared-A',title:'Shared alpha',state:'created',completed:false,permissions:scopes(role),version:1,tenant:'team-A'}],['shared-B',{id:'shared-B',title:'Shared beta',state:'created',completed:false,permissions:scopes('viewer'),version:1,tenant:'team-B'}]]);
  const audio={sources:[],events:[],drainConfirmed:true};let exists=false,next=0;
  const h={log,session,local,audio,snapshots,credentials,workspaces,intercept:null,drain:null,prepare:null,documentGate:null};
  const runtime={id:'ours',getURL:path=>'chrome-extension://ours/'+path,getContexts:async()=>exists?[{}]:[],sendMessage:async value=>{
    log.push({offscreen:value.type});
    if(value.type==='offscreen.prepare'){if(h.prepare)await h.prepare.promise;audio.sources.push({source:value.source,state:'prepared'});}
    if(value.type==='offscreen.attach')Object.assign(audio.sources.find(item=>item.source===value.source),{state:'capturing',sessionId:value.sessionId,trackId:value.trackId});
    if(value.type==='offscreen.stopAll'){if(h.drain)await h.drain.promise;audio.sources=[];}
    return {ok:true,data:structuredClone(audio)};
  }};
  const chrome={runtime,storage:{session,local},permissions:{contains:async()=>true},tabs:{query:async()=>[{id:7}]},tabCapture:{getMediaStreamId:async()=>{log.push({streamId:true});return 'fixture-stream-id';}},offscreen:{createDocument:async()=>{log.push({createDocument:true});if(h.documentGate)await h.documentGate.promise;exists=true;},closeDocument:async()=>{log.push({closeDocument:true});exists=false;}}};
  const fetcher=async(url,options)=>{
    const parsed=new URL(url),path=parsed.pathname,body=options.body===undefined?undefined:JSON.parse(options.body),request={url,path,search:parsed.search,options,body};log.push(request);
    if(h.intercept){const intercepted=await h.intercept(request);if(intercepted!==undefined)return intercepted;}
    if(path==='/v1/auth/client-login'){
      const account=body.email.startsWith('b')?'B':'A',token='login-'+account+'-'+(++next),credential={userId:'user-'+account,tenantId:account==='B'?'team-B':'team-A'};credentials.set(token,credential);
      return response({access_token:token,expires_in:300,...(legacy?{}:{user:{id:credential.userId},tenant:workspaces.find(item=>item.id===credential.tenantId)})});
    }
    const credential=credentials.get(options.headers.Authorization?.replace('Bearer ',''));
    if(!credential)return response({error:{code:'authentication_required'}},401);
    if(path==='/v1/workspaces')return response({workspaces,active_tenant_id:credential.tenantId});
    const workspaceSelect=path.match(new RegExp('^/v1/workspaces/([^/]+)/select$'));
    if(workspaceSelect){credential.tenantId=workspaceSelect[1];return response({user:{id:credential.userId},tenant:workspaces.find(item=>item.id===credential.tenantId)});}
    if(path==='/v1/capabilities')return response({provider_ready:true});
    if(path==='/v1/sessions'&&options.method==='POST'){
      const id='created-'+(++next),snapshot={id,title:body.title,state:'created',completed:false,permissions:scopes('owner'),version:1,tenant:credential.tenantId};snapshots.set(id,snapshot);return response({session:snapshot});
    }
    if(path==='/v1/sessions')return response({sessions:[...snapshots.values()].filter(item=>item.tenant===credential.tenantId)});
    const match=path.match(new RegExp('^/v1/sessions/([^/]+)(.*)$')),snapshot=snapshots.get(match?.[1]);
    if(!snapshot||snapshot.tenant!==credential.tenantId||snapshot.revoked)return response({error:{code:'session_not_found'}},404);
    if(match[2]==='/complete'){snapshot.completed=true;snapshot.state='completed';return response({state:'completed'});}
    if(match[2]==='/tracks')return response({track:{id:'track-'+(++next),epoch:7},stream_token:'stream-only-fixture',ws_url:'/v1/streams',expires_in:300});
    if(match[2]==='/events')return response({events:[],cursor:'9223372036854775807',resync_required:false,snapshot});
    return response(snapshot);
  };
  Object.assign(h,{chrome,fetcher,controller:createWorkerController(chrome,fetcher)});return h;
}
const request=(h,type,fields={})=>h.controller.handle(message('worker',type,fields));
const calls=(h,path)=>h.log.filter(item=>item.path===path);
const completions=h=>h.log.filter(item=>item.path?.endsWith('/complete'));

test('scope messages have exact fields, canonical signed64 decimal cursor and bounded integer limits',()=>{
  for(const type of ['workspaces.list','sessions.list']){assert.equal(validMessage(message('worker',type),'worker'),true);assert.equal(validMessage(message('worker',type,{tenantId:'evil'}),'worker'),false);}
  for(const [type,fields] of [['workspaces.select',{tenantId:'team-A'}],['sessions.select',{sessionId:'shared-A'}],['sessions.create',{title:'会议',scenario:'meeting'}],['events',{after:'9223372036854775807',limit:100}]])assert.equal(validMessage(message('worker',type,fields),'worker'),true);
  for(const cursor of [undefined,0,1n,'','00','01','-1','+1','1.0','1e2',' 1','9223372036854775808','99999999999999999999999999999'])assert.equal(validCursor(cursor),false);
  for(const limit of [0,101,1.1,'2',null])assert.equal(validMessage(message('worker','events',{after:'0',limit}),'worker'),false);
  for(const fields of [{sessionId:'../bad'},{sessionId:'shared-A',url:'/secret'},{sessionId:'shared-A',permissions:{capture:true}}])assert.equal(validMessage(message('worker','sessions.select',fields),'worker'),false);
  for(const fields of [{title:'',scenario:'meeting'},{title:' ',scenario:'meeting'},{title:'a'.repeat(201),scenario:'meeting'},{title:'a',scenario:'admin'}])assert.equal(validMessage(message('worker','sessions.create',fields),'worker'),false);
  assert.equal(validMessage(message('worker','api',{path:'/v1/auth/me'}),'worker'),false);
});

test('exact sidepanel sender can scope; offscreen/content/external cannot gain those capabilities',async()=>{
  const h=mockChrome();let listener,count=0;installMessageHandler({...h.chrome.runtime,onMessage:{addListener:fn=>{listener=fn;}}},'worker',value=>value.type==='track.renew'?'offscreen.html':'sidepanel.html',()=>{count++;});
  for(const sender of [{id:'ours',url:h.chrome.runtime.getURL('offscreen.html')},{id:'ours',url:h.chrome.runtime.getURL('sidepanel.html'),tab:{id:2}},{id:'other',url:h.chrome.runtime.getURL('sidepanel.html')}])assert.equal(listener(message('worker','workspaces.list'),sender,()=>{}),false);
  assert.equal(listener(message('worker','workspaces.list'),{id:'ours',url:h.chrome.runtime.getURL('sidepanel.html')},()=>{}),true);await turn();assert.equal(count,1);
});

test('workspace list, server-selected reconciliation, status summaries never expose bearer or derive capture from org role',async()=>{
  const h=mockChrome({role:'viewer'});assert.deepEqual(await request(h,'workspaces.list'),{workspaces:h.workspaces,active_tenant_id:'team-A'});
  const state=await request(h,'sessions.select',{sessionId:'shared-A'});
  assert.deepEqual(state.workspace,h.workspaces[0]);assert.equal(state.selectedSession.permissions.capture,false);assert.equal(state.selectedSession.permissions.owner,false);
  const list=await request(h,'sessions.list');assert.deepEqual(list.sessions,[state.selectedSession]);
  assert.ok(!JSON.stringify({state,list}).includes('token-A'));assert.ok(!JSON.stringify(h.local.data).includes('token-A'));assert.ok(calls(h,'/v1/sessions/shared-A').length>=1);
  await assert.rejects(request(h,'start.mic'),{code:'capture_not_allowed'});assert.equal(calls(h,'/v1/sessions/shared-A/tracks').length,0);assert.equal(h.log.some(item=>item.createDocument),false);
});

test('viewer/controller are read-only for capture; completed collector is rejected before physical preparation',async()=>{
  for(const role of ['viewer','controller','collector']){
    const h=mockChrome({role});if(role==='collector'){h.snapshots.get('shared-A').completed=true;h.snapshots.get('shared-A').state='completed';}
    await request(h,'sessions.select',{sessionId:'shared-A'});
    await assert.rejects(request(h,'start.mic'),{code:role==='collector'?'session_completed':'capture_not_allowed'});
    assert.equal(h.log.some(item=>item.createDocument),false);assert.equal(calls(h,'/v1/sessions').length,0);
  }
});

test('collector uses selected server session and stop does not complete someone else session',async()=>{
  const h=mockChrome();await request(h,'sessions.select',{sessionId:'shared-A'});await request(h,'start.mic');
  assert.equal(h.session.data.captionRun.id,'shared-A');assert.equal(h.session.data.captionRun.owned,false);assert.equal(h.session.data.captionRun.createdByExtension,false);
  assert.equal(calls(h,'/v1/sessions').length,0);assert.equal(calls(h,'/v1/sessions/shared-A/tracks').length,1);
  await request(h,'stop.all');assert.equal(completions(h).length,0);assert.equal(h.session.data.captionRun,undefined);assert.equal((await request(h,'status')).lastSessionId,'shared-A');
});

test('preexisting server owner is not treated as extension-owned creation',async()=>{
  const h=mockChrome({role:'owner'});await request(h,'sessions.select',{sessionId:'shared-A'});await request(h,'start.mic');await request(h,'stop.all');
  assert.equal(completions(h).length,0);assert.equal(h.snapshots.get('shared-A').completed,false);
});

test('explicit create authenticates selection via GET and only extension-created run completes',async()=>{
  const h=mockChrome(),state=await request(h,'sessions.create',{title:'New meeting',scenario:'meeting'}),id=state.selectedSession.id;
  assert.equal(state.selectedSession.title,'New meeting');assert.equal(state.selectedSession.permissions.capture,true);
  assert.deepEqual(calls(h,'/v1/sessions')[0].body,{title:'New meeting',scenario:'meeting',language_pair:'yue-zh-CN'});assert.equal(calls(h,'/v1/sessions/'+id).length,1);
  await request(h,'start.mic');assert.equal(h.session.data.captionRun.owned,true);assert.equal(h.session.data.captionRun.createdByExtension,true);
  await request(h,'stop.all');assert.equal(completions(h).length,1);const final=await request(h,'status');assert.equal(final.selectedSession.completed,true);assert.equal(final.lastSessionId,id);
});

test('explicit metadata refresh persists latest completion and permissions into next status',async()=>{
 const h=mockChrome();await request(h,'sessions.select',{sessionId:'shared-A'});const changed=h.snapshots.get('shared-A');changed.state='idle';changed.completed=true;changed.permissions=scopes('viewer');
 const snapshot=await request(h,'snapshot');assert.equal(snapshot.completed,true);const status=await request(h,'status');assert.equal(status.selectedSession.completed,true);assert.equal(status.selectedSession.permissions.capture,false);
});
test('events target run, selected, then LAST and preserve full decimal cursor without credential params',async()=>{
  const h=mockChrome();assert.equal(await request(h,'events',{after:'0'}),null);
  await request(h,'sessions.select',{sessionId:'shared-A'});const events=await request(h,'events',{after:'9223372036854775807',limit:1});
  assert.equal(events.cursor,'9223372036854775807');assert.equal(calls(h,'/v1/sessions/shared-A/events').at(-1).search,'?after=9223372036854775807&limit=1');
  await request(h,'start.mic');await request(h,'events',{after:'0'});assert.equal(calls(h,'/v1/sessions/shared-A/events').at(-1).search,'?after=0');
  await request(h,'stop.all');await h.session.remove('captionSelectedSession');assert.equal((await request(h,'events',{after:'0'})).snapshot.id,'shared-A');
  for(const call of h.log.filter(item=>item.url))assert.equal(new URL(call.url).searchParams.has('token'),false);
  const count=h.log.length;await assert.rejects(request(h,'events',{after:'0',limit:101}),{code:'invalid_extension_message'});assert.equal(h.log.length,count);
});

test('selection must GET server authorization even when list advertises a role; forged scope never auto-creates',async()=>{
  const h=mockChrome();await request(h,'sessions.list');h.snapshots.get('shared-A').revoked=true;
  await assert.rejects(request(h,'sessions.select',{sessionId:'shared-A'}),{code:'session_not_found'});assert.equal((await request(h,'status')).selectedSession,null);
  assert.equal(calls(h,'/v1/sessions/shared-A').length,1);assert.equal(calls(h,'/v1/sessions').filter(item=>item.options.method==='POST').length,0);
});

test('revoke after select is rechecked by GET before capture and denied tombstone cannot silently auto-create',async()=>{
  const h=mockChrome();await request(h,'sessions.select',{sessionId:'shared-A'});h.snapshots.get('shared-A').revoked=true;
  await assert.rejects(request(h,'start.mic'),{code:'session_not_found'});assert.equal(h.log.some(item=>item.createDocument),false);
  await assert.rejects(request(h,'start.mic'),{code:'session_not_found'});assert.equal(calls(h,'/v1/sessions').length,0);assert.equal(h.session.data.captionSelectedSession.permissions.capture,false);
});

test('capture scope revoke between sources stops existing local writer without shared completion',async()=>{
  const h=mockChrome();await request(h,'sessions.select',{sessionId:'shared-A'});await request(h,'start.mic');h.snapshots.get('shared-A').permissions=scopes('viewer');await h.controller.selectTab({id:7});
  await assert.rejects(request(h,'start.tab',{tabId:7}),{code:'capture_not_allowed'});assert.deepEqual(h.audio.sources,[]);assert.equal(completions(h).length,0);assert.equal(h.log.some(item=>item.streamId),false);
});

test('events authorization revoke stops collector locally but never completes shared scope',async()=>{
  const h=mockChrome();await request(h,'sessions.select',{sessionId:'shared-A'});await request(h,'start.mic');h.snapshots.get('shared-A').revoked=true;
  await assert.rejects(request(h,'events',{after:'0'}),{code:'session_not_found'});assert.deepEqual(h.audio.sources,[]);assert.equal(completions(h).length,0);assert.equal(h.session.data.captionRun,undefined);
});

test('switch workspace drains first, clears selected and LAST, reconciles server-selected identity and rotates auth generation',async()=>{
  const h=mockChrome();await request(h,'sessions.select',{sessionId:'shared-A'});await request(h,'start.mic');const old=(await request(h,'status')).authGeneration;
  h.drain=deferred();const pending=request(h,'workspaces.select',{tenantId:'team-B'});await turn();assert.equal(calls(h,'/v1/workspaces/team-B/select').length,0);
  h.drain.resolve();const state=await pending;assert.equal(state.workspace.id,'team-B');assert.notEqual(state.authGeneration,old);assert.equal(state.selectedSession,null);assert.equal(state.lastSessionId,null);assert.equal(state.run,null);assert.equal(completions(h).length,0);
  assert.ok(h.log.findIndex(item=>item.closeDocument)<h.log.findIndex(item=>item.path==='/v1/workspaces/team-B/select'));
});

test('unconfirmed workspace-switch drain persists cleanup, does not switch or falsely complete',async()=>{
  const h=mockChrome();await request(h,'sessions.select',{sessionId:'shared-A'});await request(h,'start.mic');h.audio.drainConfirmed=false;
  await assert.rejects(request(h,'workspaces.select',{tenantId:'team-B'}),{code:'session_cleanup_required'});
  assert.equal(calls(h,'/v1/workspaces/team-B/select').length,0);assert.equal(completions(h).length,0);assert.equal(h.session.data.captionRun.drainConfirmed,false);
});

test('server-selected workspace wins external drift and stops old local run without cross-scope complete',async()=>{
  const h=mockChrome({role:'owner'});await request(h,'sessions.select',{sessionId:'shared-A'});await request(h,'start.mic');h.credentials.get('token-A').tenantId='team-B';
  const old=h.session.data.captionAuth.generation,state=await request(h,'status');assert.equal(state.workspace.id,'team-B');assert.notEqual(state.authGeneration,old);assert.equal(state.selectedSession,null);assert.equal(state.run,null);assert.equal(completions(h).length,0);
});

test('old 401 after logout and account B login cannot clear new AUTH or captions scope',async()=>{
  const h=mockChrome();await request(h,'sessions.select',{sessionId:'shared-A'});const gate=deferred();
  h.intercept=async call=>call.path.endsWith('/events')?gate.promise:undefined;
  const pending=request(h,'events',{after:'0'}),rejected=assert.rejects(pending,{code:'AbortError'});await turn();
  await request(h,'logout');const current=await request(h,'login',{email:'b@example.test',password:'fixture-only'});const auth=structuredClone(h.session.data.captionAuth);
  gate.resolve(response({error:{code:'authentication_required'}},401));await rejected;
  assert.deepEqual(h.session.data.captionAuth,auth);assert.equal(current.workspace.id,'team-B');assert.equal((await request(h,'status')).authenticated,true);
});

test('late events success cannot return A data after workspace B select',async()=>{
  const h=mockChrome();await request(h,'sessions.select',{sessionId:'shared-A'});const gate=deferred();h.intercept=async call=>call.path.endsWith('/events')?gate.promise:undefined;
  const pending=request(h,'events',{after:'0'}),rejected=assert.rejects(pending,{code:'AbortError'});await turn();await request(h,'workspaces.select',{tenantId:'team-B'});
  gate.resolve(response({events:[{text:'private-A'}],cursor:'7'}));await rejected;assert.equal((await request(h,'status')).workspace.id,'team-B');
});

test('logout invalidates pending login; late success cannot restore credentials or unlock concurrent start',async()=>{
  const h=mockChrome(),gate=deferred();h.intercept=async call=>call.path==='/v1/auth/client-login'?gate.promise:undefined;
  const pending=request(h,'login',{email:'a@example.test',password:'fixture-only'}),rejected=assert.rejects(pending,{code:'AbortError'});await turn();
  await assert.rejects(request(h,'start.mic'),{code:'busy'});await assert.rejects(request(h,'configure',{base}),{code:'busy'});await request(h,'logout');
  gate.resolve(response({access_token:'late-token',expires_in:300,user:{id:'user-A'},tenant:h.workspaces[0]}));await rejected;assert.equal(h.session.data.captionAuth,undefined);
});

test('logout cancels pending start: late create response never persists RUN, attaches, or stops successor capture',async()=>{
  const h=mockChrome(),gate=deferred();h.intercept=async call=>call.path==='/v1/sessions'&&call.options.method==='POST'?gate.promise:undefined;
  const pending=request(h,'start.mic'),rejected=assert.rejects(pending,{code:'AbortError'});await turn();
  await assert.rejects(request(h,'workspaces.select',{tenantId:'team-B'}),{code:'busy'});await assert.rejects(request(h,'login',{email:'b@example.test',password:'fixture-only'}),{code:'busy'});
  await request(h,'logout');h.intercept=null;await request(h,'login',{email:'b@example.test',password:'fixture-only'});await request(h,'start.mic');const run=structuredClone(h.session.data.captionRun);
  gate.resolve(response({session:{id:'late-A'}}));await rejected;assert.deepEqual(h.session.data.captionRun,run);assert.equal(h.audio.sources.length,1);
  await request(h,'stop.all');
});

test('configure invalidates pending old success/401 and pins anonymous login to new base',async()=>{
  const h=mockChrome();await request(h,'sessions.select',{sessionId:'shared-A'});const gate=deferred();h.intercept=async call=>call.path.endsWith('/events')?gate.promise:undefined;
  const pending=request(h,'events',{after:'0'}),rejected=assert.rejects(pending,{code:'AbortError'});await turn();
  const changed=await request(h,'configure',{base:'https://new.example.test'});assert.equal(changed.base,'https://new.example.test');assert.equal(changed.authenticated,false);
  await request(h,'login',{email:'b@example.test',password:'fixture-only'});const auth=structuredClone(h.session.data.captionAuth);gate.resolve(response({error:{code:'expired'}},401));await rejected;
  assert.deepEqual(h.session.data.captionAuth,auth);assert.equal(calls(h,'/v1/auth/client-login').at(-1).url,'https://new.example.test/v1/auth/client-login');
});

test('terminal or expired selected scopes reject capture without a media preparation or new session',async()=>{
  for(const state of ['draining','failed','deleted','expired']){
    const h=mockChrome();h.snapshots.get('shared-A').state=state;await request(h,'sessions.select',{sessionId:'shared-A'});
    await assert.rejects(request(h,'start.mic'),{code:'capture_not_allowed'});assert.equal(h.log.some(item=>item.createDocument),false);assert.equal(calls(h,'/v1/sessions').length,0);
  }
  const h=mockChrome();h.snapshots.get('shared-A').expires_at=Date.now()/1000-1;const selected=await request(h,'sessions.select',{sessionId:'shared-A'});
  assert.equal(selected.selectedSession.expires_at,h.snapshots.get('shared-A').expires_at);
  await assert.rejects(request(h,'start.mic'),{code:'content_unavailable'});assert.equal(h.log.some(item=>item.createDocument),false);
});

test('missing active membership rejects workspace reconciliation without saving fabricated auth scope',async()=>{
  const h=mockChrome(),old=structuredClone(h.session.data.captionAuth);h.workspaces.splice(0,1);
  await assert.rejects(request(h,'workspaces.list'),{code:'workspace_unavailable'});assert.deepEqual(h.session.data.captionAuth,old);assert.equal(h.session.data.captionSelectedSession,undefined);
});

test('current 401 releases local collector and removes only the presenting credential',async()=>{
  const h=mockChrome();await request(h,'sessions.select',{sessionId:'shared-A'});await request(h,'start.mic');h.intercept=async call=>call.path.endsWith('/events')?response({error:{code:'authentication_required'}},401):undefined;
  await assert.rejects(request(h,'events',{after:'0'}),{code:'authentication_required'});await turn();assert.equal(h.session.data.captionAuth,undefined);assert.deepEqual(h.audio.sources,[]);assert.equal(completions(h).length,0);
});

test('logout during createDocument waits and closes the late document before returning',async()=>{
  const h=mockChrome();h.documentGate=deferred();const pending=request(h,'start.mic'),rejected=assert.rejects(pending,{code:'AbortError'});await turn();
  const loggedOut=request(h,'logout');await turn();assert.equal(h.log.some(item=>item.closeDocument),false);h.documentGate.resolve();await Promise.all([rejected,loggedOut]);assert.equal(h.log.filter(item=>item.closeDocument).length,1);assert.equal(h.session.data.captionAuth,undefined);
});

test('legacy login lacking user/tenant stays identity-less and automatic new session remains compatible',async()=>{
  const h=mockChrome({legacy:true}),state=await request(h,'login',{email:'a@example.test',password:'fixture-only'});assert.equal(state.workspace,null);assert.equal(h.session.data.captionAuth.userId,undefined);assert.equal(h.session.data.captionAuth.legacy,true);
  await request(h,'start.mic');assert.equal(h.session.data.captionRun.createdByExtension,true);assert.equal(calls(h,'/v1/workspaces').length,0);await request(h,'stop.all');assert.equal(completions(h).length,1);
});

// Creation retry tests inject the same packaged implementation used by production.
const {CreationOperation}=await import('../../packages/protocol/src/creation-key.mjs');
const creationPosts=h=>h.log.filter(item=>item.path==='/v1/sessions'&&item.options.method==='POST');
const keyOf=call=>call.options.headers['Idempotency-Key'];
function creationHarness(Operation=CreationOperation){const h=mockChrome();h.controller=createWorkerController(h.chrome,h.fetcher,{CreationOperation:Operation});return h;}
function loseSessionResponse(h,{malformed=false}={}){
  const remembered=new Map();h.intercept=call=>{
    if(call.path!=='/v1/sessions'||call.options.method!=='POST')return;
    const key=keyOf(call);assert.match(key,/^[A-Za-z0-9_-]{16,128}$/);
    if(remembered.has(key))return response({session:remembered.get(key)});
    const snapshot={id:'replay-'+(remembered.size+1),title:call.body.title,state:'created',completed:false,permissions:scopes('owner'),version:1,tenant:h.session.data.captionAuth.tenantId};
    remembered.set(key,snapshot);h.snapshots.set(snapshot.id,snapshot);
    if(malformed)return response({session:{id:'invalid/id'}});
    throw new Error('fixture response lost');
  };return remembered;
}

test('explicit session response loss retries the same key/body only on another gesture and clears after recognized success',async()=>{
  const h=creationHarness(),remembered=loseSessionResponse(h),draft={title:'Retry meeting',scenario:'meeting'};
  await assert.rejects(request(h,'sessions.create',draft),/fixture response lost/);await turn();assert.equal(creationPosts(h).length,1);
  const state=await request(h,'sessions.create',draft);assert.equal(state.selectedSession.id,'replay-1');assert.equal(remembered.size,1);
  assert.equal(keyOf(creationPosts(h)[0]),keyOf(creationPosts(h)[1]));assert.deepEqual(creationPosts(h)[0].body,creationPosts(h)[1].body);
  assert.equal(JSON.stringify(h.local.data).includes('Retry meeting'),false);assert.equal(JSON.stringify(h.session.data).includes(keyOf(creationPosts(h)[0])),false);
  await assert.rejects(request(h,'sessions.create',draft),/fixture response lost/);assert.notEqual(keyOf(creationPosts(h)[2]),keyOf(creationPosts(h)[1]));
});

test('different title/scenario rotates pending session key but malformed successful response does not',async()=>{
  const h=creationHarness();loseSessionResponse(h,{malformed:true});const a={title:'A',scenario:'meeting'},b={title:'A',scenario:'conversation'};
  await assert.rejects(request(h,'sessions.create',a),{code:'invalid_response'});
  await request(h,'sessions.create',a);assert.equal(keyOf(creationPosts(h)[0]),keyOf(creationPosts(h)[1]));
  await assert.rejects(request(h,'sessions.create',b),{code:'invalid_response'});assert.notEqual(keyOf(creationPosts(h)[1]),keyOf(creationPosts(h)[2]));
});

test('login logout configure workspace and explicit session selection reset pending creation identity',async()=>{
  for(const boundary of ['login','logout','configure','workspace','selection','external']){
    const h=creationHarness();loseSessionResponse(h);const draft={title:'Scope retry',scenario:'meeting'};
    await assert.rejects(request(h,'sessions.create',draft));const old=keyOf(creationPosts(h)[0]);
    if(boundary==='login')await request(h,'login',{email:'a@example.test',password:'fixture-only'});
    if(boundary==='logout'){await request(h,'logout');await request(h,'login',{email:'a@example.test',password:'fixture-only'});}
    if(boundary==='configure'){await request(h,'configure',{base});await request(h,'login',{email:'a@example.test',password:'fixture-only'});}
    if(boundary==='workspace')await request(h,'workspaces.select',{tenantId:'team-A'});
    if(boundary==='selection')await request(h,'sessions.select',{sessionId:'shared-A'});
    if(boundary==='external'){h.credentials.get('token-A').tenantId='team-B';await request(h,'workspaces.list');}
    await assert.rejects(request(h,'sessions.create',draft));assert.notEqual(keyOf(creationPosts(h).at(-1)),old,boundary);
  }
});

test('automatic session response loss retains its pending identity without persisting body or automatic retry',async()=>{
  const h=creationHarness();loseSessionResponse(h);
  await assert.rejects(request(h,'start.mic'),/fixture response lost/);assert.equal(h.session.data.captionRun,undefined);assert.deepEqual(h.audio.sources,[]);assert.equal(creationPosts(h).length,1);
  await request(h,'start.mic');assert.equal(h.session.data.captionRun.id,'replay-1');assert.equal(keyOf(creationPosts(h)[0]),keyOf(creationPosts(h)[1]));
  await request(h,'stop.all');assert.equal(completions(h).length,1);
});

test('lost track grant retains RUN and client instance; Stop never completes and only same source manually replays',async()=>{
  const h=creationHarness();let first;h.intercept=call=>{
    if(!call.path.endsWith('/tracks'))return;
    if(!first){first=call;throw new Error('fixture track result lost');}
    assert.equal(keyOf(call),keyOf(first));assert.deepEqual(call.body,first.body);
    return response({track:{id:'replayed-track',epoch:9},stream_token:'fixture-grant',ws_url:'/v1/streams',expires_in:300});
  };
  await assert.rejects(request(h,'start.mic'),{code:'session_cleanup_required'});const run=structuredClone(h.session.data.captionRun);
  assert.equal(run.creationUncertain,'mic');assert.equal(run.drainConfirmed,true);assert.equal(completions(h).length,0);assert.deepEqual(h.audio.sources,[]);
  const state=await request(h,'status');assert.equal(state.run.creationUncertain,true);assert.equal(state.run.cleanupRequired,true);
  await assert.rejects(request(h,'stop.all'),{code:'session_cleanup_required'});assert.equal(completions(h).length,0);
  await h.controller.selectTab({id:7});await assert.rejects(request(h,'start.tab',{tabId:7}),{code:'creation_recovery_required'});assert.equal(h.log.filter(item=>item.path?.endsWith('/tracks')).length,1);
  await request(h,'start.mic');assert.equal(h.session.data.captionRun.id,run.id);assert.equal(h.session.data.captionRun.clientInstance,run.clientInstance);assert.equal(h.session.data.captionRun.creationUncertain,false);assert.equal(creationPosts(h).length,1);
  assert.equal(h.audio.sources[0].trackId,'replayed-track');assert.equal(JSON.stringify(h.session.data).includes(keyOf(first)),false);
  await request(h,'stop.all');assert.equal(completions(h).length,1);
});

test('active or ended track replay 409 stays fail-closed with same key and never rolls a new resource',async()=>{
  const h=creationHarness();let attempt=0;h.intercept=call=>{if(!call.path.endsWith('/tracks'))return;if(!attempt++)throw new Error('lost');return response({error:{code:'idempotency_result_unavailable'}},409);};
  await assert.rejects(request(h,'start.mic'),{code:'session_cleanup_required'});
  for(let i=0;i<2;i++)await assert.rejects(request(h,'start.mic'),{code:'idempotency_result_unavailable'});
  const tracks=h.log.filter(item=>item.path?.endsWith('/tracks'));assert.equal(new Set(tracks.map(keyOf)).size,1);assert.equal(creationPosts(h).length,1);assert.equal(completions(h).length,0);assert.equal(h.session.data.captionRun.creationUncertain,'mic');
});

test('malformed stream grants never clear pending operation and worker restart cannot reconstruct a replay key',async()=>{
  const h=creationHarness();h.intercept=call=>call.path.endsWith('/tracks')?response({track:{id:'track-safe',epoch:7},stream_token:'fixture-grant',ws_url:'wss://foreign.example.test/streams',expires_in:300}):undefined;
  await assert.rejects(request(h,'start.mic'),{code:'session_cleanup_required'});await assert.rejects(request(h,'start.mic'),{code:'session_cleanup_required'});
  const posts=h.log.filter(item=>item.path?.endsWith('/tracks'));assert.equal(keyOf(posts[0]),keyOf(posts[1]));assert.equal(completions(h).length,0);assert.equal(h.log.some(item=>item.offscreen==='offscreen.attach'),false);
  h.controller=createWorkerController(h.chrome,h.fetcher,{CreationOperation});await assert.rejects(request(h,'start.mic'),{code:'creation_recovery_required'});assert.equal(h.log.filter(item=>item.path?.endsWith('/tracks')).length,2);assert.equal(completions(h).length,0);
});

test('shared TTL expires fail-closed without sending another request and key scopes never contain bearer',async()=>{
  let clock=0;const observed=[];class ShortOperation extends CreationOperation{constructor(){super({now:()=>clock,ttlMilliseconds:10});}begin(scope,body){observed.push(scope);return super.begin(scope,body);}}
  const h=creationHarness(ShortOperation);loseSessionResponse(h);const draft={title:'TTL retry',scenario:'meeting'};await assert.rejects(request(h,'sessions.create',draft));clock=10;
  await assert.rejects(request(h,'sessions.create',draft),{code:'idempotency_window_expired'});assert.equal(creationPosts(h).length,1);assert.equal(observed.some(scope=>scope.includes('token-A')),false);
});


test('a current 401 resets session creation key before reauthentication and never sends a bearer in key scope',async()=>{
  const scopesSeen=[];class Observed extends CreationOperation{begin(scope,body){scopesSeen.push(scope);return super.begin(scope,body);}}
  const h=creationHarness(Observed),draft={title:'401 retry',scenario:'meeting'};loseSessionResponse(h);await assert.rejects(request(h,'sessions.create',draft));const old=keyOf(creationPosts(h)[0]);
  h.intercept=call=>call.path==='/v1/sessions'&&call.options.method==='POST'?response({error:{code:'authentication_required'}},401):undefined;
  await assert.rejects(request(h,'sessions.create',draft),{httpStatus:401});await turn();assert.equal(h.session.data.captionAuth,undefined);
  await request(h,'login',{email:'a@example.test',password:'fixture-only'});h.intercept=null;await request(h,'sessions.create',draft);assert.notEqual(keyOf(creationPosts(h).at(-1)),old);
  assert.equal(scopesSeen.some(scope=>scope.includes('token-A')||scope.includes('login-A')),false);
});

test('late session creation success cannot clear the successor pending operation after account change',async()=>{
  const h=creationHarness(),gate=deferred(),draft={title:'Late retry',scenario:'meeting'};let first=true;
  h.intercept=call=>{if(first&&call.path==='/v1/sessions'&&call.options.method==='POST'){first=false;return gate.promise;}};
  const pending=request(h,'sessions.create',draft),rejected=assert.rejects(pending,{code:'AbortError'});await turn();await request(h,'logout');await request(h,'login',{email:'b@example.test',password:'fixture-only'});
  loseSessionResponse(h);await assert.rejects(request(h,'sessions.create',draft));const successor=keyOf(creationPosts(h).at(-1));
  gate.resolve(response({session:{id:'late-A'}}));await rejected;const result=await request(h,'sessions.create',draft);assert.equal(keyOf(creationPosts(h).at(-1)),successor);assert.equal(result.selectedSession.id,'replay-1');
});

test('production worker statically imports packaged creation key and two-argument fixtures keep manual replay',async()=>{
  const {readFile}=await import('node:fs/promises');const worker=await readFile(new URL('../../apps/chrome-extension/src/service-worker.mjs',import.meta.url),'utf8');
  assert.match(worker,/import \{CreationOperation\} from '\.\/shared\/creation-key\.mjs'/);assert.match(worker,/createWorkerController\(chrome,fetch,\{CreationOperation\}\)/);
  const h=mockChrome();loseSessionResponse(h);const draft={title:'Fallback retry',scenario:'meeting'};await assert.rejects(request(h,'sessions.create',draft));await request(h,'sessions.create',draft);assert.equal(keyOf(creationPosts(h)[0]),keyOf(creationPosts(h)[1]));
});
