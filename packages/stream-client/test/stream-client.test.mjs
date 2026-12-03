import test from 'node:test';import assert from 'node:assert/strict';import {AudioStreamClient} from '../src/stream-client.mjs';import {decodeAudioFrame} from '../../protocol/src/protocol.mjs';
class Socket{static instances=[];constructor(url){this.url=url;this.readyState=0;this.sent=[];this.bufferedAmount=0;Socket.instances.push(this);queueMicrotask(()=>{this.readyState=1;this.onopen();});}send(data){this.sent.push(data);if(typeof data==='string'&&JSON.parse(data).type==='authenticate')queueMicrotask(()=>this.emit({type:'stream.ready',sample_rate:16000,epoch:1,credit_ms:40}));}emit(data){this.onmessage?.({data:JSON.stringify(data)});}close(code=1000){if(code!==1000&&(code<3000||code>4999))throw new DOMException('Invalid close code','InvalidAccessError');this.closeCode=code;this.readyState=3;this.onclose?.();}}
test('auth first and binary audio respects credit; end waits ACK',async()=>{
 const c=new AudioStreamClient({url:'ws://localhost:18930/v1/streams',token:'secret',epoch:1,WebSocketClass:Socket});await c.connect();const s=c.socket;
 assert.equal(JSON.parse(s.sent[0]).type,'authenticate');assert.equal(c.token,null);
 for(let i=0;i<3;i++)c.sendSamples(new Int16Array(320));
 assert.equal(s.sent.filter(x=>x instanceof ArrayBuffer).length,2);assert.equal(decodeAudioFrame(s.sent[1]).seq,0n);
 const end=c.end();assert(!s.sent.some(x=>typeof x==='string'&&JSON.parse(x).type==='end'));
 s.emit({type:'audio.ack',highest_contiguous_seq:'1',credit_ms:40});assert.equal(s.sent.filter(x=>x instanceof ArrayBuffer).length,3);
 s.emit({type:'audio.ack',highest_contiguous_seq:'2',credit_ms:40});assert.equal(JSON.parse(s.sent.at(-1)).type,'end');s.emit({type:'stream.ended'});await end;c.close();
});
test('bounded buffering fails visibly and no token in URL',async()=>{
 const errors=[];const c=new AudioStreamClient({url:'ws://localhost:18930/v1/streams',token:'secret',epoch:1,onError:e=>errors.push(e),WebSocketClass:Socket});await c.connect();
 assert(!c.socket.url.includes('secret'));c.credit=0;
 for(let i=0;i<600;i++)c.sendSamples(new Int16Array(320));
 assert.throws(()=>c.sendSamples(new Int16Array(320)),/12秒/);assert.equal(errors.length,1);c.close();
});
