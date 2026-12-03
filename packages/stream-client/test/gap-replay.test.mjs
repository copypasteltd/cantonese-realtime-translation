import test from 'node:test';
import assert from 'node:assert/strict';
import {AudioStreamClient} from '../src/stream-client.mjs';
import {decodeAudioFrame,encodeAudioFrame} from '../../protocol/src/protocol.mjs';

// Application-frame omission fixtures only: no real sockets, devices, services or audio SDKs.
const CAP={protocol:'same-lease-v1',max_frames:100,max_samples:32000,timeout_ms:2000,max_attempts:3};
const SCOPE={track_id:'track-fixture',epoch:7,lease_generation:9};
const request=(overrides={})=>({type:'audio.replay_request',...SCOPE,repair_id:'repair-1',expected_seq:'0',expected_pts:'0',observed_seq:'1',observed_pts:'320',credit_ms:2000,max_frames:100,max_samples:32000,timeout_ms:2000,attempt:1,...overrides});
const complete=(overrides={})=>({type:'audio.replay_complete',...SCOPE,repair_id:'repair-1',next_seq:'3',accepted_pts_end:'960',...overrides});
const binary=socket=>socket.sent.filter(value=>value instanceof ArrayBuffer);
const controls=socket=>socket.sent.filter(value=>typeof value==='string').map(JSON.parse);
const ack=(socket,seq,credit=2000)=>socket.emit({type:'audio.ack',epoch:7,highest_contiguous_seq:String(seq),credit_ms:credit});
const send=(client,count,size=320)=>{for(let i=0;i<count;i++)client.sendSamples(Int16Array.from({length:size},(_,j)=>(i*101+j*37)%65536-32768));};

class FakeClock {
  constructor(t){
    this.now=0;this.serial=0;this.jobs=new Map();this.created=[];
    const add=(kind,fn,delay=0)=>{
      const id=++this.serial,ms=Math.max(1,Number(delay)||0);
      this.jobs.set(id,{fn,at:this.now+ms,interval:kind==='interval'?ms:0});this.created.push({id,kind,delay:ms});return id;
    };
    t.mock.method(globalThis,'setTimeout',(fn,ms)=>add('timeout',fn,ms));
    t.mock.method(globalThis,'setInterval',(fn,ms)=>add('interval',fn,ms));
    t.mock.method(globalThis,'clearTimeout',id=>this.jobs.delete(id));
    t.mock.method(globalThis,'clearInterval',id=>this.jobs.delete(id));
    t.mock.method(Date,'now',()=>1700000000000+this.now);
    t.mock.method(globalThis.performance,'now',()=>this.now);
  }
  tick(ms){
    const target=this.now+ms;let calls=0;
    while(true){
      const next=[...this.jobs].filter(([,job])=>job.at<=target).sort((a,b)=>a[1].at-b[1].at||a[0]-b[0])[0];
      if(!next)break;
      assert(++calls<20000,'fake timer work is bounded');
      const [id,job]=next;this.now=job.at;
      if(job.interval)job.at+=job.interval;else this.jobs.delete(id);
      job.fn();
    }
    this.now=target;
  }
}
function environment(t){
  const clock=new FakeClock(t),clients=[],instances=[];
  class FakeSocket {
    constructor(url){this.url=url;this.sent=[];this.readyState=0;this.bufferedAmount=0;instances.push(this);}
    open(){this.readyState=1;this.onopen?.();}
    send(value){assert.equal(this.readyState,1);this.sent.push(value);}
    emit(event){this.onmessage?.({data:JSON.stringify(event)});}
    close(code=1000){assert(code===1000||code>=3000&&code<=4999);this.closeCode=code;this.readyState=3;this.onclose?.();}
    disconnect(){this.readyState=3;this.onclose?.();}
  }
  t.after(()=>clients.forEach(client=>client.close()));
  const start=({capability=CAP,ready={},clientOptions={},deferReady=false}={})=>{
    const errors=[],states=[];
    const client=new AudioStreamClient({url:'ws://localhost:18930/v1/streams',token:'fixture-secret',epoch:7,enableGapReplay:true,WebSocketClass:FakeSocket,onError:error=>errors.push(error),onState:value=>states.push(value),...clientOptions});
    clients.push(client);const connected=client.connect(),socket=client.socket;socket.open();
    if(!deferReady)socket.emit({type:'stream.ready',...SCOPE,sample_rate:16000,credit_ms:2000,expires_in:300,next_seq:'0',accepted_pts_end:'0',...(capability===null?{}:{audio_replay:capability}),...ready});
    return {client,socket,connected,errors,states};
  };
  const open=async options=>{const rig=start(options);await rig.connected;return rig;};
  return {clock,start,open,instances};
}
function failed(rig,code){
  assert.equal(rig.client.failure?.code,code);assert.equal(rig.errors.length,1);
  assert.equal(rig.socket.closeCode,4000);assert.equal(rig.client.repair,null);assert.equal(rig.client.totalBufferedSamples,0);
  assert(!controls(rig.socket).some(value=>value.type==='end'));
}

