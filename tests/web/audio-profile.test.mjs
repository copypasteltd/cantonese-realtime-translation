/** Source + VM + fake-WebSocket contracts only. No listener, browser, device, or real audio. */
import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFile} from 'node:fs/promises';
import {prepareMicrophoneStream} from '../../apps/web/src/capture-stream.mjs';
import {AudioStreamClient} from '../../packages/stream-client/src/stream-client.mjs';
import {AUDIO_PROFILE_ID,audioProfileDescriptor} from '../../packages/audio/src/audio-profile.mjs';

const appSource = await readFile(new URL('../../apps/web/src/app.mjs',import.meta.url),'utf8');
const html = await readFile(new URL('../../apps/web/src/index.html',import.meta.url),'utf8');
const captureSource = await readFile(new URL('../../apps/web/src/capture-stream.mjs',import.meta.url),'utf8');
const grant = () => ({track:{id:'profile-track',epoch:7},stream_token:'mock-stream-token',expires_in:60,ws_url:'/v1/streams'});
const ready = () => ({type:'stream.ready',track_id:'profile-track',epoch:7,sample_rate:16000,credit_ms:100,max_batch_ms:100,expires_in:60,next_seq:'0',accepted_pts_end:'0'});
const callbacks = {onTrack(){},onState(){},onEvent(){},onError(){}};
async function prepare(Client,extra={}) {
  return prepareMicrophoneStream({api:async()=>grant(),AudioStreamClient:Client,sessionId:'profile-session',clientInstance:'mock-client',origin:'https://mock.invalid',isCurrent:()=>true,...callbacks,...extra});
}
function socketHarness() {
  const sockets=[],clients=[],states=[];
  class Socket {
    constructor(url){this.url=url;this.readyState=0;this.bufferedAmount=0;this.sent=[];sockets.push(this);}
    send(value){assert.equal(this.readyState,1);this.sent.push(value);}
    open(){this.readyState=1;this.onopen();}
    reply(value){this.onmessage({data:JSON.stringify(value)});}
    close(){this.readyState=3;this.onclose?.();}
  }
  class Client extends AudioStreamClient {
    constructor(options){super({...options,WebSocketClass:Socket});clients.push(this);}
  }
  return {Client,sockets,clients,states};
}
const binaryCount = socket => socket.sent.filter(value=>value instanceof ArrayBuffer).length;

test('web actual capture constructor opts into fixed output profile without changing authorization or renewal bodies',async()=>{
  const calls=[];let selected='profile-session';
  class OptionsOnly {constructor(options){this.options=options;}}
  const client=await prepare(OptionsOnly,{api:async(path,options)=>{calls.push({path,options});return path.endsWith('/renew')?{stream_token:'renewed',expires_in:60,track_id:'profile-track'}:grant();},sessionId:selected,idempotencyKey:'mock-fixed-key'});
  assert.equal(client.options.audioProfile,AUDIO_PROFILE_ID);assert.equal(client.options.enableGapReplay,true);
  assert.equal(client.options.epoch,7);assert.equal(client.options.expiresIn,60);
  assert.deepEqual(calls[0],{path:'/v1/sessions/profile-session/tracks',options:{method:'POST',body:{source_type:'mic',client_instance:'mock-client'},idempotencyKey:'mock-fixed-key'}});
  selected='later-session';await client.options.renewToken();
  assert.deepEqual(calls[1],{path:'/v1/sessions/profile-session/tracks/profile-track/renew',options:{method:'POST',body:{}}});
  assert.ok(captureSource.includes("from './shared/audio-profile.mjs'"));
});

test('web requested profile authenticates with replay and exact descriptor before queued mock PCM can send',async t=>{
  t.mock.timers.enable({apis:['setTimeout','setInterval','Date'],now:1000});
  const h=socketHarness(),client=await prepare(h.Client,{onState:value=>h.states.push(value.state)});t.after(()=>client.close());
  client.sendSamples(new Int16Array([1,2]));const connecting=client.connect(),socket=h.sockets[0];socket.open();
  assert.deepEqual(JSON.parse(socket.sent[0]),{type:'authenticate',token:'mock-stream-token',protocol:1,audio_replay:'same-lease-v1',audio_profile:AUDIO_PROFILE_ID});
  assert.equal(binaryCount(socket),0);assert.equal(client.ready,false);
  // Mock server answers the request, rather than teaching a legacy client a profile.
  const request=JSON.parse(socket.sent[0]);socket.reply({...ready(),...(request.audio_profile===AUDIO_PROFILE_ID?{audio_profile:audioProfileDescriptor()}:{})});
  await connecting;assert.equal(client.ready,true);assert.equal(binaryCount(socket),1);assert.ok(h.states.includes('connected'));
});

test('web requested-but-missing profile fails closed before queued PCM or ready timers',async t=>{
  t.mock.timers.enable({apis:['setTimeout','setInterval','Date'],now:1000});
  const h=socketHarness(),client=await prepare(h.Client,{onState:value=>h.states.push(value.state)});t.after(()=>client.close());
  client.sendSamples(new Int16Array([1,2]));const connecting=client.connect(),rejected=assert.rejects(connecting,{code:'audio_profile_mismatch'}),socket=h.sockets[0];socket.open();socket.reply(ready());await rejected;
  assert.equal(client.ready,false);assert.equal(binaryCount(socket),0);assert.equal(client.pending.length,0);
  assert.equal(client.expiryTimer,undefined);assert.equal(client.renewSchedule,undefined);assert.equal(client.heartbeat,undefined);assert.equal(client.pumpTimer,undefined);
  assert.ok(!h.states.includes('connected'));assert.equal(h.sockets.length,1);assert.equal(socket.readyState,3);
});

