import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createCaptureEngine,sanitizeInputDiagnostics} from '../../apps/chrome-extension/src/offscreen-core.mjs';
import {createWorkerController} from '../../apps/chrome-extension/src/worker-core.mjs';
import {createSidepanel} from '../../apps/chrome-extension/src/sidepanel.mjs';

const html=await readFile(new URL('../../apps/chrome-extension/src/sidepanel.html',import.meta.url),'utf8');
const offscreenSource=await readFile(new URL('../../apps/chrome-extension/src/offscreen-core.mjs',import.meta.url),'utf8');
const panelSource=await readFile(new URL('../../apps/chrome-extension/src/sidepanel.mjs',import.meta.url),'utf8');
const limitations=['post_conversion_only','not_speech_detection','not_permission_diagnosis'];
const states={warming_up:'等待处理后 PCM',no_frames:'尚未收到 PCM 帧',stalled:'PCM 帧已停滞',clipping:'电平削波偏多',all_zero:'窗口样本全零',near_silence:'电平接近静音',low_level:'电平偏低',signal_present:'已观察到电平'};
const clone=value=>structuredClone(value);
const deferred=()=>{let resolve;const promise=new Promise(yes=>{resolve=yes;});return {promise,resolve};};
const turn=()=>new Promise(resolve=>setImmediate(resolve));
async function settle(){await turn();await turn();}
const report=(extra={})=>({schema_version:1,active:true,source:'mic',state:'signal_present',input_sample_rate:48000,processed_sample_rate:16000,elapsed_ms:250,window_audio_ms:20,observed_frames:1,observed_samples:320,rms:0.1,peak:0.2,zero_ratio:0,clip_ratio:0,limitations:[...limitations],...extra});
const emptyReport=state=>report({state,window_audio_ms:0,observed_frames:0,observed_samples:0,rms:0,peak:0,zero_ratio:0,clip_ratio:0});
const diagnostics=(engine,source='mic')=>engine.snapshot().sources.find(slot=>slot.source===source)?.diagnostics;
function captureHarness({processor,connect,drain,immediate}={}){
  const callbacks=[],clients=[],tracks=[],changes=[];
  class Context{constructor(){this.state='running';this.destination={};}createMediaStreamSource(){return {connect(){},disconnect(){}};}async resume(){}async close(){}}
  class Client{constructor(options){this.options=options;clients.push(this);}async connect(){if(connect)await connect.promise;}sendSamples(){}async end(){if(drain)await drain.promise;}close(){}}
  const engine=createCaptureEngine({AudioContext:Context,AudioStreamClient:Client,onChange:value=>changes.push(value),mediaDevices:{async getUserMedia(){const track={readyState:'live',stop(){this.readyState='ended';},addEventListener(){}};tracks.push(track);return {getAudioTracks:()=>[track],getTracks:()=>[track]};}},async captureStream(stream,options){callbacks.push(options);if(immediate)options.onDiagnostics(immediate);if(processor)await processor.promise;return {async stop(){stream.getTracks().forEach(track=>track.stop());options.onDiagnostics(report({rms:0.9}));}};}});
  const attach=(source='mic')=>engine.attach({source,url:'ws://127.0.0.1/v1/streams',token:'fixture-stream',epoch:1,sessionId:'session-A',trackId:'track-'+source,expiresIn:300});
  const start=async(source='mic')=>{await engine.prepare(source,'fixture-grant');return attach(source);};
  return {engine,callbacks,clients,tracks,changes,attach,start};
}

test('fixed schema rebuild pins source and never copies metadata, external arrays or getters',()=>{
  const input=report({source:'tab',pcm:new Int16Array([1]),text:'PRIVATE',label:'PRIVATE',deviceId:'PRIVATE',sessionId:'PRIVATE',token:'PRIVATE'});
  Object.defineProperty(input,'raw',{get(){assert.fail('must not inspect extra metadata');}});
  input.limitations=['PRIVATE'];const safe=sanitizeInputDiagnostics(input,'mic');
  assert.deepEqual(Object.keys(safe).sort(),Object.keys(report()).sort());assert.equal(safe.source,'mic');assert.deepEqual(safe.limitations,limitations);
  input.limitations[0]='CHANGED';safe.limitations[0]='MUTATED';assert.deepEqual(sanitizeInputDiagnostics(input,'mic').limitations,limitations);
  assert.ok(!JSON.stringify(sanitizeInputDiagnostics(input,'mic')).includes('PRIVATE'));assert.equal(sanitizeInputDiagnostics(input,'system'),null);
});

