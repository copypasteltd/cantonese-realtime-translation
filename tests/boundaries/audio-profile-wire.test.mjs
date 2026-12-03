/** Shared JS auth -> Python manager/mock WebSocket -> JS ready; no socket, browser or capture. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {AudioStreamClient} from '../../packages/stream-client/src/stream-client.mjs';
import {AUDIO_PROFILE_ID,audioProfileDescriptor,validateReadyAudioProfile} from '../../packages/audio/src/audio-profile.mjs';
const root=fileURLToPath(new URL('../../',import.meta.url));
const python=process.env.CANTO_PYTHON||path.join(root,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
const TOKEN='fixture-profile-stream-secret-0000000000';
class Socket{
 constructor(){this.sent=[];this.readyState=0;this.bufferedAmount=0;}
 send(value){assert.equal(this.readyState,1);this.sent.push(value);}
 open(){this.readyState=1;this.onopen();}
 emit(value){this.onmessage({data:JSON.stringify(value)});}
 close(){this.readyState=3;this.onclose?.();}
}
function rig(options={}){
 const states=[],errors=[];
 const client=new AudioStreamClient({url:'ws://127.0.0.1:18930/v1/streams',token:TOKEN,epoch:3,WebSocketClass:Socket,onState:value=>states.push(value),onError:error=>errors.push(error),...options});
 client.sendSamples(new Int16Array(320));const connected=client.connect();client.socket.open();
 return{client,socket:client.socket,connected,states,errors,auth:JSON.parse(client.socket.sent[0])};
}

test('actual JS legacy/profile/replay/both authentications survive real server ready and only then release queued PCM',async t=>{
 const cases=[{}, {audioProfile:AUDIO_PROFILE_ID}, {enableGapReplay:true}, {enableGapReplay:true,audioProfile:AUDIO_PROFILE_ID}].map(rig);
 t.after(()=>cases.forEach(r=>r.client.close()));
 for(const r of cases){assert.equal(r.client.ready,false);assert.equal(r.socket.sent.filter(x=>x instanceof ArrayBuffer).length,0);}
 const bytes=execFileSync(python,['-X','utf8','-B','tests/boundaries/audio_profile_wire_fixture.py'],{cwd:root,input:JSON.stringify(cases.map(r=>r.auth)),encoding:'utf8',timeout:30000,maxBuffer:262144,stdio:['pipe','pipe','pipe']});
 const results=JSON.parse(bytes);assert.equal(results.length,4);
 for(let index=0;index<cases.length;index++){
  const r=cases[index],result=results[index],profile=index%2===1;
  assert.deepEqual(validateReadyAudioProfile(result.ready,profile?AUDIO_PROFILE_ID:null),profile?audioProfileDescriptor():null);
  assert.equal(Object.hasOwn(result.ready,'audio_profile'),profile);assert.equal(Object.hasOwn(result.ready,'audio_replay'),index>=2);
  assert.equal(result.ready.max_batch_ms,100);assert.equal(result.provider_opens,0);assert.equal(result.provider_feeds,0);assert.equal(result.frames,0);assert.equal(result.unique_samples,0);
  r.socket.emit(result.ready);await r.connected;assert.equal(r.client.ready,true);assert.equal(r.socket.sent.filter(x=>x instanceof ArrayBuffer).length,1);
  assert.equal(r.client.replayNegotiated,index>=2);assert.equal(r.errors.length,0);
  assert.equal(r.states.filter(x=>x.state==='connected').length,1);assert.equal(result.events.at(-1).type,'stream.ended');
  r.client.close();
 }
});

test('a requested malformed descriptor never falls back to legacy or unlocks queued PCM, ready, TTL or replay',async t=>{
 const changes=[value=>delete value.audio_profile,value=>value.audio_profile.channels=true,value=>value.audio_profile.max_frame_samples='3200',value=>value.audio_profile.sample_rate=48000,value=>value.audio_profile.device_id='must_not_be_a_profile',value=>value.audio_profile.id+='\n',value=>value.audio_profile.scope='capture_verified'];
 for(const change of changes){
  const r=rig({audioProfile:AUDIO_PROFILE_ID,enableGapReplay:true});t.after(()=>r.client.close());
  const rejected=assert.rejects(r.connected,{code:'audio_profile_mismatch'});
  const ready={type:'stream.ready',track_id:'tr',epoch:3,lease_generation:1,sample_rate:16000,credit_ms:2000,max_batch_ms:100,next_seq:'0',accepted_pts_end:'0',expires_in:300,audio_profile:audioProfileDescriptor()};
  change(ready);r.socket.emit(ready);await rejected;
  assert.equal(r.client.ready,false);assert.equal(r.client.trackId,undefined);assert.equal(r.client.replayNegotiated,false);assert.equal(r.client.pending.length,0);assert.equal(r.socket.sent.filter(x=>x instanceof ArrayBuffer).length,0);
  assert.equal(r.client.heartbeat,undefined);assert.equal(r.client.expiryTimer,undefined);assert.equal(r.client.pumpTimer,undefined);
  assert.equal(r.errors.length,1);assert.equal(r.states.some(x=>x.state==='connected'),false);r.client.close();
 }
});
