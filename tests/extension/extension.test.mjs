import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile,mkdtemp,rm} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import {join} from 'node:path';
import {normalizeBase,originPattern,streamEndpoint} from '../../apps/chrome-extension/src/config.mjs';
import {isOwnSender,validMessage,message,installMessageHandler} from '../../apps/chrome-extension/src/messages.mjs';
import {createCaptureEngine} from '../../apps/chrome-extension/src/offscreen-core.mjs';
import {createWorkerController} from '../../apps/chrome-extension/src/worker-core.mjs';
import {build} from '../../apps/chrome-extension/build.mjs';
import {createCaptionState} from '../../apps/chrome-extension/src/caption-state.mjs';
const runtime={id:'ours',getURL:path=>'chrome-extension://ours/'+path};
test('minimal MV3 manifest has optional, not installed, HTTP hosts',async()=>{const manifest=JSON.parse(await readFile(new URL('../../apps/chrome-extension/src/manifest.json',import.meta.url)));assert.equal(manifest.minimum_chrome_version,'116');assert.deepEqual(manifest.permissions,['tabCapture','offscreen','storage','sidePanel']);assert.equal(manifest.host_permissions,undefined);assert.equal(manifest.externally_connectable,undefined);assert.equal(manifest.content_scripts,undefined);assert.ok(!manifest.permissions.includes('debugger'));assert.equal(manifest.background.type,'module');});
test('backend and WSS origin reject credentials, plaintext production, token URL and host escape',()=>{assert.equal(normalizeBase('http://localhost:18930/'),'http://localhost:18930');assert.equal(originPattern('https://api.example.test'),'https://api.example.test/*');for(const value of ['http://api.example.test','https://x@api.example.test','https://api.example.test/v1','https://api.example.test/?token=secret','file:///tmp'])assert.throws(()=>normalizeBase(value));assert.equal(streamEndpoint('http://127.0.0.1:18930','/v1/streams'),'ws://127.0.0.1:18930/v1/streams');for(const value of ['wss://evil.test/v1/streams','wss://127.0.0.1:18930/v1/streams?token=x'])assert.throws(()=>streamEndpoint('http://127.0.0.1:18930',value));});
test('runtime proves own extension exact page and denies tab/content/external senders',()=>{assert.ok(isOwnSender({id:'ours',url:runtime.getURL('sidepanel.html')},runtime,'sidepanel.html'));for(const sender of [{id:'evil',url:runtime.getURL('sidepanel.html')},{id:'ours',url:'https://evil.test'},{id:'ours',url:runtime.getURL('sidepanel.html'),tab:{id:1}},{id:'ours',url:runtime.getURL('sidepanel.html?fake=1')}])assert.equal(isOwnSender(sender,runtime,'sidepanel.html'),false);assert.ok(validMessage(message('worker','start.tab',{tabId:1}),'worker'));assert.equal(validMessage(message('worker','start.tab',{tabId:-1}),'worker'),false);assert.equal(validMessage(message('worker','start.mic',{url:'https://evil.test'}),'worker'),false);});
test('invalid runtime message cannot dispatch capture handler',()=>{let listener,calls=0,response;installMessageHandler({...runtime,onMessage:{addListener:fn=>listener=fn}},'worker','sidepanel.html',()=>calls++);assert.equal(listener(message('worker','start.mic'),{id:'other',url:runtime.getURL('sidepanel.html')},value=>response=value),false);assert.equal(calls,0);assert.equal(response.ok,false);});
function mediaHarness({deny=false}={}){const log=[],callbacks={},tracks=[];const stream=()=>{const track={readyState:'live',stop:()=>{track.readyState='ended';log.push('track.stop');},addEventListener:(name,fn)=>track[name]=fn};tracks.push(track);return{getTracks:()=>[track],getAudioTracks:()=>[track]};};class Context{constructor(){this.state='running';this.destination={};log.push('monitor.context');}createMediaStreamSource(){return{connect:()=>log.push('monitor.connect'),disconnect:()=>log.push('monitor.disconnect')}}async resume(){}async close(){log.push('monitor.close')}}class Client{constructor(options){this.options=options;log.push('socket.create')}async connect(){log.push('socket.connect')}sendSamples(samples){assert.ok(samples instanceof Int16Array);log.push('samples')}async end(){log.push('socket.end')}close(){log.push('socket.close')}}const capture=async(s,options)=>{assert.equal(options.monitor,false);callbacks[tracks.length]=options;return{stream:s,stop:async()=>{log.push('capture.stop');s.getTracks().forEach(t=>t.stop());options.onSamples(new Int16Array([0]));}};};const engine=createCaptureEngine({captureStream:capture,captureMicrophone:async options=>{if(deny)throw Object.assign(new Error('denied'),{name:'NotAllowedError'});return capture(stream(),options)},mediaDevices:{getUserMedia:async options=>{if(options.audio.mandatory)assert.equal(options.audio.mandatory.chromeMediaSource,'tab');else assert.equal(options.audio.echoCancellation,true);assert.equal(options.video,false);if(deny)throw Object.assign(new Error('denied'),{name:'NotAllowedError'});return stream();}},AudioContext:Context,AudioStreamClient:Client});return{engine,log,callbacks,tracks};}
test('offscreen tab restores playback, separate mic never monitors; stops flush/end/close',async()=>{const{engine,log,callbacks}=mediaHarness();await engine.prepare('tab','real-chrome-id');await engine.attach({source:'tab',url:'ws://127.0.0.1:18930/v1/streams',token:'stream-only',epoch:1});await engine.prepare('mic');await engine.attach({source:'mic',url:'ws://127.0.0.1:18930/v1/streams',token:'second',epoch:2});assert.equal(engine.snapshot().sources.length,2);assert.equal(log.filter(x=>x==='monitor.context').length,1);callbacks[1].onSamples(new Int16Array([1,2]));await assert.rejects(engine.prepare('mic'),{code:'source_already_active'});await engine.stopAll();assert.equal(engine.snapshot().sources.length,0);assert.equal(log.filter(x=>x==='socket.close').length,2);assert.ok(log.indexOf('capture.stop')<log.indexOf('socket.end'));assert.ok(log.indexOf('samples')<log.indexOf('socket.end'));assert.ok(log.indexOf('socket.end')<log.indexOf('socket.close'));});
test('permission rejection never invents stream, socket or capturing state',async()=>{const{engine,log}=mediaHarness({deny:true});await assert.rejects(engine.prepare('tab','denied'),{name:'NotAllowedError'});await assert.rejects(engine.prepare('mic'),{name:'NotAllowedError'});assert.deepEqual(engine.snapshot().sources,[]);assert.deepEqual(log,[]);});
const area=initial=>{const data={...initial};return{data,get:async key=>({[key]:data[key]}),set:async values=>Object.assign(data,values),remove:async key=>{delete data[key];}}};
function workerHarness({permission=true,preparedError=false}={}){const log=[],session=area({captionAuth:{base:'http://127.0.0.1:18930',token:'secret-session-token',expiresAt:Date.now()+600000}}),local=area({}),audio={sources:[],events:[],drainConfirmed:true};let exists=false;const chrome={storage:{session,local},permissions:{contains:async request=>{assert.deepEqual(request,{origins:['http://127.0.0.1/*']});return permission}},runtime:{...runtime,getContexts:async()=>exists?[{}]:[],sendMessage:async value=>{log.push(value.type);if(value.type==='offscreen.prepare'){if(preparedError)return{ok:false,error:'NotAllowedError'};audio.sources.push({source:value.source,state:'prepared'});}if(value.type==='offscreen.attach')Object.assign(audio.sources.find(x=>x.source===value.source),{state:'capturing',sessionId:value.sessionId,trackId:value.trackId});if(value.type==='offscreen.stopAll')audio.sources=[];return{ok:true,data:structuredClone(audio)}}},offscreen:{createDocument:async options=>{assert.deepEqual(options.reasons,['USER_MEDIA']);exists=true;log.push('createDocument')},closeDocument:async()=>{exists=false;log.push('closeDocument')}},tabs:{query:async()=>[{id:7}]},tabCapture:{getMediaStreamId:async options=>{assert.deepEqual(options,{targetTabId:7});log.push('streamId');return'chrome-id'}}};const fetcher=async(url,options)=>{const path=new URL(url).pathname;log.push({path,options});let data;if(path==='/v1/auth/client-login')data={access_token:'fresh-token',expires_in:300};else if(path==='/v1/capabilities')data={ready:true,provider_ready:true};else if(path==='/v1/sessions')data={session:{id:'session-1'}};else if(path.endsWith('/tracks'))data={track:{id:'track-1',epoch:42},stream_token:'track-token',ws_url:'/v1/streams'};else if(path.endsWith('/renew'))data={stream_token:'renewed-token',expires_in:300,track_id:'track-1'};else if(path.endsWith('/complete'))data={state:'completed'};else data={id:'session-1',version:4};return{ok:true,json:async()=>data};};return{chrome,fetcher,log,session,local,audio,controller:createWorkerController(chrome,fetcher)};}
test('no host grant means no capture, API or phantom source',async()=>{const{controller,log}=workerHarness({permission:false});await controller.selectTab({id:7});await assert.rejects(controller.handle({type:'start.tab',tabId:7}),{code:'permission_required'});assert.deepEqual(log,[]);});
test('current tab must have explicit toolbar invocation',async()=>{const{controller,log}=workerHarness();await assert.rejects(controller.handle({type:'start.tab',tabId:7}),{code:'invoke_current_tab'});assert.deepEqual(log,[]);});
test('worker source_type tab/mic API, bearer session storage, restart adoption and stop cleanup',async()=>{const h=workerHarness();await h.controller.selectTab({id:7});await h.controller.handle({type:'start.tab',tabId:7});await h.controller.handle({type:'start.mic'});assert.equal(h.audio.sources.length,2);const tracks=h.log.filter(x=>x.path?.endsWith('/tracks'));assert.deepEqual(tracks.map(x=>JSON.parse(x.options.body).source_type),['tab','mic']);assert.ok(h.log.find(x=>x.path==='/v1/sessions').options.headers.Authorization.startsWith('Bearer '));assert.ok(!JSON.stringify(h.local.data).includes('secret-session-token'));const restarted=createWorkerController(h.chrome,h.fetcher);const state=await restarted.reconcile();assert.equal(state.sources.length,2);assert.equal(h.log.filter(x=>x==='createDocument').length,1);await restarted.stopAll();assert.equal(h.audio.sources.length,0);assert.equal(h.session.data.captionRun,undefined);assert.ok(h.log.includes('closeDocument'));});
test('denied offscreen media creates no server track and closes document',async()=>{const h=workerHarness({preparedError:true});await h.controller.selectTab({id:7});await assert.rejects(h.controller.handle({type:'start.tab',tabId:7}),{code:'NotAllowedError'});assert.equal(h.log.filter(x=>x.path?.endsWith('/tracks')).length,0);assert.ok(h.log.includes('closeDocument'));});
test('client-login keeps token only session, password never persisted',async()=>{const h=workerHarness();await h.controller.handle({type:'login',email:'user@example.test',password:'not-a-real-password'});assert.equal(h.session.data.captionAuth.token,'fresh-token');assert.ok(!JSON.stringify(h.session.data).includes('not-a-real-password'));assert.ok(!JSON.stringify(h.local.data).includes('fresh-token'));});
test('expired login can reauthenticate after local resources are stopped',async()=>{const h=workerHarness();h.session.data.captionRun={id:'old-run'};h.session.data.captionAuth.expiresAt=0;await h.controller.handle({type:'login',email:'user@example.test',password:'new-pass'});assert.equal(h.session.data.captionAuth.token,'fresh-token');assert.equal(h.session.data.captionRun,undefined);});
test('orphan offscreen releases on worker restart, never recaptures',async()=>{const h=workerHarness();await h.chrome.offscreen.createDocument({reasons:['USER_MEDIA']});h.audio.sources.push({source:'tab',state:'prepared'});await h.controller.reconcile();assert.equal(h.audio.sources.length,0);assert.ok(h.log.includes('offscreen.stopAll'));assert.ok(h.log.includes('closeDocument'));assert.ok(!h.log.includes('streamId'));});
test('microphone interruption stops its socket and physical tracks',async()=>{const h=mediaHarness();await h.engine.prepare('mic');await h.engine.attach({source:'mic',url:'ws://127.0.0.1:18930/v1/streams',token:'track-token',epoch:1});h.callbacks[1].onState({state:'interrupted'});await new Promise(resolve=>setImmediate(resolve));assert.equal(h.engine.snapshot().sources.length,0);assert.ok(h.log.includes('track.stop'));assert.ok(h.log.includes('socket.close'));});
test('independent build copies local source, no cross-app/shared import',async()=>{const directory=await mkdtemp(fileURLToPath(new URL('./.build-test-',import.meta.url)));try{const result=await build({outDir:directory});assert.ok((await readFile(join(directory,'offscreen.mjs'),'utf8')).includes("'./shared/audio.mjs'"));assert.ok((await readFile(join(directory,'service-worker.mjs'),'utf8')).includes('createWorkerController'));assert.deepEqual(result.sharedRequired,['shared/audio.mjs','shared/audio-core.mjs','shared/input-diagnostics.mjs','shared/audio-profile.mjs','shared/capture-processor.mjs','shared/protocol.mjs','shared/stream-client.mjs','shared/event-feed.mjs','shared/session-state.mjs','shared/creation-key.mjs']);assert.equal(new Set(result.sharedRequired).size,result.sharedRequired.length);}finally{await rm(directory,{recursive:true,force:true});}});