test('strict numeric bounds reject nonfinite, coercible, negative and oversized counters',()=>{
  const invalid={schema_version:[0,2,'1'],active:[false,1,'true'],state:['inactive','speech','<img>'],processed_sample_rate:[48000,'16000',NaN],input_sample_rate:[7999,384001,Infinity,'48000',{}],elapsed_ms:[-1,Infinity,NaN,Number.MAX_SAFE_INTEGER+1,'1'],window_audio_ms:[-1,4001,NaN,'20'],observed_frames:[-1,1.5,257,Infinity,'1'],observed_samples:[-1,0.5,64001,NaN,'320'],rms:[-1,1.01,NaN,'0.1'],peak:[-1,1.01,Infinity,{}],zero_ratio:[-1,1.01,NaN,[]],clip_ratio:[-1,1.01,Infinity,null]};
  for(const [key,values] of Object.entries(invalid))for(const value of values)assert.equal(sanitizeInputDiagnostics(report({[key]:value}),'mic'),null,key);
  for(const value of [null,undefined,[],new Int16Array([1]),new ArrayBuffer(16)])assert.equal(sanitizeInputDiagnostics(value,'mic'),null);
  const bad=report();Object.defineProperty(bad,'rms',{get(){throw Error('PRIVATE');}});assert.equal(sanitizeInputDiagnostics(bad,'mic'),null);
  for(const patch of [{rms:0.3,peak:0.2},{zero_ratio:0.8,clip_ratio:0.3},{window_audio_ms:21}])assert.equal(sanitizeInputDiagnostics(report(patch),'mic'),null);
});

test('no observed PCM cannot claim quiet or signal; unknown context input rate remains unknown',()=>{
  for(const state of ['warming_up','no_frames','stalled'])assert.equal(sanitizeInputDiagnostics(emptyReport(state),'tab').state,state);
  for(const state of ['clipping','all_zero','near_silence','low_level','signal_present'])assert.equal(sanitizeInputDiagnostics(emptyReport(state),'mic'),null);
  assert.equal(sanitizeInputDiagnostics(report({observed_frames:0}),'mic'),null);
  assert.equal(sanitizeInputDiagnostics(emptyReport('no_frames'),'mic').observed_samples,0);
  const input=report();delete input.input_sample_rate;assert.equal(sanitizeInputDiagnostics(input,'mic').input_sample_rate,null);
  for(const rate of [null,8000,384000])assert.equal(sanitizeInputDiagnostics(report({input_sample_rate:rate}),'mic').input_sample_rate,rate);
  assert.equal(sanitizeInputDiagnostics(report({elapsed_ms:250.125,window_audio_ms:19.5,observed_samples:312}),'mic').elapsed_ms,250.125);
});

test('prepared and connected live tracks have no invented diagnosis or extension pulse timer',async t=>{
  t.mock.timers.enable({apis:['setTimeout','Date'],now:1000});const connect=deferred(),h=captureHarness({connect});
  t.after(async()=>{connect.resolve();await h.engine.stopAll();});await h.engine.prepare('mic');t.mock.timers.tick(250);
  assert.equal(diagnostics(h.engine),undefined);assert.equal(h.callbacks.length,0);
  const pending=h.attach();await turn();h.clients[0].options.onState({state:'connected'});t.mock.timers.tick(250);
  assert.equal(diagnostics(h.engine),undefined);connect.resolve();await pending;
  assert.equal(h.callbacks[0].source,'mic');assert.equal(h.callbacks[0].monitor,false);assert.equal(typeof h.callbacks[0].onDiagnostics,'function');
  t.mock.timers.tick(1000);assert.equal(diagnostics(h.engine),undefined);
});

test('starting reports are latest-only sanitized snapshots, with no caption-history insertion',async t=>{
  const processor=deferred(),h=captureHarness({processor,immediate:emptyReport('warming_up')});
  t.after(async()=>{processor.resolve();await h.engine.stopAll();});await h.engine.prepare('mic');const pending=h.attach();await turn();
  assert.equal(h.engine.snapshot().sources[0].state,'starting');assert.equal(diagnostics(h.engine).state,'warming_up');
  for(let i=0;i<80;i++)h.callbacks[0].onDiagnostics(report({elapsed_ms:i*250}));
  assert.equal(diagnostics(h.engine).elapsed_ms,79*250);assert.deepEqual(h.engine.snapshot().events,[]);
  const returned=diagnostics(h.engine);returned.limitations.push('PRIVATE');returned.rms=1;
  assert.equal(diagnostics(h.engine).rms,0.1);assert.deepEqual(diagnostics(h.engine).limitations,limitations);
  processor.resolve();await pending;
});

