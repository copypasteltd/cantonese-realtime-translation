import {StreamingPcm16} from './audio-core.mjs';
import {measurePcm16} from './input-diagnostics.mjs';
class CantoCaptureProcessor extends AudioWorkletProcessor {
  constructor(){super();this.encoder=new StreamingPcm16(sampleRate);this.active=true;
    this.port.onmessage=({data})=>{if(data?.type==='stop'){this.active=false;const samples=this.encoder.flush();if(samples.length)this.send(samples);this.port.postMessage({type:'stopped'});}};
  }
  send(samples){
    const metrics=measurePcm16(samples);
    this.port.postMessage({type:'samples',buffer:samples.buffer,metrics},[samples.buffer]);
  }
  process(inputs,outputs){
    const input=inputs[0];
    if(this.active&&input?.length){let mono=input[0];if(input.length>1){mono=new Float32Array(input[0].length);for(const channel of input)for(let i=0;i<mono.length;i++)mono[i]+=channel[i]/input.length;}
      for(const samples of this.encoder.push(mono))this.send(samples);}
    // Keep the graph alive without monitoring the microphone.
    for(const output of outputs)for(const channel of output)channel.fill(0);
    return this.active;
  }
}
registerProcessor('canto-capture',CantoCaptureProcessor);
