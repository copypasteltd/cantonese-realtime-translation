import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFile} from 'node:fs/promises';
import {captureStream} from '../src/audio.mjs';
import {measurePcm16} from '../src/input-diagnostics.mjs';
import {StreamingPcm16} from '../src/audio-core.mjs';

function harness({load=Promise.resolve(),resume=Promise.resolve(),metrics=true}={}){
 const saved=Object.fromEntries(['AudioContext','AudioWorkletNode','performance','setInterval','clearInterval'].map(key=>[key,Object.getOwnPropertyDescriptor(globalThis,key)]));
 let time=0;const pulses=new Map(),nodes=[],contexts=[],listeners=new Map();let sequence=0;
 const track={readyState:'live',label:'private device label',kind:'audio',stop(){this.readyState='ended';},addEventListener(name,fn){listeners.set(name,fn);},removeEventListener(name){listeners.delete(name);}};
 const stream={getAudioTracks:()=>[track],getTracks:()=>[track]};
 class Context{constructor(){this.state='suspended';this.sampleRate=48000;this.destination={};this.audioWorklet={addModule:()=>load};contexts.push(this);}createMediaStreamSource(){return{connect(){},disconnect(){}};}async resume(){await resume;if(this.state!=='closed')this.state='running';}async close(){this.state='closed';}}
 class Node{constructor(){nodes.push(this);this.port={postMessage:()=>{queueMicrotask(()=>{emit(new Int16Array([9]));this.port.onmessage?.({data:{type:'stopped'}});});},close(){}};}connect(){}disconnect(){}}
 for(const[key,value]of Object.entries({AudioContext:Context,AudioWorkletNode:Node,performance:{now:()=>time},setInterval:fn=>{const id=++sequence;pulses.set(id,fn);return id;},clearInterval:id=>pulses.delete(id)}))Object.defineProperty(globalThis,key,{configurable:true,writable:true,value});
 function emit(samples,override){const summary=override===undefined?measurePcm16(samples):override;nodes[0].port.onmessage?.({data:{type:'samples',buffer:samples.buffer,...(metrics?{metrics:summary}:{})}});}
 return{stream,track,nodes,contexts,pulses,emit,setTime(value){time=value;},pulse(){for(const fn of [...pulses.values()])fn();},end(){track.readyState='ended';listeners.get('ended')?.();},restore(){for(const[key,descriptor]of Object.entries(saved)){if(descriptor)Object.defineProperty(globalThis,key,descriptor);else delete globalThis[key];}}};
}
const deferred=()=>{let resolve;const promise=new Promise(r=>{resolve=r;});return{resolve,promise};};

