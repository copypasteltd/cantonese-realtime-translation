import test from 'node:test';import assert from 'node:assert/strict';import {AudioStreamClient} from '../src/stream-client.mjs';
class MockSocket {
 static auto=true;constructor(){this.sent=[];this.readyState=0;this.bufferedAmount=0;queueMicrotask(()=>{if(this.readyState!==0)return;this.readyState=1;this.onopen?.();});}
 send(data){this.sent.push(data);if(typeof data==='string'){const v=JSON.parse(data);if(v.type==='authenticate'&&MockSocket.auto)queueMicrotask(()=>this.emit({type:'stream.ready',track_id:'t',epoch:1,sample_rate:16000,credit_ms:2000,expires_in:300,next_seq:'0',accepted_pts_end:'0'}));if(v.type==='reauthenticate')queueMicrotask(()=>this.emit({type:'stream.reauthenticated',track_id:'t',expires_in:300}));}}
 emit(value){this.onmessage?.({data:JSON.stringify(value)});}
 close(code=1000){assert(code===1000||(code>=3000&&code<=4999));this.closeCode=code;this.readyState=3;this.onclose?.();}
}
const tick=()=>new Promise(r=>setImmediate(r));
const create=opts=>new AudioStreamClient({url:'ws://localhost:18930/v1/streams',token:'initial-secret',epoch:1,WebSocketClass:MockSocket,...opts});
test('invalid ready settles connect immediately and uses browser-legal close',async()=>{
 MockSocket.auto=false;const c=create();const result=c.connect();await tick();c.socket.emit({type:'stream.ready',sample_rate:48000,epoch:1});await assert.rejects(result,/采样率/);assert.equal(c.socket.closeCode,4000);c.close();MockSocket.auto=true;
});
test('hard close before authorization always settles pending promise',async()=>{MockSocket.auto=false;const c=create(),result=c.connect();c.close();await assert.rejects(result,/关闭/);await tick();assert.equal(c.socket.sent.length,0);MockSocket.auto=true;});
test('grant renewal is in-band and scoped, never a URL credential',async()=>{
 const c=create({renewToken:async()=>({stream_token:'new-secret',expires_in:300,track_id:'t'})});await c.connect();await c.renew();await tick();assert.equal(c.renewing,false);assert(!c.url.includes('secret'));
 const req=c.socket.sent.filter(x=>typeof x==='string').map(JSON.parse).find(x=>x.type==='reauthenticate');assert.equal(req.token,'new-secret');c.close();
});
test('failed renewal closes the stream and reports error',async()=>{const errors=[];const c=create({renewToken:async()=>{throw new Error('renew-denied');},onError:e=>errors.push(e)});await c.connect();await c.renew();assert.equal(errors[0].message,'renew-denied');assert.equal(c.socket.readyState,3);assert.throws(()=>c.sendSamples(new Int16Array(320)),/renew-denied/);c.close();});
test('stale credit never reopens a newer watermark; unsent ACK is rejected',async()=>{
 const c=create();await c.connect();c.sendSamples(new Int16Array(320));c.socket.emit({type:'audio.ack',epoch:1,highest_contiguous_seq:'0',credit_ms:0});assert.equal(c.credit,0);
 c.socket.emit({type:'flow.credit',highest_contiguous_seq:'-1',credit_ms:2000});assert.equal(c.credit,0);
 c.socket.emit({type:'audio.ack',highest_contiguous_seq:'1',credit_ms:2000});assert.match(c.failure.message,/未发送/);c.close();
});
test('foreign track events and remote cleartext fail closed',async()=>{assert.throws(()=>new AudioStreamClient({url:'ws://remote.example/v1/streams',token:'x'}),/可信/);const c=create();await c.connect();c.socket.emit({type:'warning',track_id:'other',code:'x'});assert.match(c.failure.message,/作用域/);c.close();});
