import test from 'node:test';import assert from 'node:assert/strict';
import {encodeAudioFrame,decodeAudioFrame,MAX_U64,streamUrl} from '../src/protocol.mjs';
let seed=0x12345678;const random=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed;};
test('seeded round-trip covers int16, uint64 and frame lengths',()=>{
 for(let j=0;j<500;j++){const n=1+random()%3200,samples=new Int16Array(n);for(let i=0;i<n;i++)samples[i]=(random()&0xffff)-32768;
 const seq=(BigInt(random())<<32n)|BigInt(random()),pts=(BigInt(random())<<32n)|BigInt(random()),epoch=random();
 const bytes=encodeAudioFrame({epoch,seq,ptsSamples:pts,samples}),decoded=decodeAudioFrame(bytes);
 assert.equal(decoded.seq,seq);assert.equal(decoded.ptsSamples,pts);assert.equal(decoded.epoch,epoch);assert.deepEqual(decoded.samples,samples);assert.equal(bytes.byteLength,40+2*n);}
});
test('golden independent header layout and PCM endian',()=>{
 const out=encodeAudioFrame({epoch:1,seq:2n,ptsSamples:3n,samples:new Int16Array([-32768,0,32767])});
 assert.equal(Buffer.from(out).toString('hex'),'4341563101000028000000010000000000000002000000000000000300000003000000060000000000800000ff7f');
});
test('reject mutated magic/version/flags/length/reserved and truncation',()=>{
 const valid=encodeAudioFrame({epoch:0,seq:0n,ptsSamples:0n,samples:new Int16Array(320)});
 for(const index of [0,4,5,6,28,32,36]){const copy=valid.slice(0);new Uint8Array(copy)[index]^=1;assert.throws(()=>decodeAudioFrame(copy));}
 for(let len=0;len<40;len++)assert.throws(()=>decodeAudioFrame(valid.slice(0,len)));
 assert.throws(()=>decodeAudioFrame(valid.slice(0,-1)));
});
test('reject unsafe JSON numbers and credentials in stream URLs',()=>{
 for(const seq of [-1n,MAX_U64+1n,1,'1e3','-1','01'])assert.throws(()=>encodeAudioFrame({epoch:0,seq,ptsSamples:0n,samples:new Int16Array(1)}));
 assert.equal(streamUrl('https://test.example'),'wss://test.example/v1/streams');assert.equal(streamUrl('http://127.0.0.1:18930'),'ws://127.0.0.1:18930/v1/streams');
 assert.throws(()=>streamUrl('https://name:secret@example.com'));assert.throws(()=>streamUrl('file:///a'));assert.throws(()=>streamUrl('https://a.example','/v1/streams?token=secret'));
});