test('invalid or inactive current callback clears old level without payload errors',async t=>{
  const h=captureHarness();t.after(()=>h.engine.stopAll());await h.start();const callback=h.callbacks[0].onDiagnostics;
  for(const invalid of [report({observed_samples:64001}),report({active:false,state:'inactive'}),null]){callback(report());assert.ok(diagnostics(h.engine));callback(invalid);assert.equal(diagnostics(h.engine),undefined);assert.equal(h.engine.snapshot().lastError,null);}
  callback(report());const bad={...report()};Object.defineProperty(bad,'rms',{get(){throw Error('PRIVATE');}});
  assert.doesNotThrow(()=>callback(bad));assert.equal(diagnostics(h.engine),undefined);
  assert.ok(!JSON.stringify(h.engine.snapshot()).includes('PRIVATE'));
});

test('stop clears before await and diagnostics stay absent while slots are still draining',async t=>{
  const drain=deferred(),h=captureHarness({drain});t.after(async()=>{drain.resolve();await h.engine.stopAll();});await h.start();
  h.callbacks[0].onDiagnostics(report());const stopping=h.engine.stopAll();
  assert.equal(h.tracks[0].readyState,'ended');assert.equal(diagnostics(h.engine),undefined);
  h.callbacks[0].onDiagnostics(report());await turn();assert.equal(h.engine.snapshot().sources[0].state,'draining');assert.equal(diagnostics(h.engine),undefined);
  assert.ok(h.changes.filter(change=>change.sources.some(slot=>['stopping','draining'].includes(slot.state))).every(change=>change.sources.every(slot=>slot.diagnostics===undefined)));
  drain.resolve();await stopping;assert.deepEqual(h.engine.snapshot().sources,[]);
});

test('old callbacks cannot contaminate a new slot or the other source and report source is pinned',async t=>{
  const h=captureHarness();t.after(()=>h.engine.stopAll());await h.start();const old=h.callbacks[0].onDiagnostics;old(report());await h.engine.stopAll();
  await h.start();old(report({rms:0.9}));assert.equal(diagnostics(h.engine),undefined);
  await h.start('tab');assert.equal(h.callbacks[2].source,'tab');assert.equal(h.callbacks[2].monitor,false);
  h.callbacks[1].onDiagnostics(report({source:'tab',rms:0.1}));h.callbacks[2].onDiagnostics(report({source:'mic',rms:0.5,peak:0.6}));
  assert.equal(diagnostics(h.engine,'mic').source,'mic');assert.equal(diagnostics(h.engine,'tab').source,'tab');assert.equal(diagnostics(h.engine,'mic').rms,0.1);
  h.clients[1].options.onState({state:'connected'});h.callbacks[1].onDiagnostics(report({rms:0.8}));assert.equal(diagnostics(h.engine),undefined);
  assert.equal(diagnostics(h.engine,'tab').rms,0.5);
});

const base='http://127.0.0.1:18930';
function workerHarness(){
  const writes=[],data={captionAuth:{base,token:'FIXTURE-AUTH',expiresAt:Date.now()+600000,generation:'auth-A'},captionRun:{id:'session-A',base,authGeneration:'auth-A',owned:false,createdByExtension:false,tracks:[{id:'track-mic',source:'mic'},{id:'track-tab',source:'tab'}],drainConfirmed:false}};
  const area=(initial,kind)=>({data:initial,async get(key){return {[key]:clone(initial[key])};},async set(value){writes.push({kind,value:clone(value)});Object.assign(initial,clone(value));},async remove(key){delete initial[key];}});
  const session=area(data,'session'),local=area({},'local'),audio={sources:[{source:'mic',state:'capturing',sessionId:'session-A',trackId:'track-mic',diagnostics:report()}],events:[],drainConfirmed:true};
  let exists=true;const queues=[];
  const chrome={storage:{session,local},permissions:{contains:async()=>true},runtime:{getURL:path=>'chrome-extension://ours/'+path,getContexts:async()=>exists?[{}]:[],async sendMessage(value){assert.equal(value.target,'offscreen');assert.equal(value.channel,'cantonese-captions/v1');if(value.type==='offscreen.status'&&queues.length)return {ok:true,data:await queues.shift()()};if(value.type==='offscreen.stopAll')audio.sources=[];return {ok:true,data:audio};}},offscreen:{async closeDocument(){exists=false;}}};
  const controller=createWorkerController(chrome,async()=>assert.fail('no network is needed for fixture status/drain'));
  return {controller,audio,session,local,writes,queueStatus:fn=>queues.push(fn)};
}

