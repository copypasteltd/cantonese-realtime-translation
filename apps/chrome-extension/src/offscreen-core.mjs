import {fail} from './config.mjs';
import {AUDIO_PROFILE_ID} from './shared/audio-profile.mjs';

const diagnosticStates=new Set(['warming_up','no_frames','stalled','clipping','all_zero','near_silence','low_level','signal_present']);
const diagnosticLimitations=()=>['post_conversion_only','not_speech_detection','not_permission_diagnosis'];
const bounded=(value,max)=>typeof value==='number'&&Number.isFinite(value)&&value>=0&&value<=max;
// Rebuild only fixed primitives. Payload source/limitations/extra keys are never copied.
// Reused at the SW boundary and by the panel so a bypassed offscreen is not trusted.
export function sanitizeInputDiagnostics(value,source){
  try{
    if(!['tab','mic'].includes(source)||!value||typeof value!=='object'||Array.isArray(value))return null;
    const {schema_version,active,state,processed_sample_rate,elapsed_ms,window_audio_ms,observed_frames,observed_samples,rms,peak,zero_ratio,clip_ratio}=value;
    const input_sample_rate=value.input_sample_rate??null;
    if(schema_version!==1||active!==true||!diagnosticStates.has(state)||processed_sample_rate!==16000)return null;
    if(input_sample_rate!==null&&(!bounded(input_sample_rate,384000)||input_sample_rate<8000))return null;
    if(!bounded(elapsed_ms,Number.MAX_SAFE_INTEGER)||!bounded(window_audio_ms,4000))return null;
    if(!Number.isInteger(observed_frames)||!bounded(observed_frames,256)||!Number.isInteger(observed_samples)||!bounded(observed_samples,64000))return null;
    if(![rms,peak,zero_ratio,clip_ratio].every(value=>bounded(value,1)))return null;
    if(rms>peak||zero_ratio+clip_ratio>1||Math.abs(window_audio_ms-observed_samples/16)>1e-6)return null;
    if((observed_frames===0)!==(observed_samples===0))return null;
    if(observed_samples===0&&(!['warming_up','no_frames','stalled'].includes(state)||window_audio_ms!==0||rms!==0||peak!==0||zero_ratio!==0||clip_ratio!==0))return null;
    return {schema_version:1,active:true,source,state,input_sample_rate,processed_sample_rate:16000,elapsed_ms,window_audio_ms,observed_frames,observed_samples,rms,peak,zero_ratio,clip_ratio,limitations:diagnosticLimitations()};
  }catch{return null;}
}