test('default option preserves exact legacy authenticate and ordinary ACK/end behavior',async t=>{
  const env=environment(t);
  for(const enableGapReplay of [undefined,false,1,'true']){
    const r=await env.open({capability:null,clientOptions:{enableGapReplay}});
    assert.deepEqual(controls(r.socket)[0],{type:'authenticate',token:'fixture-secret',protocol:1});
    assert.equal(r.client.replayNegotiated,false);send(r.client,1);const ended=r.client.end();
    ack(r.socket,0);assert.deepEqual(controls(r.socket).at(-1),{type:'end'});r.socket.emit({type:'stream.ended'});await ended;r.client.close();
  }
});

test('opt-in negotiation binds exact frozen limits and positive safe ready lease metadata',async t=>{
  const env=environment(t),r=await env.open();
  assert.deepEqual(controls(r.socket)[0],{type:'authenticate',token:'fixture-secret',protocol:1,audio_replay:'same-lease-v1'});
  assert.equal(r.client.replayNegotiated,true);assert.equal(r.client.leaseGeneration,9);assert.equal(r.client.token,null);
  for(const capability of [{...CAP,max_frames:99},{...CAP,timeout_ms:'2000'},{...CAP,extra:true},null,'same-lease-v1']){
    if(capability===null)continue;
    const bad=env.start({capability});await assert.rejects(bad.connected,{code:'audio_replay_invalid'});failed(bad,'audio_replay_invalid');
  }
  for(const lease_generation of [0,-1,true,'9',1.5,Number.MAX_SAFE_INTEGER+1]){
    const bad=env.start({ready:{lease_generation}});await assert.rejects(bad.connected,{code:'audio_replay_scope'});failed(bad,'audio_replay_scope');
  }
  for(const ready of [{next_seq:'1'},{accepted_pts_end:'1'}]){
    const bad=env.start({ready});await assert.rejects(bad.connected);assert.equal(bad.client.replayNegotiated,false);
  }
});

test('a replay request without positive ready negotiation fails immediately and cannot resume',async t=>{
  const env=environment(t);
  const pre=env.start({deferReady:true});pre.socket.emit(request());await assert.rejects(pre.connected,{code:'audio_replay_not_negotiated'});failed(pre,'audio_replay_not_negotiated');
  for(const options of [{capability:null},{clientOptions:{enableGapReplay:false}}]){
    const r=await env.open(options);send(r.client,2);r.socket.emit(request());failed(r,'audio_replay_not_negotiated');
    await assert.rejects(r.client.connect(),/reused/);
  }
});

