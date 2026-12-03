/** Visitor-side capture only. OS permissions and actual source lifetime are authoritative. */
export {StreamingPcm16,pcmRms} from './audio-core.mjs';
import {InputDiagnostics,measurePcm16} from './input-diagnostics.mjs';
const sourceError=()=>Object.assign(new Error('音源已中断或权限已撤销；未开始新的采集。'),{code:'SOURCE_INTERRUPTED'});
export async function captureMicrophone(options={}){
  if(!globalThis.navigator?.mediaDevices?.getUserMedia)throw Object.assign(new Error('当前地址或浏览器未开放麦克风接口；请使用可信HTTPS或同机localhost。'),{code:'INSECURE_CONTEXT'});
  const stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:false},video:false});
  try{return await captureStream(stream,options);}catch(error){stream.getTracks().forEach(t=>t.stop());throw error;}
}
export async function captureStream(stream,{onSamples=()=>{},onState=()=>{},onDiagnostics,source:sourceType='mic',monitor=false}={}){
  const tracks=stream?.getAudioTracks?.()??[];
  if(!tracks.length){stream?.getTracks?.().forEach(t=>t.stop());throw Object.assign(new Error('没有获得音轨。'),{code:'NO_AUDIO_TRACK'});}
  if(tracks.some(t=>t.readyState!=='live')){stream.getTracks().forEach(t=>t.stop());throw sourceError();}
  let ctx,source,node,stopped=false,samplesClosed=false,stopPromise,resolveFlush;
  let diagnosticTimer,diagnosticReady=false,diagnosticFailed=false;
  const diagnostics=typeof onDiagnostics==='function'?new InputDiagnostics():null;
  const reportDiagnostics=value=>{try{onDiagnostics?.(value);}catch{}};
  const diagnosticPulse=()=>{
    if(stopped||!diagnosticReady||diagnosticFailed)return;
    try{reportDiagnostics(diagnostics.snapshot());}
    catch{diagnosticFailed=true;diagnosticReady=false;clearInterval(diagnosticTimer);reportDiagnostics(diagnostics.stop());}
  };
  const notify=value=>{try{onState(value);}catch{}};
  const assertLive=()=>{if(stopped||tracks.some(t=>t.readyState!=='live'))throw sourceError();};
  const doStop=()=>{
    if(stopPromise)return stopPromise;
    let resolveStop,rejectStop;
    stopPromise=new Promise((resolve,reject)=>{resolveStop=resolve;rejectStop=reject;});
    stopped=true;for(const t of stream.getTracks())t.stop();
    clearInterval(diagnosticTimer);diagnosticReady=false;
    if(diagnostics)reportDiagnostics(diagnostics.stop());
    void (async()=>{
      if(node){await new Promise(resolve=>{const timeout=setTimeout(resolve,400);resolveFlush=()=>{clearTimeout(timeout);resolve();};try{node.port.postMessage({type:'stop'});}catch{resolveFlush();}});}
      samplesClosed=true;
      for(const track of tracks)track.removeEventListener?.('ended',ended);
      try{source?.disconnect();node?.disconnect();node?.port.close?.();}catch{}
      if(ctx&&ctx.state!=='closed')try{await ctx.close();}catch{}
      notify({state:'stopped'});
    })().then(resolveStop,rejectStop);return stopPromise;
  };
  const ended=()=>{if(!stopped){notify({state:'interrupted',error:sourceError()});void doStop();}};
  // Install before the first await, not after loading a worklet.
  for(const track of tracks)track.addEventListener('ended',ended,{once:true});
  try{
    const Ctor=globalThis.AudioContext||globalThis.webkitAudioContext;
    if(!Ctor)throw new Error('浏览器不支持Web Audio。');
    ctx=new Ctor({latencyHint:'interactive'});
    if(!ctx.audioWorklet)throw new Error('AudioWorklet需要安全上下文。');
    assertLive();await ctx.audioWorklet.addModule(new URL('./capture-processor.mjs',import.meta.url));assertLive();
    source=ctx.createMediaStreamSource(stream);node=new AudioWorkletNode(ctx,'canto-capture',{numberOfInputs:1,numberOfOutputs:1,outputChannelCount:[1]});
    node.port.onmessage=({data})=>{
      if(data?.type==='stopped'){samplesClosed=true;resolveFlush?.();return;}
      if(data?.type==='samples'&&!samplesClosed)try{
        const samples=new Int16Array(data.buffer);
        if(diagnosticReady&&!stopped&&!diagnosticFailed){
          try{
            const metrics=data.metrics??measurePcm16(samples);
            if(metrics.sample_count!==samples.length)throw new TypeError('invalid_input_metrics');
            diagnostics.observe(metrics);
          }catch{diagnosticFailed=true;diagnosticReady=false;clearInterval(diagnosticTimer);reportDiagnostics(diagnostics.stop());}
        }
        onSamples(samples);
      }catch(error){notify({state:'error',error});void doStop();}
    };
    node.onprocessorerror=()=>{notify({state:'error',error:new Error('音频处理线程中断。')});void doStop();};
    source.connect(node);node.connect(ctx.destination);if(monitor)source.connect(ctx.destination);
    assertLive();await ctx.resume();assertLive();
    if(ctx.state!=='running')throw new Error('音频上下文尚未恢复；请重新操作。');
    if(diagnostics){
      // Optional observation must not turn a clock/options fault into audio-source failure.
      try{diagnostics.start({source:sourceType,inputSampleRate:ctx.sampleRate});diagnosticReady=true;}
      catch{diagnosticFailed=true;reportDiagnostics(diagnostics.stop());}
      diagnosticPulse();assertLive();
      if(diagnosticReady&&!diagnosticFailed&&!stopped){
        diagnosticTimer=setInterval(diagnosticPulse,250);diagnosticTimer?.unref?.();
      }
    }
    notify({state:'capturing',sampleRate:ctx.sampleRate,targetRate:16000,sourceTracks:tracks.map(t=>({label:t.label,kind:t.kind}))});
    return {stop:doStop,stream,context:ctx,get stopped(){return stopped;}};
  }catch(error){await doStop();throw error;}
}