// Shared AudioStreamClient owns framing, renewal and its bounded (180s default) end.
// prepare authorizes a stream only; no worklet or PCM clock starts until stream.ready.
export function createCaptureEngine({captureStream,AudioStreamClient,mediaDevices,AudioContext,renewToken,onChange=()=>{}}) {
  const slots=new Map(), stoppedTracks=new WeakSet(), stoppedCaptures=new WeakSet();
  let events=[],lastError=null,drainConfirmed=true,stopping=null;
  const current=slot=>!slot.stopping&&slots.get(slot.source)===slot;
  const diagnosing=slot=>current(slot)&&['starting','capturing'].includes(slot.state);
  const snapshot=()=>({sources:[...slots].map(([source,slot])=>{
    const diagnostics=diagnosing(slot)&&slot.diagnostics?sanitizeInputDiagnostics(slot.diagnostics,source):null;
    return {source,state:slot.state,...(slot.sessionId?{sessionId:slot.sessionId,trackId:slot.trackId}:{}),...(diagnostics?{diagnostics}:{})};
  }),events:events.slice(-80),lastError,drainConfirmed});
  const emit=()=>onChange(snapshot());
  function stopTracks(stream) {
    for(const track of stream?.getTracks?.()||[]) {
      if(stoppedTracks.has(track))continue;
      stoppedTracks.add(track);
      if(track.readyState!=='ended')track.stop();
    }
  }
  async function stopCapture(handle) {
    if(!handle||stoppedCaptures.has(handle))return;
    stoppedCaptures.add(handle);
    if(typeof handle==='function')await handle();else await handle.stop?.();
  }
  function stopAfterError(code) {
    lastError=code;
    if(['upload_failed','capture_ended','stream_error','stream_closed','token_renewal_failed'].includes(code))drainConfirmed=false;
    void stopAll().catch(()=>{lastError='drain_unconfirmed';emit();});
  }
  function requireCurrent(slot) {if(!current(slot))throw fail('AbortError');}
  function armExpiry(slot,expiresAt) {
    if(!Number.isFinite(expiresAt))return;
    clearTimeout(slot.authTimer);
    slot.authTimer=setTimeout(()=>stopAfterError('login_required'),Math.max(0,expiresAt-Date.now()));
  }
  function release(slot) {
    // Mark before the first await: stop/permission/processor/error paths share one release.
    if(slot.releasePromise)return slot.releasePromise;
    slot.diagnostics=null;slot.stopping=true;slot.state='stopping';
    let resolveRelease,rejectRelease;
    slot.releasePromise=new Promise((resolve,reject)=>{resolveRelease=resolve;rejectRelease=reject;});
    clearTimeout(slot.prepareTimer);clearTimeout(slot.authTimer);
    // capture.stop stops physical tracks synchronously before its worklet flush wait.
    let captureStop;
    try {captureStop=stopCapture(slot.capture);}catch(error){captureStop=Promise.reject(error);}
    let sourceError;
    try {stopTracks(slot.stream);}catch(error){sourceError=error;}
    try {slot.monitor?.disconnect();}catch(error){sourceError??=error;}
    let contextClose;
    try {contextClose=slot.context?.close();}catch(error){sourceError??=error;}
    void (async()=>{
      // A worklet construction already in flight must be stopped/flushed if it returns late.
      const cleanup=await Promise.allSettled([captureStop,contextClose,slot.captureTask]);
      for(const result of cleanup)if(result.status==='rejected')sourceError??=result.reason;
      try {await stopCapture(slot.capture);}catch(error){sourceError??=error;}
      slot.samplesClosed=true;
      let drainError;
      if(slot.client) {
        slot.state='draining';emit();
        try {await slot.client.end();}catch(error){drainError=error;}
        finally {try{slot.client.close();}catch(error){drainError??=error;}}
      }
      slot.released=true;
      if(sourceError||drainError) {drainConfirmed=false;lastError='drain_unconfirmed';throw fail('drain_unconfirmed');}
    })().then(resolveRelease,rejectRelease);
    return slot.releasePromise;
  }
  function stopAll() {
    if(stopping)return stopping;
    const pending=[...slots.values()];
    let resolveStop,rejectStop;
    stopping=new Promise((resolve,reject)=>{resolveStop=resolve;rejectStop=reject;});
    for(const slot of pending){slot.diagnostics=null;slot.stopping=true;slot.state='stopping';}
    emit();
    void (async()=>{
      const results=await Promise.allSettled(pending.map(release));
      for(const slot of pending)if(slots.get(slot.source)===slot)slots.delete(slot.source);
      emit();
      if(results.some(result=>result.status==='rejected')||!drainConfirmed)throw fail('drain_unconfirmed');
      return snapshot();
    })().then(value=>{stopping=null;resolveStop(value);},error=>{stopping=null;rejectStop(error);});
    return stopping;
  }
  async function prepare(source,streamId,{authExpiresAt}={}) {
    if(!['tab','mic'].includes(source))throw fail('capture_failed');
    if(stopping)throw fail('busy');
    if(slots.has(source))throw fail('source_already_active');
    if(slots.size>=2)throw fail('track_limit');
    const slot={source,state:'requesting',stopping:false};
    slots.set(source,slot);armExpiry(slot,authExpiresAt);emit();
    try {
      const stream=await mediaDevices.getUserMedia(source==='tab'
        ?{audio:{mandatory:{chromeMediaSource:'tab',chromeMediaSourceId:streamId}},video:false}
        :{audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:false},video:false});
      // stopAll need not wait forever for a permission prompt; dispose a late grant here.
      if(!current(slot)){stopTracks(stream);throw fail('AbortError');}
      slot.stream=stream;
      if(!stream.getAudioTracks().length)throw fail('capture_failed');
      for(const track of stream.getTracks())track.addEventListener('ended',()=>{if(current(slot))stopAfterError('capture_ended');},{once:true});
      if(source==='tab') {
        // Restore tab playback immediately, before API/WS preparation. Never monitor mic.
        slot.context=new AudioContext();slot.monitor=slot.context.createMediaStreamSource(stream);
        slot.monitor.connect(slot.context.destination);
        await slot.context.resume();requireCurrent(slot);
        if(slot.context.state==='suspended')throw fail('capture_failed');
      }
      requireCurrent(slot);slot.state='prepared';
      // Only an authorized idle stream is held here; there is no silently discarded PCM.
      slot.prepareTimer=setTimeout(()=>stopAfterError('prepare_timeout'),30000);
      emit();return snapshot();
    }catch(error) {
      try {await release(slot);}finally{if(slots.get(source)===slot)slots.delete(source);emit();}
      throw error;
    }
  }
  async function attach({source,url,token,epoch,sessionId,trackId,expiresIn,authExpiresAt}) {
    const slot=slots.get(source);
    if(!slot||!current(slot)||slot.client)throw fail('capture_failed');
    clearTimeout(slot.prepareTimer);armExpiry(slot,authExpiresAt);
    slot.sessionId=sessionId;slot.trackId=trackId;
    const onSamples=samples=>{
      if(slot.samplesClosed||slot.released)return;
      try {slot.client.sendSamples(samples);}catch{stopAfterError('upload_failed');}
    };
    const onDiagnostics=report=>{
      if(!diagnosing(slot))return;
      // Memory-only latest value: no caption event, history, timer or push message.
      const diagnostics=sanitizeInputDiagnostics(report,slot.source);
      if(diagnosing(slot)){slot.diagnostics=diagnostics;emit();}
    };
    const onCaptureState=state=>{
      if(!current(slot))return;
      const name=typeof state==='string'?state:state?.state;
      if(['ended','error','closed','interrupted'].includes(name))stopAfterError('capture_ended');
    };
    try {
      slot.client=new AudioStreamClient({url,token,epoch,expiresIn,enableGapReplay:true,audioProfile:AUDIO_PROFILE_ID,
        renewToken:typeof renewToken==='function'?async()=>{
          if(slot.released)throw fail('AbortError');
          try {
            const renewed=await renewToken({source,sessionId,trackId});
            if(slot.released||slots.get(source)!==slot)throw fail('AbortError');
            return renewed;
          }catch(error){if(!slot.released&&slots.get(source)===slot)stopAfterError('token_renewal_failed');throw error;}
        }:undefined,
        onEvent:event=>{
          if(['asr.final','translation.final','warning','stream.ended'].includes(event?.type)){events.push(event);events=events.slice(-80);emit();}
          if(event?.type==='stream.ended'&&current(slot))stopAfterError('stream_ended');
        },
        onError:()=>{if(!slot.released)stopAfterError('stream_error');},
        onState:state=>{
          if(!current(slot))return;
          const name=typeof state==='string'?state:state?.state;
          if(['closed','error','failed'].includes(name))stopAfterError('stream_closed');
          else{slot.state=name||'connecting';emit();}
        }});
      await slot.client.connect();requireCurrent(slot);
      slot.state='starting';emit();
      slot.captureTask=captureStream(slot.stream,{source:slot.source,onDiagnostics,onSamples,onState:onCaptureState,monitor:false}).then(handle=>{slot.capture=handle;return handle;});
      await slot.captureTask;requireCurrent(slot);
      slot.state='capturing';emit();return snapshot();
    }catch(error) {await stopAll();throw error;}
  }
  return {prepare,attach,stopAll,snapshot};
}
