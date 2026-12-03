/** Mock capture handles, fake sockets, and plain DOM only: never real audio, browser, or network. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createCaptureEngine,sanitizeInputDiagnostics} from '../../apps/chrome-extension/src/offscreen-core.mjs';
import {createSidepanel} from '../../apps/chrome-extension/src/sidepanel.mjs';
import {AudioStreamClient} from '../../packages/stream-client/src/stream-client.mjs';
import {AUDIO_PROFILE_ID,audioProfileDescriptor,describeCaptureProcessing} from '../../packages/audio/src/audio-profile.mjs';

const html=await readFile(new URL('../../apps/chrome-extension/src/sidepanel.html',import.meta.url),'utf8');
const css=await readFile(new URL('../../apps/chrome-extension/src/sidepanel.css',import.meta.url),'utf8');
const panelSource=await readFile(new URL('../../apps/chrome-extension/src/sidepanel.mjs',import.meta.url),'utf8');
const offscreenSource=await readFile(new URL('../../apps/chrome-extension/src/offscreen-core.mjs',import.meta.url),'utf8');
const turn=()=>new Promise(resolve=>setImmediate(resolve));
const ready=()=>({type:'stream.ready',track_id:'mock-track',epoch:3,sample_rate:16000,credit_ms:100,max_batch_ms:100,expires_in:60,next_seq:'0',accepted_pts_end:'0'});
function captureHarness({realClient=false}={}){
  const clients=[],sockets=[],captures=[],constraints=[],changes=[],tracks=[],activity=[];
  class Socket{
    constructor(url){this.url=url;this.sent=[];this.readyState=0;this.bufferedAmount=0;sockets.push(this);}
    open(){this.readyState=1;this.onopen();}
    send(value){assert.equal(this.readyState,1);this.sent.push(value);}
    reply(value){this.onmessage({data:JSON.stringify(value)});}
    close(){this.readyState=3;this.onclose?.();}
  }
  class Client extends AudioStreamClient{constructor(options){super({...options,WebSocketClass:Socket});this.options=options;clients.push(this);}}
  class OptionsOnly{constructor(options){this.options=options;clients.push(this);}async connect(){}async end(){}close(){}sendSamples(){}}
  class Context{constructor(){this.destination={};this.state='running';activity.push('monitor');}createMediaStreamSource(){return{connect(){},disconnect(){}};}async resume(){}async close(){}}
  const engine=createCaptureEngine({AudioStreamClient:realClient?Client:OptionsOnly,AudioContext:Context,
    mediaDevices:{async getUserMedia(options){constraints.push(options);const track={readyState:'live',stops:0,stop(){this.readyState='ended';this.stops++;},addEventListener(){}};tracks.push(track);return{getTracks:()=>[track],getAudioTracks:()=>[track]};}},
    captureStream:async(stream,options)=>{captures.push(options);return{stop(){for(const track of stream.getTracks())if(track.readyState!=='ended')track.stop();}};},onChange:value=>changes.push(value)});
  const attach=source=>engine.attach({source,url:'wss://mock.invalid/v1/streams',token:'mock-stream-token',epoch:3,sessionId:'mock-session',trackId:'mock-track',expiresIn:60});
  return {engine,attach,clients,sockets,captures,constraints,changes,tracks,activity};
}

test('extension mic and tab constructors opt into profile without changing constraints, replay, or status metadata',async t=>{
  t.mock.timers.enable({apis:['setTimeout','setInterval','Date'],now:1000});const h=captureHarness();t.after(()=>h.engine.stopAll());
  for(const source of ['mic','tab']){await h.engine.prepare(source,'mock-chrome-grant');assert.equal(h.captures.length,source==='mic'?0:1);await h.attach(source);}
  assert.deepEqual(h.clients.map(client=>client.options.audioProfile),[AUDIO_PROFILE_ID,AUDIO_PROFILE_ID]);assert.ok(h.clients.every(client=>client.options.enableGapReplay===true));
  assert.deepEqual(h.constraints[0],{audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:false},video:false});
  assert.deepEqual(h.constraints[1],{audio:{mandatory:{chromeMediaSource:'tab',chromeMediaSourceId:'mock-chrome-grant'}},video:false});
  assert.deepEqual(h.captures.map(value=>value.source),['mic','tab']);assert.ok(h.captures.every(value=>value.monitor===false));
  for(const slot of h.engine.snapshot().sources)assert.deepEqual(Object.keys(slot),['source','state','sessionId','trackId']);
  assert.ok(offscreenSource.includes("from './shared/audio-profile.mjs'"));
});

test('extension actual stream waits exact requested descriptor before worklet capture starts',async t=>{
  t.mock.timers.enable({apis:['setTimeout','setInterval','Date'],now:1000});const h=captureHarness({realClient:true});
  t.after(async()=>{h.clients.forEach(client=>client.close());await h.engine.stopAll().catch(()=>{});});
  await h.engine.prepare('mic');const attaching=h.attach('mic'),socket=h.sockets[0];socket.open();
  const request=JSON.parse(socket.sent[0]);assert.equal(request.audio_profile,AUDIO_PROFILE_ID);assert.equal(request.audio_replay,'same-lease-v1');
  await turn();assert.equal(h.captures.length,0);assert.equal(h.clients[0].ready,false);
  socket.reply({...ready(),...(request.audio_profile===AUDIO_PROFILE_ID?{audio_profile:audioProfileDescriptor()}:{})});await attaching;
  assert.equal(h.clients[0].ready,true);assert.equal(h.captures.length,1);assert.equal(h.engine.snapshot().sources[0].state,'capturing');
});

test('extension missing or malformed requested descriptor stops mock source with no capture, PCM, ready timers or retry',async t=>{
  t.mock.timers.enable({apis:['setTimeout','setInterval','Date'],now:1000});
  for(const patch of [{},{audio_profile:{...audioProfileDescriptor(),channels:true}},{audio_profile:{...audioProfileDescriptor(),extra:'PRIVATE'}}]){
    const h=captureHarness({realClient:true});await h.engine.prepare('mic');const attaching=h.attach('mic'),rejected=assert.rejects(attaching),socket=h.sockets[0];socket.open();socket.reply({...ready(),...patch});await rejected;await turn();
    const client=h.clients[0];assert.equal(client.failure.code,'audio_profile_mismatch');assert.equal(client.ready,false);assert.equal(h.captures.length,0);
    assert.equal(socket.sent.filter(value=>value instanceof ArrayBuffer).length,0);assert.equal(h.sockets.length,1);assert.equal(h.tracks[0].stops,1);
    for(const key of ['expiryTimer','renewSchedule','heartbeat','pumpTimer'])assert.equal(client[key],undefined,key);
    assert.deepEqual(h.engine.snapshot().sources,[]);assert.ok(!h.changes.some(value=>value.sources.some(slot=>slot.state==='capturing')));
    client.close();await h.engine.stopAll().catch(()=>{});
  }
});

const paragraph=id=>{const match=new RegExp('<p id="'+id+'"([^>]*)>([^<]*)</p>').exec(html);assert.ok(match,id);return{attributes:match[1],text:match[2]};};
test('extension fixed readonly source labels disclose output-only scope and source-specific processing before Start',()=>{
  const output=paragraph('capture-output-profile'),mic=paragraph('mic-processing-summary'),tab=paragraph('tab-processing-summary');
  for(const phrase of [AUDIO_PROFILE_ID,'16000 Hz','PCM16LE','不证明硬件采样率','识别就绪或音质'])assert.ok(output.text.includes(phrase),phrase);
  for(const value of [mic,tab]){assert.doesNotMatch(value.attributes,/hidden|contenteditable|role="status"/);for(const phrase of ['源码说明，未运行验证','声道算术平均','加权面积重采样','browser-weighted-area-v1','无校准抗混叠保证','无应用语音检测'])assert.ok(value.text.includes(phrase),phrase);}
  assert.match(mic.text,/请求 AEC\/NS、禁用 AGC，浏览器实际应用未验证/);assert.match(tab.text,/标签页 \/ 系统来源的浏览器处理未指定/);assert.doesNotMatch(tab.text,/AEC|NS|AGC/);
  for(const source of ['mic','tab'])assert.ok(html.indexOf('id="'+source+'-processing-summary"')<html.indexOf('id="start-'+source+'"'));
  assert.match(css,/\.processing-summary\{[^}]*white-space:normal;overflow-wrap:anywhere/);
});

class Node{
  constructor(tag,id=''){this.tagName=tag.toUpperCase();this.id=id;this.children=[];this.hidden=false;this.disabled=false;this._text='';this._value='';this.attributes=new Map();this.listeners=new Map();}
  set textContent(value){assert.equal(typeof value,'string');this._text=value;this.children=[];}get textContent(){return this._text+this.children.map(node=>node.textContent).join('');}
  set value(value){assert.equal(typeof value,'string');this._value=value;}get value(){return this._value;}
  append(...nodes){for(const node of nodes){if(node.tagName==='#FRAGMENT')this.append(...node.children);else this.children.push(node);}}
  replaceChildren(...nodes){this._text='';this.children=[];this.append(...nodes);}
  setAttribute(name,value){this.attributes.set(name,value);}removeAttribute(name){this.attributes.delete(name);}
  addEventListener(name,fn){this.listeners.set(name,fn);}removeEventListener(name){this.listeners.delete(name);}
  set innerHTML(_){assert.fail('No HTML injection');}
}
function panelHarness(){
  const nodes=new Map();for(const match of html.matchAll(/<([a-z][a-z0-9-]*)\b[^>]*\bid="([^"]+)"[^>]*>/g))nodes.set(match[2],new Node(match[1],match[2]));
  for(const id of ['capture-output-profile','mic-processing-summary','tab-processing-summary'])nodes.get(id).textContent=paragraph(id).text;
  const document={activeElement:null,hidden:false,getElementById(id){assert.ok(nodes.has(id),id);return nodes.get(id);},createElement:tag=>new Node(tag),createDocumentFragment:()=>new Node('#fragment')};
  const calls=[],activity=[];const state={base:'https://mock.invalid',authenticated:false,workspace:null,selectedSession:null,run:null,sources:[]};
  const chrome={runtime:{id:'mock-extension',getURL:path=>'chrome-extension://mock-extension/'+path,onMessage:{addListener(){},removeListener(){}},async sendMessage(value){calls.push(value);assert.equal(value.type,'status');return{ok:true,data:state};}},permissions:{request(){activity.push('permissions');assert.fail('No permission activity');}},tabs:{query(){activity.push('tabs');assert.fail('No tab activity');}}};
  const app=createSidepanel({document,chrome,window:{addEventListener(){},removeEventListener(){}},navigator:{mediaDevices:{getUserMedia(){activity.push('capture');assert.fail('No capture');}}},setInterval(_fn,ms){assert.equal(ms,1000);return 1;},clearInterval(id){assert.equal(id,1);}});
  return {app,calls,activity,$:id=>document.getElementById(id),state};
}

test('extension disclosure never learns remote profile/processing metadata or adds startup activity and survives logout',async t=>{
  const h=panelHarness();t.after(()=>h.app.destroy());await h.app.ready;
  const before=['capture-output-profile','mic-processing-summary','tab-processing-summary'].map(id=>h.$(id).textContent);
  const untrusted={...h.state};for(const key of ['processingSummary','audio_profile','output_profile_id'])Object.defineProperty(untrusted,key,{get(){assert.fail('Read private remote '+key);}});
  h.app.render(untrusted);h.app.render({...h.state,authenticated:false,sources:[],run:null});
  assert.deepEqual(['capture-output-profile','mic-processing-summary','tab-processing-summary'].map(id=>h.$(id).textContent),before);
  assert.deepEqual(h.calls.map(value=>value.type),['status']);assert.deepEqual(h.activity,[]);
  assert.doesNotMatch(panelSource,/processing-summary|capture-output-profile|describeCaptureProcessing|audio_profile|output_profile_id/);
});

test('extension processing disclosure remains outside unchanged numeric diagnostics and readonly source reports',()=>{
  const raw={schema_version:1,active:true,state:'signal_present',input_sample_rate:null,processed_sample_rate:16000,elapsed_ms:20,window_audio_ms:20,observed_frames:1,observed_samples:320,rms:0.1,peak:0.2,zero_ratio:0,clip_ratio:0};
  const report=sanitizeInputDiagnostics({...raw,processingSummary:'PRIVATE',audio_profile:audioProfileDescriptor()},'mic');
  assert.deepEqual(Object.keys(report),['schema_version','active','source','state','input_sample_rate','processed_sample_rate','elapsed_ms','window_audio_ms','observed_frames','observed_samples','rms','peak','zero_ratio','clip_ratio','limitations']);
  assert.ok(!JSON.stringify(report).includes('PRIVATE'));assert.equal(Object.keys(describeCaptureProcessing('mic')).length,8);assert.ok(Object.isFrozen(describeCaptureProcessing('tab')));
  assert.equal(describeCaptureProcessing('system').enhancement,'browser_source_processing_unspecified');
  assert.equal((offscreenSource.match(/setTimeout\(/g)||[]).length,2);assert.doesNotMatch(offscreenSource,/setInterval|chrome\.runtime|storage\.|processingSummary|describeCaptureProcessing/);
});

test('legacy nonrequesting fake websocket still receives old ready shape, never an unsolicited profile',async t=>{
  t.mock.timers.enable({apis:['setTimeout','setInterval','Date'],now:1000});const sent=[];
  class Socket{constructor(){this.readyState=0;this.bufferedAmount=0;}send(value){sent.push(value);}close(){this.readyState=3;this.onclose?.();}}
  const client=new AudioStreamClient({url:'wss://mock.invalid/v1/streams',token:'legacy-mock-token',epoch:3,WebSocketClass:Socket});t.after(()=>client.close());
  const connecting=client.connect();client.socket.readyState=1;client.socket.onopen();const request=JSON.parse(sent[0]);assert.ok(!Object.hasOwn(request,'audio_profile'));
  const response=ready();if(request.audio_profile===AUDIO_PROFILE_ID)response.audio_profile=audioProfileDescriptor();
  assert.ok(!Object.hasOwn(response,'audio_profile'));client.socket.onmessage({data:JSON.stringify(response)});await connecting;assert.equal(client.ready,true);
});