test('worker bypass is sanitized into bounded source rows and never stored or aliased',async()=>{
  const h=workerHarness();Object.assign(h.audio,{authenticated:false,token:'PRIVATE',diagnostics:report(),lastError:{text:'PRIVATE'}});
  Object.assign(h.audio.sources[0],{pcm:new Int16Array([1]),label:'PRIVATE',deviceId:'PRIVATE'});h.audio.sources[0].diagnostics=report({source:'tab',text:'PRIVATE',limitations:['PRIVATE']});
  const state=await h.controller.handle({type:'status'});assert.equal(state.authenticated,true);
  assert.deepEqual(Object.keys(state.sources[0]).sort(),['source','state','sessionId','trackId','diagnostics'].sort());assert.equal(state.sources[0].diagnostics.source,'mic');assert.equal(state.lastError,null);
  assert.notEqual(state.sources,h.audio.sources);assert.notEqual(state.sources[0].diagnostics,h.audio.sources[0].diagnostics);assert.deepEqual(state.sources[0].diagnostics.limitations,limitations);
  state.sources[0].diagnostics.limitations.push('MUTATED');assert.deepEqual((await h.controller.handle({type:'status'})).sources[0].diagnostics.limitations,limitations);
  assert.ok(!JSON.stringify(state).includes('PRIVATE'));assert.deepEqual(h.writes,[]);await h.controller.handle({type:'stop.all'});
  assert.ok(!JSON.stringify(h.writes).includes('diagnostics'));assert.ok(!JSON.stringify(h.session.data).includes('observed_samples'));assert.deepEqual(h.local.data,{});
});

test('worker independently drops invalid bypass reports and diagnostics outside matched run/track',async()=>{
  for(const patch of [report({observed_frames:257}),report({observed_samples:Infinity}),report({input_sample_rate:'48000'}),report({active:false})]){
    const h=workerHarness();h.audio.sources[0].diagnostics=patch;assert.equal((await h.controller.handle({type:'status'})).sources[0].diagnostics,undefined);
  }
  for(const patch of [{sessionId:'session-B'},{trackId:'track-other'},{state:'prepared'},{state:'draining'}]){
    const h=workerHarness();Object.assign(h.audio.sources[0],patch);const state=await h.controller.handle({type:'status'});assert.ok(state.sources.every(slot=>!slot.diagnostics));
  }
  const h=workerHarness();h.audio.sources.push({source:'tab',state:'capturing',sessionId:'session-A',trackId:'track-tab',diagnostics:report({source:'mic'})});
  assert.equal((await h.controller.handle({type:'status'})).sources[1].diagnostics.source,'tab');
});

test('pending worker status cannot return a stopped or logged-out slot report',async()=>{
  for(const type of ['stop.all','logout']){
    const h=workerHarness(),gate=deferred(),old=clone(h.audio);h.queueStatus(()=>gate.promise);
    const pending=h.controller.handle({type:'status'}),rejected=assert.rejects(pending,{code:'AbortError'});await turn();await h.controller.handle({type});gate.resolve(old);await rejected;
    assert.deepEqual((await h.controller.handle({type:'status'})).sources,[]);assert.ok(!JSON.stringify(h.writes).includes('diagnostics'));
  }
});

test('pending worker status rejects auth/workspace drift rather than relabeling old diagnostics',async()=>{
  const h=workerHarness(),gate=deferred(),old=clone(h.audio);h.queueStatus(()=>gate.promise);
  const pending=h.controller.handle({type:'status'}),rejected=assert.rejects(pending,{code:'AbortError'});await turn();
  h.session.data.captionAuth={...h.session.data.captionAuth,generation:'auth-B',tenantId:'team-B'};gate.resolve(old);await rejected;
  assert.equal(h.writes.length,0);
});