test('replay begins with frozen target then resends byte-identical original buffer objects only',async t=>{
  const env=environment(t),r=await env.open();send(r.client,3);
  const originals=binary(r.socket).slice(),bytes=originals.map(buffer=>Buffer.from(buffer).toString('hex'));
  const before={seq:r.client.seq,pts:r.client.pts,highestSent:r.client.highestSent,total:r.client.totalBufferedSamples,count:r.client.unacked.size};
  const at=r.socket.sent.length;r.socket.emit(request());
  assert.deepEqual(JSON.parse(r.socket.sent[at]),{type:'audio.replay_begin',repair_id:'repair-1',through_seq:'2',through_pts_end:'960'});
  assert.equal(binary(r.socket).length,6);
  for(let i=0;i<3;i++){
    assert.equal(binary(r.socket)[i+3],originals[i]);assert.equal(Buffer.from(binary(r.socket)[i+3]).toString('hex'),bytes[i]);
    assert.equal(decodeAudioFrame(binary(r.socket)[i+3]).seq,BigInt(i));
  }
  assert.deepEqual({seq:r.client.seq,pts:r.client.pts,highestSent:r.client.highestSent,total:r.client.totalBufferedSamples,count:r.client.unacked.size},before);
  ack(r.socket,2);r.socket.emit(complete());assert.equal(r.client.repair,null);assert.equal(env.instances.length,1);
  assert.equal(controls(r.socket).filter(x=>x.type==='authenticate').length,1);
});

test('ordinary pending pump pauses and highestSent/endPTS target stays frozen until complete',async t=>{
  const env=environment(t),r=await env.open({ready:{credit_ms:40}});send(r.client,3);
  assert.equal(binary(r.socket).length,2);assert.equal(r.client.pending.length,1);
  r.socket.emit(request({credit_ms:40}));send(r.client,1);
  assert.equal(binary(r.socket).length,4);assert.equal(r.client.pending.length,2);
  assert.equal(r.client.repair.throughSeq,1n);assert.equal(r.client.repair.throughPtsEnd,640n);
  ack(r.socket,1,40);env.clock.tick(100);assert.equal(binary(r.socket).length,4);
  r.socket.emit(complete({next_seq:'2',accepted_pts_end:'640'}));
  assert.deepEqual(binary(r.socket).slice(-2).map(x=>[decodeAudioFrame(x).seq,decodeAudioFrame(x).ptsSamples]),[[2n,640n],[3n,960n]]);
  assert.equal(r.client.pending.length,0);assert.equal(r.client.highestSent,3n);
});

test('repair credit subtracts only actually resent entries beyond watermark and avoids full-cache deadlock',async t=>{
  const env=environment(t),r=await env.open();send(r.client,10,3200);
  assert.equal(r.client.unacked.size,10);assert.equal(r.client.credit,0);
  r.socket.emit(request({observed_pts:'3200',credit_ms:200}));assert.equal(binary(r.socket).length,11);
  for(let i=0;i<3;i++)r.socket.emit({type:'flow.credit',highest_contiguous_seq:'-1',credit_ms:200});
  assert.equal(binary(r.socket).length,11);assert.equal(r.client.credit,0);
  for(let i=0;i<10;i++){
    ack(r.socket,i,200);assert.equal(binary(r.socket).length,Math.min(20,12+i));
  }
  assert.equal(r.client.unacked.size,0);assert.equal(r.client.totalBufferedSamples,0);
  r.socket.emit(complete({next_seq:'10',accepted_pts_end:'32000'}));assert.equal(r.client.failure,null);
});

test('existing bounded pump timer resumes replay after bufferedAmount clears without new polling timers',async t=>{
  const env=environment(t),r=await env.open();send(r.client,3);r.socket.bufferedAmount=131073;
  const before=env.clock.created.length;r.socket.emit(request({credit_ms:60}));
  assert.equal(binary(r.socket).length,3);assert.equal(env.clock.created.length,before+1);
  assert.deepEqual(env.clock.created.at(-1),{id:r.client.repairTimer,kind:'timeout',delay:2000});
  env.clock.tick(100);assert.equal(binary(r.socket).length,3);r.socket.bufferedAmount=0;env.clock.tick(50);
  assert.equal(binary(r.socket).length,6);assert.equal(env.clock.created.length,before+1);
  ack(r.socket,2);r.socket.emit(complete());assert.equal(r.client.repairTimer,null);env.clock.tick(2000);assert.equal(r.client.failure,null);
});

