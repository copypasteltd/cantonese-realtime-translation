import test from 'node:test';import assert from 'node:assert/strict';import {StreamingPcm16,pcmRms} from '../src/audio-core.mjs';
function encode(x,rate,chunk){const e=new StreamingPcm16(rate),out=[];for(let i=0;i<x.length;i+=chunk)for(const frame of e.push(x.subarray(i,i+chunk)))out.push(...frame);out.push(...e.flush());return Int16Array.from(out);}
test('resampling independent of callback partition and exact 1s sample counts',()=>{
 for(const rate of [8000,16000,22050,44100,48000,96000]){const input=new Float32Array(rate);for(let i=0;i<input.length;i++)input[i]=Math.sin(2*Math.PI*320*i/rate)*.3;
 const a=encode(input,rate,rate),b=encode(input,rate,4096),c=encode(input,rate,173);assert.equal(a.length,16000);assert.deepEqual(a,b);assert.deepEqual(a,c);}
});
test('no NaN, clipping, silence and signed16 asymmetry',()=>{
 const x=new Float32Array([NaN,Infinity,-Infinity,10,-10,0]);const out=encode(x,16000,2);assert.deepEqual([...out],[0,0,0,32767,-32768,0]);
 const e=new StreamingPcm16(48000);const a=e.push(new Float32Array(48000));assert.equal(a.length,50);assert(a.every(f=>f.length===320&&pcmRms(f)===0));assert.equal(e.flush().length,0);
});
test('invalid rate/frame count rejects',()=>{for(const rate of [0,NaN,-1,384001])assert.throws(()=>new StreamingPcm16(rate));assert.throws(()=>new StreamingPcm16(48000,16000,0));});