const deferred=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});return{promise,resolve,reject};};
const turn=()=>new Promise(resolve=>setImmediate(resolve));
function lifecycleHarness({permission,connect,processor,drain,resume,renewToken,stopError=false}={}){
  const log=[],clients=[],handles=[],callbacks=[];
  const track={readyState:'live',stop(){assert.equal(this.readyState,'live');this.readyState='ended';log.push('track.stop');},addEventListener(name,handler){this[name]=handler;}};
  const stream={getTracks:()=>[track],getAudioTracks:()=>[track]};
  class Context{
    constructor(){this.state='running';this.destination={};log.push('monitor.create');}
    createMediaStreamSource(){return{connect:()=>log.push('monitor.connect'),disconnect:()=>log.push('monitor.disconnect')};}
    async resume(){if(resume)await resume.promise;}
    async close(){log.push('monitor.close');}
  }
  class Client{
    constructor(options){this.options=options;clients.push(this);log.push('client.create');}
    async connect(){log.push('client.connect');if(connect)await connect.promise;log.push('client.ready');}
    sendSamples(){log.push('samples');}
    async end(){log.push('client.end');if(drain)await drain.promise;log.push('client.ended');}
    close(){log.push('client.close');}
  }
  const engine=createCaptureEngine({AudioStreamClient:Client,AudioContext:Context,renewToken,
    mediaDevices:{getUserMedia:async()=>permission?await permission.promise:stream},
    captureStream:async(s,options)=>{
      assert.equal(s,stream);callbacks.push(options);log.push('capture.start');
      if(processor)await processor.promise;
      const handle={stop:async()=>{log.push('capture.stop');if(track.readyState!=='ended')track.stop();options.onSamples(new Int16Array([1]));if(stopError)throw new Error('flush failed');}};
      handles.push(handle);return handle;
    }});
  const attach=()=>engine.attach({source:'tab',url:'ws://127.0.0.1/v1/streams',token:'not-secret-fixture',epoch:1,sessionId:'session-1',trackId:'track-1',expiresIn:300});
  return{engine,log,track,stream,clients,handles,callbacks,attach};
}
test('prepare restores tab monitor without starting PCM; attach waits stream.ready',async()=>{
  const connected=deferred(),h=lifecycleHarness({connect:connected});
  await h.engine.prepare('tab','grant');assert.equal(h.engine.snapshot().sources[0].state,'prepared');
  assert.ok(h.log.includes('monitor.connect'));assert.ok(!h.log.includes('capture.start'));
  const attached=h.attach();await turn();assert.ok(!h.log.includes('capture.start'));
  connected.resolve();await attached;assert.ok(h.log.indexOf('client.ready')<h.log.indexOf('capture.start'));
  await h.engine.stopAll();
});
test('slow MT drain beyond 2500ms keeps end pending, closes only after confirmation, stop is single-flight',async t=>{
  t.mock.timers.enable({apis:['setTimeout']});const drain=deferred(),h=lifecycleHarness({drain});
  await h.engine.prepare('tab','grant');await h.attach();
  const first=h.engine.stopAll(),second=h.engine.stopAll();assert.equal(first,second);
  assert.equal(h.track.readyState,'ended');await turn();
  let complete=false;void first.then(()=>{complete=true;});
  t.mock.timers.tick(5000);await turn();assert.equal(complete,false);assert.ok(!h.log.includes('client.close'));
  assert.equal(h.engine.snapshot().sources[0].state,'draining');
  drain.resolve();await first;assert.equal(h.log.filter(x=>x==='client.end').length,1);
  assert.equal(h.log.filter(x=>x==='capture.stop').length,1);assert.equal(h.log.filter(x=>x==='track.stop').length,1);
  assert.equal(h.log.filter(x=>x==='client.close').length,1);assert.ok(h.log.indexOf('samples')<h.log.indexOf('client.end'));
});
test('late tab and microphone permission grants after stop are disposed once without processor/socket',async()=>{
  for(const source of ['tab','mic']){
    const permission=deferred(),h=lifecycleHarness({permission});
    const prepared=h.engine.prepare(source,'grant');const failed=assert.rejects(prepared,{code:'AbortError'});
    await Promise.all([h.engine.stopAll(),h.engine.stopAll()]);permission.resolve(h.stream);await failed;
    assert.deepEqual(h.engine.snapshot().sources,[]);assert.equal(h.log.filter(x=>x==='track.stop').length,1);
    assert.ok(!h.log.includes('capture.start'));assert.ok(!h.log.includes('client.create'));
  }
});
test('stop during monitor resume cannot start late capture and closes monitor exactly once',async()=>{
  const resume=deferred(),h=lifecycleHarness({resume});const prepared=h.engine.prepare('tab','grant');const failed=assert.rejects(prepared,{code:'AbortError'});
  await turn();await h.engine.stopAll();resume.resolve();await failed;
  assert.equal(h.log.filter(x=>x==='monitor.close').length,1);assert.ok(!h.log.includes('capture.start'));
});
test('late processor handle is flushed/stopped before end and can never return to capturing',async()=>{
  const processor=deferred(),h=lifecycleHarness({processor});await h.engine.prepare('tab','grant');
  const attached=h.attach(),failed=assert.rejects(attached,{code:'AbortError'});await turn();
  const stopped=h.engine.stopAll();assert.equal(h.track.readyState,'ended');assert.ok(!h.log.includes('client.end'));
  processor.resolve();await Promise.all([failed,stopped]);
  assert.equal(h.log.filter(x=>x==='capture.stop').length,1);assert.ok(h.log.indexOf('capture.stop')<h.log.indexOf('client.end'));
  assert.deepEqual(h.engine.snapshot().sources,[]);
});
test('failed bounded end and failed source flush close resources but never confirm drain',async()=>{
  const drain=deferred(),h=lifecycleHarness({drain});await h.engine.prepare('tab','grant');await h.attach();
  const stopped=assert.rejects(h.engine.stopAll(),{code:'drain_unconfirmed'});await turn();drain.reject(new Error('bounded shared drain timeout'));await stopped;
  assert.equal(h.engine.snapshot().drainConfirmed,false);assert.ok(h.log.includes('client.close'));
  await assert.rejects(h.engine.stopAll(),{code:'drain_unconfirmed'});
  const broken=lifecycleHarness({stopError:true});await broken.engine.prepare('tab','grant');await broken.attach();
  await assert.rejects(broken.engine.stopAll(),{code:'drain_unconfirmed'});assert.equal(broken.track.readyState,'ended');assert.ok(broken.log.includes('client.close'));
});
test('auth expiry stops a source without an active SW or open panel',async t=>{
  t.mock.timers.enable({apis:['setTimeout']});const h=lifecycleHarness();
  await h.engine.prepare('tab','grant',{authExpiresAt:Date.now()+1000});await h.attach();
  t.mock.timers.tick(1001);await turn();assert.equal(h.track.readyState,'ended');assert.deepEqual(h.engine.snapshot().sources,[]);
});
test('offscreen renewal forwards exact root shared return schema, not session bearer',async()=>{
  let request;const h=lifecycleHarness({renewToken:async fields=>{request=fields;return{stream_token:'fresh-stream',expires_in:300,track_id:'track-1'};}});
  await h.engine.prepare('tab','grant');await h.attach();const options=h.clients[0].options;
  assert.equal(options.expiresIn,300);assert.deepEqual(await options.renewToken(),{stream_token:'fresh-stream',expires_in:300,track_id:'track-1'});
  assert.deepEqual(request,{source:'tab',sessionId:'session-1',trackId:'track-1'});assert.equal(options.url.includes('token'),false);await h.engine.stopAll();
});
test('renew message cannot be invoked from UI, content script or another extension',async()=>{
  let listener,calls=0;const replies=[];
  installMessageHandler({...runtime,onMessage:{addListener:fn=>listener=fn}},'worker',value=>value.type==='track.renew'?'offscreen.html':'sidepanel.html',async()=>{calls++;return{};});
  const request=message('worker','track.renew',{source:'mic',sessionId:'session-1',trackId:'track-1'});
  for(const sender of [{id:'ours',url:runtime.getURL('sidepanel.html')},{id:'ours',url:runtime.getURL('offscreen.html'),tab:{id:1}},{id:'other',url:runtime.getURL('offscreen.html')}])assert.equal(listener(request,sender,response=>replies.push(response)),false);
  assert.equal(calls,0);assert.ok(replies.every(reply=>reply.ok===false));
  assert.equal(listener(request,{id:'ours',url:runtime.getURL('offscreen.html')},()=>{}),true);await turn();assert.equal(calls,1);
});
test('worker renewal pins run/track, posts empty JSON with bearer, restart retains adapter',async()=>{
  const h=workerHarness();await h.controller.handle({type:'start.mic'});
  const attach=h.log.find(x=>x==='offscreen.attach');assert.ok(attach);
  const restarted=createWorkerController(h.chrome,h.fetcher);
  const renewed=await restarted.handle({type:'track.renew',source:'mic',sessionId:'session-1',trackId:'track-1'});
  assert.deepEqual(renewed,{stream_token:'renewed-token',expires_in:300,track_id:'track-1'});
  const call=h.log.find(x=>x.path?.endsWith('/renew'));assert.equal(call.path,'/v1/sessions/session-1/tracks/track-1/renew');assert.equal(call.options.body,'{}');assert.equal(call.options.headers.Authorization,'Bearer secret-session-token');
  const count=h.log.filter(x=>x.path?.endsWith('/renew')).length;
  await assert.rejects(restarted.handle({type:'track.renew',source:'tab',sessionId:'session-1',trackId:'track-1'}),{code:'token_renewal_failed'});
  assert.equal(h.log.filter(x=>x.path?.endsWith('/renew')).length,count);await restarted.stopAll();
});
test('worker waits offscreen drain before closing document/completing, concurrent stops complete once',async()=>{
  const h=workerHarness();await h.controller.handle({type:'start.mic'});
  const drain=deferred(),send=h.chrome.runtime.sendMessage;
  h.chrome.runtime.sendMessage=async value=>value.type==='offscreen.stopAll'?(await drain.promise,send(value)):send(value);
  const stopped=h.controller.stopAll(),again=h.controller.stopAll();assert.equal(stopped,again);await turn();
  assert.ok(!h.log.includes('closeDocument'));assert.ok(!h.log.some(x=>x.path?.endsWith('/complete')));
  drain.resolve();await stopped;assert.equal(h.log.filter(x=>x.path?.endsWith('/complete')).length,1);
});
test('unconfirmed drain persists through worker restart and never mis-completes',async()=>{
  const h=workerHarness();await h.controller.handle({type:'start.mic'});const send=h.chrome.runtime.sendMessage;
  h.chrome.runtime.sendMessage=async value=>value.type==='offscreen.stopAll'?{ok:false,error:'drain_unconfirmed'}:send(value);
  await assert.rejects(h.controller.stopAll(),{code:'session_cleanup_required'});assert.equal(h.session.data.captionRun.drainConfirmed,false);
  assert.ok(h.log.includes('closeDocument'));assert.ok(!h.log.some(x=>x.path?.endsWith('/complete')));
  await assert.rejects(createWorkerController(h.chrome,h.fetcher).reconcile(),{code:'session_cleanup_required'});
  assert.ok(!h.log.some(x=>x.path?.endsWith('/complete')));
});
test('worker restart does not adopt capturing sources after auth expires; logout also releases sources',async()=>{
  const h=workerHarness();await h.controller.handle({type:'start.mic'});h.session.data.captionAuth.expiresAt=0;
  await assert.rejects(createWorkerController(h.chrome,h.fetcher).reconcile(),{code:'session_cleanup_required'});
  assert.deepEqual(h.audio.sources,[]);assert.ok(h.log.includes('closeDocument'));
  const active=workerHarness();await active.controller.handle({type:'start.mic'});await active.controller.handle({type:'logout'});
  assert.deepEqual(active.audio.sources,[]);assert.equal(active.session.data.captionAuth,undefined);
});
test('failed WSS authorization never starts PCM and releases authorized physical source',async()=>{
  const connect=deferred(),h=lifecycleHarness({connect});await h.engine.prepare('tab','grant');
  const attached=assert.rejects(h.attach(),/WSS authorization failed/);await turn();connect.reject(new Error('WSS authorization failed'));await attached;
  assert.equal(h.track.readyState,'ended');assert.ok(!h.log.includes('capture.start'));assert.equal(h.log.filter(x=>x==='client.close').length,1);
});
test('late stream.ready after stop cannot start worklet or stop/end resources twice',async()=>{
  const connect=deferred(),h=lifecycleHarness({connect});await h.engine.prepare('tab','grant');
  const attached=assert.rejects(h.attach(),{code:'AbortError'});await turn();await h.engine.stopAll();connect.resolve();await attached;
  assert.ok(!h.log.includes('capture.start'));assert.equal(h.log.filter(x=>x==='track.stop').length,1);assert.equal(h.log.filter(x=>x==='client.end').length,1);assert.equal(h.log.filter(x=>x==='client.close').length,1);
});
test('caption auth/session boundary clears synchronously and rejects late A snapshot after logout/B',async()=>{
  let rendered=['private-A'];const gate=createCaptionState(()=>{rendered=[];});
  gate.observe({base:'https://api.test',authenticated:true,authGeneration:'A',run:{id:'A-run'}});rendered=['private-A'];
  const response=deferred(),ticket=gate.ticket();const pending=response.promise.then(snapshot=>{if(gate.accepts(ticket))rendered=snapshot;});
  gate.invalidate();assert.deepEqual(rendered,[]);
  gate.observe({base:'https://api.test',authenticated:false,authGeneration:null,run:null});
  gate.observe({base:'https://api.test',authenticated:true,authGeneration:'B',run:{id:'B-run'}});rendered=['private-B'];
  response.resolve(['late-private-A']);await pending;assert.deepEqual(rendered,['private-B']);
  gate.observe({base:'https://api.test',authenticated:true,authGeneration:'B',run:{id:'next-run'}});assert.deepEqual(rendered,[]);
});