test('end requested before or during repair waits for exact completion even after target ACK',async t=>{
  const env=environment(t);
  for(const before of [true,false]){
    const r=await env.open();send(r.client,3);let ending;if(before)ending=r.client.end();
    r.socket.emit(request());if(!before)ending=r.client.end();ack(r.socket,2);
    assert.equal(r.client.totalBufferedSamples,0);assert.equal(r.client.endSent,undefined);
    r.socket.emit(complete());assert.deepEqual(controls(r.socket).at(-1),{type:'end'});
    r.socket.emit({type:'stream.ended'});await ending;assert.equal(r.client.ended,true);r.client.close();
  }
});

test('standard duplicate and stale ACK frees cache exactly once while repair stays active',async t=>{
  const env=environment(t),r=await env.open();send(r.client,3);r.socket.emit(request({credit_ms:20}));
  ack(r.socket,0,20);assert.equal(r.client.totalBufferedSamples,640);assert.equal(binary(r.socket).length,5);
  ack(r.socket,0,20);assert.equal(r.client.totalBufferedSamples,640);assert.equal(binary(r.socket).length,5);
  ack(r.socket,1,20);assert.equal(r.client.totalBufferedSamples,320);assert.equal(binary(r.socket).length,6);
  ack(r.socket,0,2000);assert.equal(r.client.totalBufferedSamples,320);assert.equal(r.client.credit,0);
  ack(r.socket,2);ack(r.socket,2);assert.equal(r.client.totalBufferedSamples,0);assert(r.client.repair);
  r.socket.emit(complete());ack(r.socket,2);assert.equal(r.client.totalBufferedSamples,0);assert.equal(r.client.failure,null);
});

test('request exact-field whitelist rejects every missing field and any unrecognized field',async t=>{
  const env=environment(t);
  const invalid=[];
  for(const key of Object.keys(request()).filter(key=>key!=='type')){const event=request();delete event[key];invalid.push(event);}
  for(const key of ['next_seq','protocol','constructor','__proto__'])invalid.push({...request(),[key]:'extra'});
  for(const event of invalid){const r=await env.open();send(r.client,3);r.socket.emit(event);failed(r,'audio_replay_invalid');assert.equal(binary(r.socket).length,3);}
});

test('all request seq/PTS values require canonical unsigned uint64 strings including absolute end',async t=>{
  const env=environment(t);
  const invalid=[0,1,true,null,'','01','+1','-1','1.0',' 1','1 ','1\n','1\r','1\t','1e0','١','１','18446744073709551616'];
  for(const key of ['expected_seq','expected_pts','observed_seq','observed_pts'])for(const value of invalid){
    const r=await env.open();send(r.client,3);r.socket.emit(request({[key]:value}));failed(r,'audio_replay_invalid');
  }
});

test('request track epoch and lease generation must exactly match actual safe-integer ready scope',async t=>{
  const env=environment(t);
  for(const patch of [{track_id:'foreign'},{track_id:9},{epoch:'7'},{epoch:true},{epoch:7.5},{epoch:8},{epoch:Number.MAX_SAFE_INTEGER+1},{lease_generation:10},{lease_generation:0},{lease_generation:true},{lease_generation:'9'},{lease_generation:9.5},{lease_generation:Number.MAX_SAFE_INTEGER+1}]){
    const r=await env.open();send(r.client,3);r.socket.emit(request(patch));failed(r,'audio_replay_scope');
  }
});

test('repair IDs reject non-safe ASCII/newlines, repeated IDs and a second active episode',async t=>{
  const env=environment(t);
  for(const repair_id of ['',true,1,'x\n','x\r','x\u2028','粤语','id.dot','id:colon','x'.repeat(129)]){
    const r=await env.open();send(r.client,3);r.socket.emit(request({repair_id}));failed(r,'audio_replay_invalid');
  }
  const longest=await env.open();send(longest.client,3);longest.socket.emit(request({repair_id:'x'.repeat(128)}));assert.equal(longest.client.failure,null);longest.client.close();
  const repeated=await env.open();send(repeated.client,3);repeated.socket.emit(request());ack(repeated.socket,2);repeated.socket.emit(complete());send(repeated.client,2);
  repeated.socket.emit(request({expected_seq:'3',expected_pts:'960',observed_seq:'4',observed_pts:'1280',attempt:2}));failed(repeated,'audio_replay_invalid');
  const active=await env.open();send(active.client,3);active.socket.emit(request({credit_ms:0}));active.socket.emit(request({repair_id:'repair-2',attempt:2}));failed(active,'audio_replay_invalid');
});

