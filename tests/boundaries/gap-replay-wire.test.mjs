/** Real JS cache -> Python replay gate/SQL -> real JS ACKs, entirely synthetic/no sockets. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {AudioStreamClient} from '../../packages/stream-client/src/stream-client.mjs';
const root=fileURLToPath(new URL('../../',import.meta.url)),python=process.env.CANTO_PYTHON||path.join(root,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
const fixture=value=>JSON.parse(execFileSync(python,['-X','utf8','-B','tests/boundaries/gap_replay_wire_fixture.py'],{cwd:root,encoding:'utf8',input:JSON.stringify(value),timeout:20000,maxBuffer:262144,stdio:['pipe','pipe','pipe']}));
class Socket{
 static instance;
 constructor(){Socket.instance=this;this.readyState=0;this.bufferedAmount=0;this.sent=[];}
 send(value){this.sent.push(typeof value==='string'?value:value.slice(0));}
 close(){this.readyState=3;}
 receive(value){this.onmessage({data:JSON.stringify(value)});}
}
const ready=()=>({type:'stream.ready',track_id:'tr',epoch:3,lease_generation:1,sample_rate:16000,credit_ms:2000,next_seq:'0',accepted_pts_end:'0',expires_in:300,audio_replay:{protocol:'same-lease-v1',max_frames:100,max_samples:32000,timeout_ms:2000,max_attempts:3}});
const b64=value=>Buffer.from(value).toString('base64');
// Child-process startup is not simulated network time. Only explicit ticks advance protocol time.
function fixtureClock(t){
 let now=0,serial=0;const jobs=new Map();
 const add=(fn,ms,interval=false)=>{const id=++serial;const delay=Math.max(1,Number(ms)||0);jobs.set(id,{fn,at:now+delay,interval:interval?delay:0});return id;};
 t.mock.method(globalThis,'setTimeout',(fn,ms)=>add(fn,ms));t.mock.method(globalThis,'setInterval',(fn,ms)=>add(fn,ms,true));
 t.mock.method(globalThis,'clearTimeout',id=>jobs.delete(id));t.mock.method(globalThis,'clearInterval',id=>jobs.delete(id));
 t.mock.method(Date,'now',()=>1700000000000+now);t.mock.method(globalThis.performance,'now',()=>now);
 return {jobs,tick(ms){const end=now+ms;let calls=0;while(true){const item=[...jobs].filter(([,job])=>job.at<=end).sort((a,b)=>a[1].at-b[1].at||a[0]-b[0])[0];if(!item)break;assert(++calls<20000);const[id,job]=item;now=job.at;if(job.interval)job.at+=job.interval;else jobs.delete(id);job.fn();}now=end;}};
}

test('server-generated repair request replays actual original JS bytes and server ACK/complete resumes without duplicate usage',async t=>{
 const clock=fixtureClock(t);
 const errors=[],client=new AudioStreamClient({url:'wss://fixture.test/v1/streams',token:'fixture-not-real',epoch:3,enableGapReplay:true,WebSocketClass:Socket,onError:error=>errors.push(error)});t.after(()=>client.close());
 const pending=client.connect(),socket=Socket.instance;socket.readyState=1;socket.onopen();socket.receive(ready());await pending;
 for(const value of [4,5,6])client.sendSamples(new Int16Array(320).fill(value));
 const initial=socket.sent.filter(value=>value instanceof ArrayBuffer).map(b64);assert.equal(initial.length,3);
 socket.receive({type:'audio.ack',highest_contiguous_seq:'0',accepted_pts_end:'320',epoch:3,credit_ms:2000,durability:'volatile-realtime-buffer',duplicate:false});
 const offered=fixture({initial});assert.equal(offered.usage,320);const before=socket.sent.length;
 socket.receive(offered.request);assert.equal(errors.length,0);
 assert.equal(client.repair.deadline,2000);clock.tick(1);assert.equal(globalThis.performance.now(),1);
 const messages=socket.sent.slice(before),begin=JSON.parse(messages.find(value=>typeof value==='string')),replayed=messages.filter(value=>value instanceof ArrayBuffer).map(b64);
 assert.deepEqual(begin,{type:'audio.replay_begin',repair_id:offered.request.repair_id,through_seq:'2',through_pts_end:'960'});
 assert.deepEqual(replayed,initial.slice(1));assert.equal(client.seq,3n);assert.equal(client.pts,960n);assert.equal(client.highestSent,2n);
 const accepted=fixture({initial,begin,replayed,duplicate:true});assert.equal(accepted.usage,960);assert.equal(accepted.queue_count,3);assert.equal(accepted.same_handle,true);assert.equal(accepted.generation,1);
 assert.deepEqual(accepted.frames.map(row=>[row.seq,row.pts,row.samples]),[['0','0',320],['1','320',320],['2','640',320]]);
 assert.equal(accepted.events.at(-1).type,'audio.replay_complete');for(const event of accepted.events)socket.receive(event);
 assert.equal(client.repair,null);assert.equal(client.highestAck,2n);assert.equal(client.totalBufferedSamples,0);assert.equal(client.unacked.size,0);assert.equal(errors.length,0);
 client.sendSamples(new Int16Array(320).fill(7));assert.equal(client.highestSent,3n);assert.equal(client.pts,1280n);
 client.close();assert.equal(clock.jobs.size,0);
});

test('cross-language request with old lease or missing local cached range fails without inventing replay frames',async t=>{
 fixtureClock(t);
 for(const mutate of [value=>value.lease_generation=2,value=>value.expected_seq='1\n']){
  const errors=[],client=new AudioStreamClient({url:'wss://fixture.test/v1/streams',token:'fixture',epoch:3,enableGapReplay:true,WebSocketClass:Socket,onError:e=>errors.push(e)});t.after(()=>client.close());const connected=client.connect(),socket=Socket.instance;socket.readyState=1;socket.onopen();socket.receive(ready());await connected;
  for(const value of [4,5,6])client.sendSamples(new Int16Array(320).fill(value));const initial=socket.sent.filter(v=>v instanceof ArrayBuffer).map(b64);const request=fixture({initial}).request;const sent=socket.sent.length;mutate(request);socket.receive(request);
  assert.equal(errors.length,1);assert.ok(errors[0].code.startsWith('audio_replay_'));assert.equal(socket.sent.length,sent);assert.equal(client.totalBufferedSamples,0);
 }
});