test('no diagnostic timer or report before worklet and resume settle; stop is synchronous and terminal',async()=>{
 const loading=deferred(),resuming=deferred(),h=harness({load:loading.promise,resume:resuming.promise}),reports=[];let capture;
 try{const pending=captureStream(h.stream,{onDiagnostics:value=>reports.push(value)});assert.equal(h.pulses.size,0);assert.deepEqual(reports,[]);loading.resolve();await Promise.resolve();assert.equal(h.pulses.size,0);resuming.resolve();capture=await pending;assert.equal(h.pulses.size,1);assert.equal(reports[0].state,'warming_up');const stop=capture.stop();assert.equal(h.track.readyState,'ended');assert.equal(h.pulses.size,0);assert.equal(reports.at(-1).active,false);assert.equal(reports.at(-1).source,null);await stop;}finally{await capture?.stop();h.restore();}
});
test('only numeric post-conversion evidence is reported; zero signal and gap states use fake clock',async()=>{
 const h=harness(),reports=[];let capture;
 try{capture=await captureStream(h.stream,{source:'tab',onDiagnostics:value=>reports.push(value)});h.setTime(1500);h.pulse();assert.equal(reports.at(-1).state,'no_frames');for(let i=0;i<200;i++){h.setTime(1500+i*20);h.emit(new Int16Array(320));}h.setTime(5500);h.pulse();const value=reports.at(-1);assert.equal(value.state,'all_zero');assert.equal(value.source,'tab');assert.equal(value.input_sample_rate,48000);assert.equal(value.processed_sample_rate,16000);assert(value.observed_samples<=64000);assert(value.observed_frames<=256);assert.equal(JSON.stringify(value).includes('private device'),false);assert.equal('buffer'in value,false);h.setTime(7000);h.pulse();assert.equal(reports.at(-1).state,'stalled');}finally{await capture?.stop();h.restore();}
});
test('no callback option leaves the legacy capture path without diagnostic timers',async()=>{
 const h=harness(),audio=[];let capture;try{capture=await captureStream(h.stream,{onSamples:s=>audio.push(s)});h.emit(new Int16Array([1,2]));assert.equal(h.pulses.size,0);assert.deepEqual([...audio[0]],[1,2]);}finally{await capture?.stop();h.restore();}
});
test('invalid metrics retire diagnostics without interrupting samples or resurrecting stale signal',async()=>{
 const h=harness(),reports=[],audio=[];let capture;
 try{capture=await captureStream(h.stream,{onSamples:s=>audio.push(s.length),onDiagnostics:v=>reports.push(v)});h.emit(new Int16Array([1,2]),{sample_count:999,rms:.1,peak:.2,zero_samples:0,clipped_samples:0});assert.deepEqual(audio,[2]);assert.equal(h.track.readyState,'live');assert.equal(h.pulses.size,0);assert.equal(reports.at(-1).state,'inactive');const count=reports.length;h.emit(new Int16Array([3,4]));h.pulse();assert.equal(reports.length,count);assert.deepEqual(audio,[2,2]);}finally{await capture?.stop();h.restore();}
});
test('legacy sample messages can be measured transiently without modifying PCM',async()=>{
 const h=harness({metrics:false}),audio=[],reports=[];let capture;
 try{capture=await captureStream(h.stream,{onSamples:s=>audio.push([...s]),onDiagnostics:v=>reports.push(v)});const samples=new Int16Array([0,-32768,32767]);h.emit(samples);h.pulse();assert.deepEqual(audio[0],[0,-32768,32767]);assert.equal(reports.at(-1).observed_samples,3);assert(reports.at(-1).clip_ratio>0);assert.deepEqual([...samples],[0,-32768,32767]);}finally{await capture?.stop();h.restore();}
});
test('observer exceptions are inert and stop callback reentrancy shares the original promise',async()=>{
 const h=harness();let capture,nested;let callbacks=0;
 try{capture=await captureStream(h.stream,{onDiagnostics:value=>{callbacks++;if(!value.active&&capture)nested=capture.stop();if(value.active)throw new Error('observer fixture');}});h.pulse();assert.equal(h.track.readyState,'live');const stop=capture.stop();assert.equal(nested,stop);await stop;assert(callbacks>=2);assert.equal(h.pulses.size,0);}finally{await capture?.stop();h.restore();}
});
test('stop preserves final PCM flush but rejects messages after stopped acknowledgement',async()=>{
 const h=harness(),audio=[],reports=[];let capture;
 try{capture=await captureStream(h.stream,{onSamples:s=>audio.push([...s]),onDiagnostics:v=>reports.push(v)});await capture.stop();assert.deepEqual(audio,[[9]]);const count=reports.length;h.emit(new Int16Array([99]));h.pulse();assert.deepEqual(audio,[[9]]);assert.equal(reports.length,count);}finally{await capture?.stop();h.restore();}
});
test('an ended source during initialization never starts diagnostics',async()=>{
 const loading=deferred(),h=harness({load:loading.promise}),reports=[];try{const pending=captureStream(h.stream,{onDiagnostics:v=>reports.push(v)});h.end();loading.resolve();await assert.rejects(pending);assert.equal(h.pulses.size,0);assert(!reports.some(v=>v.active));}finally{h.restore();}
});
test('startup first clock read failure retires only optional diagnostics, not the source',async()=>{
 const h=harness(),reports=[],audio=[];let capture;
 try{Object.defineProperty(globalThis,'performance',{configurable:true,value:{now:()=>NaN}});capture=await captureStream(h.stream,{onDiagnostics:v=>reports.push(v),onSamples:s=>audio.push(s.length)});assert.equal(h.track.readyState,'live');assert.equal(h.pulses.size,0);assert.equal(reports.at(-1).active,false);h.emit(new Int16Array([1,2]));assert.deepEqual(audio,[2]);}finally{await capture?.stop();h.restore();}
});
test('startup second clock read failure never installs an empty diagnostic timer',async()=>{
 const h=harness(),reports=[],audio=[];let capture;let reads=0;
 try{Object.defineProperty(globalThis,'performance',{configurable:true,value:{now:()=>++reads===1?0:NaN}});capture=await captureStream(h.stream,{onDiagnostics:v=>reports.push(v),onSamples:s=>audio.push(s.length)});assert.equal(h.track.readyState,'live');assert.equal(h.pulses.size,0);assert.equal(reports.at(-1).active,false);h.emit(new Int16Array([1,2]));assert.deepEqual(audio,[2]);assert.equal(h.pulses.size,0);}finally{await capture?.stop();h.restore();}
});
test('clock rollback during live diagnostics clears evidence and its timer but not authorized PCM',async()=>{
 const h=harness(),reports=[],audio=[];let capture;
 try{capture=await captureStream(h.stream,{onDiagnostics:v=>reports.push(v),onSamples:s=>audio.push(s.length)});h.setTime(20);h.emit(new Int16Array([1,2]));h.pulse();h.setTime(10);h.pulse();assert.equal(reports.at(-1).state,'inactive');assert.equal(h.pulses.size,0);assert.equal(h.track.readyState,'live');h.emit(new Int16Array([3]));assert.deepEqual(audio,[2,1]);}finally{await capture?.stop();h.restore();}
});
test('worklet fake environment measures transferred output and its tail without playback or retained input',async()=>{
 const code=(await readFile(new URL('../src/capture-processor.mjs',import.meta.url),'utf8')).replace(/^import .*;\r?\n/gm,'');let Processor;const sent=[];
 class Base{constructor(){this.port={postMessage:(message,transfer)=>sent.push({message:structuredClone(message,{transfer})})};}}
 vm.runInNewContext(code,{AudioWorkletProcessor:Base,StreamingPcm16,measurePcm16,sampleRate:16000,Float32Array,Int16Array,registerProcessor:(name,value)=>{assert.equal(name,'canto-capture');Processor=value;}});
 const processor=new Processor(),input=new Float32Array(400).fill(.25),output=new Float32Array(400).fill(1);
 assert.equal(processor.process([[input]],[[output]]),true);assert(output.every(x=>x===0));assert.equal(sent[0].message.metrics.sample_count,320);assert.equal(new Int16Array(sent[0].message.buffer).length,320);processor.port.onmessage({data:{type:'stop'}});assert.equal(sent[1].message.metrics.sample_count,80);assert.equal(sent.at(-1).message.type,'stopped');assert(!Object.values(processor).some(v=>v===input));
});