test('attempts are exact previous+1 and the connection lifetime budget never exceeds three',async t=>{
  const env=environment(t);
  for(const attempt of [true,'1',0,2,4,1.5]){const r=await env.open();send(r.client,3);r.socket.emit(request({attempt}));failed(r,'audio_replay_budget');}
  const r=await env.open();
  for(let attempt=1;attempt<=3;attempt++){
    const start=(attempt-1)*2;send(r.client,2);r.socket.emit(request({repair_id:'repair-'+attempt,attempt,expected_seq:String(start),expected_pts:String(start*320),observed_seq:String(start+1),observed_pts:String((start+1)*320)}));
    ack(r.socket,start+1);r.socket.emit(complete({repair_id:'repair-'+attempt,next_seq:String(start+2),accepted_pts_end:String((start+2)*320)}));
    assert.equal(r.client.replayAttempts,attempt);assert.equal(r.client.repairIds.size,attempt);
  }
  send(r.client,2);r.socket.emit(request({repair_id:'repair-4',attempt:4,expected_seq:'6',expected_pts:'1920',observed_seq:'7',observed_pts:'2240'}));failed(r,'audio_replay_budget');
});

test('missing or mismatched original cache entries fail closed instead of fabricating frames',async t=>{
  const env=environment(t);
  const alter=[c=>c.unacked.delete(0n),c=>c.unacked.delete(1n),c=>c.unacked.delete(2n),c=>c.unacked.get(1n).pts++,c=>c.unacked.get(1n).samples=0,c=>c.unacked.get(1n).buffer=new ArrayBuffer(1),c=>new DataView(c.unacked.get(1n).buffer).setUint32(8,8),c=>new DataView(c.unacked.get(1n).buffer).setBigUint64(12,3n)];
  for(const change of alter){const r=await env.open();send(r.client,3);change(r.client);r.socket.emit(request());failed(r,'audio_replay_cache_missing');assert.equal(binary(r.socket).length,3);}
});

test('request media/credit bounds enforce contiguous PTS and exact 100 frame/32000 sample ceilings',async t=>{
  const env=environment(t);
  for(const patch of [{observed_seq:'0'},{observed_seq:'3'},{observed_pts:'0'},{observed_pts:'321'},{max_frames:99},{max_samples:31999},{timeout_ms:1999},{credit_ms:'20'},{credit_ms:true},{credit_ms:-1},{credit_ms:2001},{credit_ms:0.5}]){
    const r=await env.open();send(r.client,3);r.socket.emit(request(patch));failed(r,'audio_replay_invalid');
  }
  const acked=await env.open();send(acked.client,3);ack(acked.socket,0);acked.socket.emit(request());failed(acked,'audio_replay_invalid');
  const pts=await env.open();send(pts.client,3);pts.socket.emit(request({expected_pts:'1'}));failed(pts,'audio_replay_cache_missing');
  const exact=await env.open();send(exact.client,100);exact.socket.emit(request({observed_seq:'99',observed_pts:'31680'}));assert.equal(binary(exact.socket).length,200);assert.equal(exact.client.repair.throughPtsEnd,32000n);exact.client.close();
  const count=await env.open();send(count.client,101,1);count.socket.emit(request({observed_pts:'1'}));failed(count,'audio_replay_budget');
  const distance=await env.open();send(distance.client,101,1);distance.socket.emit(request({observed_seq:'100',observed_pts:'100'}));failed(distance,'audio_replay_invalid');
  const samples=await env.open();send(samples.client,11,2909);const last=samples.client.unacked.get(10n);last.samples=2911;last.buffer=encodeAudioFrame({epoch:7,seq:10n,ptsSamples:last.pts,samples:new Int16Array(2911)});
  samples.socket.emit(request({observed_pts:'2909'}));failed(samples,'audio_replay_budget');
});