class Node{
  constructor(tag,id=''){this.tagName=tag.toUpperCase();this.id=id;this.children=[];this.attributes=new Map();this.listeners=new Map();this.hidden=false;this.disabled=false;this._text='';this._value='';}
  set innerHTML(_value){assert.fail('HTML sink is forbidden');}get innerHTML(){assert.fail('HTML read is forbidden');}
  set textContent(value){assert.equal(typeof value,'string');this._text=value;this.children=[];}get textContent(){return this._text+this.children.map(node=>node.textContent).join('');}
  set value(value){assert.equal(typeof value,'string');this._value=this.tagName==='SELECT'&&!this.children.some(node=>node.value===value)?'':value;}get value(){return this._value;}
  append(...nodes){for(const node of nodes){assert.ok(node instanceof Node);if(node.tagName==='#FRAGMENT')this.append(...node.children);else this.children.push(node);}}
  replaceChildren(...nodes){this._text='';this.children=[];this.append(...nodes);if(this.tagName==='SELECT')this._value=this.children[0]?.value||'';}
  setAttribute(name,value){this.attributes.set(name,value);}removeAttribute(name){this.attributes.delete(name);}
  addEventListener(type,fn){if(!this.listeners.has(type))this.listeners.set(type,new Set());this.listeners.get(type).add(fn);}removeEventListener(type,fn){this.listeners.get(type)?.delete(fn);}
  dispatch(type){for(const fn of this.listeners.get(type)||[])fn({preventDefault(){}});}
}
const panelState=()=>({base,authenticated:true,authGeneration:'auth-A',workspace:{id:'team-A',name:'Alpha'},selectedSession:{id:'session-A',title:'Meeting',state:'active',completed:false,permissions:{read:true,capture:true}},run:{id:'session-A'},sources:[{source:'mic',state:'capturing',sessionId:'session-A',trackId:'track-mic',diagnostics:report()}]});
function panelHarness(){
  const nodes=new Map();for(const match of html.matchAll(/<([a-z][a-z0-9-]*)\b[^>]*\bid="([^"]+)"[^>]*>/g)){assert.ok(!nodes.has(match[2]));nodes.set(match[2],new Node(match[1],match[2]));}
  const document={activeElement:null,hidden:false,getElementById(id){assert.ok(nodes.has(id),'unknown DOM id '+id);return nodes.get(id);},createElement:tag=>new Node(tag),createDocumentFragment:()=>new Node('#fragment')};
  const $=id=>document.getElementById(id);for(const value of ['conversation','meeting']){const option=new Node('option');option.value=value;$('scenario').append(option);}$('scenario').value='conversation';
  const control={state:panelState()},queues=new Map(),calls=[];
  const chrome={runtime:{id:'ours',getURL:path=>'chrome-extension://ours/'+path,onMessage:{addListener(){},removeListener(){}},async sendMessage(value){calls.push(value);const next=queues.get(value.type)?.shift();if(next)return {ok:true,data:clone(await next())};
    let data;if(value.type==='status')data=control.state;else if(value.type==='workspaces.list')data={workspaces:[{id:'team-A',name:'Alpha'},{id:'team-B',name:'Beta'}],active_tenant_id:control.state.workspace?.id};else if(value.type==='sessions.list')data={sessions:[control.state.selectedSession,{...control.state.selectedSession,id:'session-B',title:'Other'}].filter(Boolean)};else if(value.type==='snapshot')data={id:control.state.run?.id||control.state.selectedSession?.id,segments:[],tracks:[]};else data=control.state;return {ok:true,data:clone(data)};}},permissions:{request(){assert.fail('diagnostics must not request permissions');}},tabs:{query(){assert.fail('diagnostics must not inspect tabs');}}};
  const app=createSidepanel({document,window:{addEventListener(){},removeEventListener(){}},chrome,navigator:{mediaDevices:{getUserMedia(){assert.fail('diagnostics must not capture');}}},setInterval(_fn,ms){assert.equal(ms,1000);return 1;},clearInterval(id){assert.equal(id,1);}});
  return {app,$,control,calls,queue(type,fn){if(!queues.has(type))queues.set(type,[]);queues.get(type).push(fn);}};
}