test('web profile mismatch never silently falls back for wrong actual integer types or extra descriptor fields',async t=>{
  t.mock.timers.enable({apis:['setTimeout','setInterval','Date'],now:1000});
  for(const profile of [{...audioProfileDescriptor(),channels:true},{...audioProfileDescriptor(),schema_version:'1'},{...audioProfileDescriptor(),device:'must-not-render'}]){
    const h=socketHarness(),client=await prepare(h.Client);const connecting=client.connect(),rejected=assert.rejects(connecting,{code:'audio_profile_mismatch'}),socket=h.sockets[0];
    socket.open();socket.reply({...ready(),audio_profile:profile});await rejected;
    assert.equal(client.ready,false);assert.equal(binaryCount(socket),0);assert.equal(h.sockets.length,1);client.close();
  }
});

class Element {
  constructor(tag='div'){this.tagName=tag.toUpperCase();this.id='';this.children=[];this.parentNode=null;this.textContent='';this.className='';this.hidden=false;this.events=new Map();this.classList={add(){}};}
  append(...nodes){for(const node of nodes){node.remove();node.parentNode=this;this.children.push(node);}}
  remove(){if(this.parentNode)this.parentNode.children=this.parentNode.children.filter(node=>node!==this);this.parentNode=null;}
  walk(){return this.children.flatMap(node=>[node,...node.walk()]);}
  addEventListener(name,fn){this.events.set(name,fn);}
  set innerHTML(_){assert.fail('No HTML injection');}
}
function appFixture(){
  const body=new Element('body'),stack=[body];
  for(const match of html.slice(html.indexOf('<body>')+6).matchAll(/<(\/?)(([a-z0-9-]+))([^>]*)>/gi)){
    const tag=match[3].toLowerCase();if(match[1]){const index=stack.findLastIndex(node=>node.tagName===tag.toUpperCase());if(index>0)stack.length=index;continue;}
    const node=new Element(tag);node.id=/\bid="([^"]+)"/.exec(match[4])?.[1]??'';stack.at(-1).append(node);if(!['input','br','hr','img','link','meta'].includes(tag))stack.push(node);
  }
  const document={body,getElementById:id=>[body,...body.walk()].find(node=>node.id===id)??null,createElement:tag=>new Element(tag)};
  const activity=[];class Empty{};
  const context=vm.createContext({document,location:{pathname:'/',origin:'https://mock.invalid',hash:''},history:{replaceState(){}},
    createApiClient:()=>()=>{activity.push('api');assert.fail('No API activity from static disclosure');},ManagementClient:Empty,CreationOperation:Empty,SessionEventFeed:Empty,
    crypto:{randomUUID:()=> 'mock-instance'},window:{addEventListener(){}},URLSearchParams,
    navigator:{mediaDevices:{getUserMedia(){activity.push('capture');assert.fail('No capture');}}},
    setTimeout(){activity.push('timer');assert.fail('No timer');},setInterval(){activity.push('timer');assert.fail('No timer');}});
  const code=appSource.replace(/^import .*;\r?\n/gm,'').replace('void (state.viewer ? bootViewer() : bootOwner()).catch(report);','');
  vm.runInContext(code+'\nglobalThis.profileFixture={state,mountCaptureProcessingLabel,bootViewer};',context);
  return {document,activity,app:context.profileFixture,$:id=>document.getElementById(id)};
}

test('web local processing label is readonly fixed source-only copy visible without capture activity',()=>{
  const h=appFixture();h.app.mountCaptureProcessingLabel();h.app.mountCaptureProcessingLabel();
  const label=h.$('capture-processing-summary');assert.equal(label.tagName,'P');assert.equal(label.parentNode,h.$('mic-permission-card'));
  assert.equal(h.document.body.walk().filter(node=>node.id==='capture-processing-summary').length,1);
  for(const phrase of [AUDIO_PROFILE_ID,'16000 Hz','PCM16LE','声道算术平均','加权面积重采样','browser-weighted-area-v1','无校准抗混叠保证','请求 AEC/NS','禁用 AGC','实际应用未验证','无应用语音检测','不证明硬件采样率','识别就绪或音质'])assert.ok(label.textContent.includes(phrase),phrase);
  assert.deepEqual(h.activity,[]);assert.equal(label.events.size,0);assert.equal(h.app.state.controller,null);assert.equal(h.app.state.diagnostics,null);
  assert.match(appSource,/function bindOwner\(\) \{\s*mountCaptureProcessingLabel\(\)/);
});

test('web viewer removes owner capture disclosure and cannot mount it or cause microphone/network activity',async()=>{
  const h=appFixture();h.app.mountCaptureProcessingLabel();h.app.state.viewer=true;await h.app.bootViewer();h.app.mountCaptureProcessingLabel();
  assert.equal(h.$('owner-workspace'),null);assert.equal(h.$('capture-processing-summary'),null);assert.deepEqual(h.activity,[]);
});

test('web fixed label cannot read report/identity metadata or introduce settings, persistence, timers, or shared app imports',()=>{
  const h=appFixture();for(const key of ['diagnostics','user','session'])Object.defineProperty(h.app.state,key,{get(){assert.fail('Disclosure read private '+key);}});
  h.app.mountCaptureProcessingLabel();assert.deepEqual(h.activity,[]);
  const local=appSource.slice(appSource.indexOf('// Fixed local source disclosure only;'),appSource.indexOf('function bindOwner()'));
  assert.doesNotMatch(local,/fetch|WebSocket|localStorage|sessionStorage|indexedDB|setTimeout|setInterval|console\.|\.value|onDiagnostics|audio_profile|state\.(user|session|diagnostics)/);
  assert.doesNotMatch(appSource,/^import .*audio-profile/m);assert.doesNotMatch(local,/createElement\('(input|button|select|textarea)'\)/);
});