test('repair deadline is fixed at two seconds and reauthentication cannot reset timer or budget',async t=>{
  const env=environment(t),r=await env.open({clientOptions:{renewToken:async()=>({stream_token:'renew-fixture',track_id:SCOPE.track_id,expires_in:300})}});
  send(r.client,3);r.socket.emit(request({credit_ms:0}));const deadline=r.client.repair.deadline,timer=r.client.repairTimer;
  env.clock.tick(1000);await r.client.renew();r.socket.emit({type:'stream.reauthenticated',track_id:SCOPE.track_id,expires_in:300});
  assert.equal(r.client.repair.deadline,deadline);assert.equal(r.client.repairTimer,timer);assert.equal(r.client.replayAttempts,1);
  env.clock.tick(999);assert.equal(r.client.failure,null);env.clock.tick(1);failed(r,'audio_replay_timeout');
  assert.equal(env.instances.length,1);assert.equal(env.clock.jobs.size,0);assert.equal(controls(r.socket).filter(x=>x.type==='authenticate').length,1);
});

test('grant TTL expiry during repair still stops capture while end is draining; expired requests fail',async t=>{
  const env=environment(t),r=await env.open({ready:{expires_in:1}});send(r.client,3);r.socket.emit(request({credit_ms:0}));
  const ending=r.client.end(),rejected=assert.rejects(ending,{code:'audio_replay_timeout'});env.clock.tick(1000);await rejected;failed(r,'audio_replay_timeout');
  const overdue=await env.open({ready:{expires_in:1}});send(overdue.client,3);env.clock.now+=1000;
  overdue.socket.emit(request());failed(overdue,'audio_replay_timeout');
});

test('explicit close, remote close and failure clear repair and all timers without any replay afterward',async t=>{
  const env=environment(t);
  for(const stop of [r=>r.client.close(),r=>r.socket.disconnect(),r=>r.socket.emit({type:'error',code:'fixture_denied'})]){
    const r=await env.open();send(r.client,3);r.socket.emit(request({credit_ms:0}));const sent=r.socket.sent.length;stop(r);
    assert.equal(r.client.repair,null);assert.equal(r.client.repairTimer,null);assert.equal(env.clock.jobs.size,0);
    const errors=r.errors.length;env.clock.tick(300000);assert.equal(r.socket.sent.length,sent);assert.equal(r.errors.length,errors);
  }
});

test('complete requires exact fields/scope/ID/target, canonical counters and normal ACK through target',async t=>{
  const env=environment(t);
  const invalid=[{event:complete(),code:'audio_replay_incomplete',noAck:true},
    ...[{repair_id:'foreign'},{next_seq:'2'},{accepted_pts_end:'959'}].map(patch=>({event:complete(patch),code:'audio_replay_incomplete'})),
    ...[{track_id:'foreign'},{epoch:'7'},{lease_generation:'9'},{lease_generation:10}].map(patch=>({event:complete(patch),code:'audio_replay_scope'})),
    ...[{next_seq:3},{next_seq:'03'},{next_seq:'3\n'},{accepted_pts_end:'960\r'},{extra:true}].map(patch=>({event:complete(patch),code:'audio_replay_invalid'}))];
  for(const key of Object.keys(complete()).filter(key=>key!=='type')){const event=complete();delete event[key];invalid.push({event,code:'audio_replay_invalid'});}
  for(const {event,code,noAck} of invalid){const r=await env.open();send(r.client,3);r.socket.emit(request());if(!noAck)ack(r.socket,2);r.socket.emit(event);failed(r,code);}
  const idle=await env.open();idle.socket.emit(complete());failed(idle,'audio_replay_incomplete');
  const duplicate=await env.open();send(duplicate.client,3);duplicate.socket.emit(request());ack(duplicate.socket,2);duplicate.socket.emit(complete());duplicate.socket.emit(complete());failed(duplicate,'audio_replay_incomplete');
});