test('strict panel DOM uses fixed Chinese states, bounded numeric formatting and unknown rate',async t=>{
  const h=panelHarness();t.after(()=>h.app.destroy());await h.app.ready;
  for(const [state,label] of Object.entries(states)){const next=panelState();next.sources[0].diagnostics=report({state,input_sample_rate:null,text:'<img src=x>',limitations:['PRIVATE']});h.app.render(next);const node=h.$('mic-diagnostics');assert.equal(node.hidden,false);assert.ok(node.textContent.includes(label));assert.match(node.textContent,/上下文采样率 未知 → 16000 Hz/);assert.match(node.textContent,/RMS 0\.1000/);assert.ok(!node.textContent.includes('<img'));assert.ok(!node.textContent.includes('PRIVATE'));}
  const next=panelState();next.sources.push({...next.sources[0],source:'tab',trackId:'track-tab',diagnostics:report({source:'mic'})});h.app.render(next);assert.equal(h.$('tab-diagnostics').hidden,false);assert.equal(h.$('mic-diagnostics').hidden,false);
});

test('panel keeps diagnosis absent for prepared, invalid, missing or foreign-session reports',async t=>{
  const h=panelHarness();t.after(()=>h.app.destroy());await h.app.ready;
  for(const patch of [{state:'prepared'},{diagnostics:undefined},{diagnostics:report({rms:NaN})},{diagnostics:report({observed_samples:64001})},{diagnostics:emptyReport('all_zero')},{sessionId:'session-B'}]){const next=panelState();Object.assign(next.sources[0],patch);h.app.render(next);assert.equal(h.$('mic-diagnostics').hidden,true);assert.equal(h.$('mic-diagnostics').textContent,'');}
  for(const patch of [{authenticated:false},{run:null},{selectedSession:{...panelState().selectedSession,id:'session-B'}}]){h.app.render({...panelState(),...patch});assert.equal(h.$('mic-diagnostics').hidden,true);}
});

test('stop/logout/workspace/session actions clear panel synchronously and reject older status replies',async()=>{
  for(const type of ['stop.all','logout','workspaces.select','sessions.select']){
    const h=panelHarness();try{await h.app.ready;const old=clone(h.control.state),statusGate=deferred(),actionGate=deferred();h.queue('status',()=>statusGate.promise);
      const pending=h.app.refresh();await turn();h.queue(type,()=>actionGate.promise);
      if(type==='workspaces.select'){h.$('workspace').value='team-B';h.$('workspace-form').dispatch('submit');}
      else if(type==='sessions.select'){h.$('session').value='session-B';h.$('session-form').dispatch('submit');}
      else h.$(type==='logout'?'logout':'stop').dispatch('click');
      assert.equal(h.$('mic-diagnostics').hidden,true,type);assert.equal(h.$('mic-diagnostics').textContent,'',type);statusGate.resolve(old);await pending;assert.equal(h.$('mic-diagnostics').hidden,true,type);
      const cleared={...old,sources:[],run:null,...(type==='logout'?{authenticated:false,workspace:null,selectedSession:null}:{})};h.control.state=cleared;actionGate.resolve(cleared);await settle();assert.equal(h.$('mic-diagnostics').hidden,true,type);
    }finally{h.app.destroy();}
  }
});

test('external sid change and destroy cannot restore old diagnostics via pending status',async()=>{
  const h=panelHarness();await h.app.ready;const gate=deferred(),old=clone(h.control.state);h.queue('status',()=>gate.promise);const pending=h.app.refresh();await turn();
  h.app.render({...old,run:{id:'session-B'},selectedSession:{...old.selectedSession,id:'session-B'}});assert.equal(h.$('mic-diagnostics').hidden,true);gate.resolve(old);await pending;assert.equal(h.$('mic-diagnostics').hidden,true);
  h.app.render(old);assert.equal(h.$('mic-diagnostics').hidden,false);h.app.destroy();h.app.render(old);assert.equal(h.$('mic-diagnostics').hidden,true);
});

test('static boundaries retain status-only delivery, no additional timers, raw sinks or diagnostics persistence',()=>{
  assert.equal((offscreenSource.match(/setTimeout\(/g)||[]).length,2);assert.doesNotMatch(offscreenSource,/setInterval|chrome\.runtime|storage\./);
  assert.match(offscreenSource,/source:slot\.source,onDiagnostics,onSamples,onState:onCaptureState,monitor:false/);
  assert.doesNotMatch(panelSource,/innerHTML|outerHTML|insertAdjacentHTML|localStorage|sessionStorage/);
  assert.match(html,/id="tab-diagnostics"/);assert.match(html,/id="mic-diagnostics"/);assert.match(html,/处理后PCM电平；不是语音或权限诊断，不回听\/保存原音/);
  assert.ok(!panelSource.includes('JSON.stringify(diagnostics'));assert.equal(Object.keys(states).length,8);
});
