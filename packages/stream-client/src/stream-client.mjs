import {encodeAudioFrame,SAMPLE_RATE,MAX_SAMPLES,MAX_U64} from './protocol.mjs';
import {AUDIO_PROFILE_ID,validateReadyAudioProfile} from './audio-profile.mjs';
const loopback = host => host==='localhost'||host==='127.0.0.1'||host==='[::1]';
const validTTL = n => Number.isFinite(n)&&n>0&&n<=300;
const REPLAY_PROTOCOL='same-lease-v1';
const REPLAY_LIMITS={protocol:REPLAY_PROTOCOL,max_frames:100,max_samples:32000,timeout_ms:2000,max_attempts:3};
const REPLAY_REQUEST=['type','track_id','epoch','lease_generation','repair_id','expected_seq','expected_pts','observed_seq','observed_pts','credit_ms','max_frames','max_samples','timeout_ms','attempt'];
const REPLAY_COMPLETE=['type','track_id','epoch','lease_generation','repair_id','next_seq','accepted_pts_end'];
const exactFields=(value,fields)=>value&&typeof value==='object'&&!Array.isArray(value)&&Object.keys(value).length===fields.length&&fields.every(key=>Object.hasOwn(value,key));
const replayId=value=>typeof value==='string'&&value.length>0&&value.length<=128&&!/[^A-Za-z0-9_-]/.test(value);
const replayError=code=>Object.assign(new Error('音频缺口修复失败，音源应停止；请重新授权开始。'),{code});
const replayNow=()=>globalThis.performance?.now()??Date.now();
function replayU64(value){
  if(typeof value!=='string'||value.length>20||/^(0|[1-9][0-9]*)$/.exec(value)?.[0]!==value)throw replayError('audio_replay_invalid');
  const result=BigInt(value);if(result>MAX_U64)throw replayError('audio_replay_invalid');return result;
}
/** One explicit stream. No automatic cross-epoch replay or silent audio loss. */
export class AudioStreamClient {
  constructor({url,token,epoch=0,expiresIn=300,renewToken=null,enableGapReplay=false,audioProfile=null,onEvent=()=>{},onError=()=>{},onState=()=>{},WebSocketClass=globalThis.WebSocket}){
    if(audioProfile!==null&&audioProfile!==AUDIO_PROFILE_ID)throw Object.assign(new TypeError('audio_profile_mismatch'),{code:'audio_profile_mismatch'});
    const u=new URL(url,globalThis.location?.href);
    if(!['ws:','wss:'].includes(u.protocol)||u.username||u.password||u.search||u.hash||(u.protocol==='ws:'&&!loopback(u.hostname)))throw new Error('音频连接只支持可信HTTPS/WSS或同机loopback。');
    if(!Number.isInteger(epoch)||epoch<0||epoch>0xffffffff||!validTTL(expiresIn))throw new Error('Invalid stream grant');
    Object.assign(this,{url:u.href,token,epoch,expiresIn,renewToken,audioProfile,onEvent,onError,onState,Socket:WebSocketClass});
    this.seq=0n;this.pts=0n;this.highestSent=-1n;this.highestAck=-1n;this.creditWatermark=-1n;
    this.pending=[];this.unacked=new Map();this.totalBufferedSamples=0;this.credit=0;
    this.ready=false;this.closed=false;this.ending=false;this.ended=false;this.failure=null;this.renewing=false;
    this.enableGapReplay=enableGapReplay===true;this.replayNegotiated=false;this.repair=null;this.replayAttempts=0;this.repairIds=new Set();
  }
  notify(name,value){try{this[name]?.(value);}catch(error){if(name!=='onError')this.fail(new Error('客户端状态处理失败；音源应停止。'));}}
  connect(){
    if(this.socket||this.closed)return Promise.reject(new Error('Stream cannot be reused'));
    const socket=this.socket=new this.Socket(this.url);socket.binaryType='arraybuffer';this.notify('onState',{state:'connecting'});
    this.connectPromise=new Promise((resolve,reject)=>{
      let settled=false;this.settleConnect=error=>{if(settled)return;settled=true;clearTimeout(this.connectTimer);error?reject(error):resolve(this);};
      this.connectTimer=setTimeout(()=>this.fail(new Error('音频连接授权超时。')),10000);
      socket.onopen=()=>{if(this.closed||this.failure)return;try{socket.send(JSON.stringify({type:'authenticate',token:this.token,protocol:1,...(this.enableGapReplay?{audio_replay:REPLAY_PROTOCOL}:{}),...(this.audioProfile===null?{}:{audio_profile:this.audioProfile})}));this.token=null;}catch{this.fail(new Error('音频授权发送失败。'));}};
      socket.onmessage=({data})=>{try{this.message(data);}catch(error){this.fail(error instanceof Error?error:new Error('无效音频服务事件。'));}};
      socket.onerror=()=>this.fail(new Error('音频网络连接失败。'));
      socket.onclose=()=>{this.cleanup();if(!this.ended&&!this.closed&&!this.failure)this.fail(new Error('音频连接已中断，未确认尾段可能缺失。'));};
    });
    return this.connectPromise;
  }
  message(data){
    if(this.failure||this.closed)return;
    this.checkReplay();
    if(typeof data!=='string'||data.length>65536)throw new Error('无效服务事件格式。');
    const event=JSON.parse(data);
    if(!event||typeof event!=='object'||Array.isArray(event)||typeof event.type!=='string')throw new Error('无效服务事件。');
    if(event.type==='audio.replay_request'){this.beginReplay(event);this.notify('onEvent',event);return;}
    if(event.type==='audio.replay_complete'){this.completeReplay(event);this.notify('onEvent',event);return;}
    if(this.trackId&&event.track_id&&event.track_id!==this.trackId)throw new Error('音轨事件作用域不匹配。');
    if(event.type==='stream.ready'){
      validateReadyAudioProfile(event,this.audioProfile);
      if(this.ready)throw new Error('重复的音轨授权事件。');
      if(event.sample_rate!==16000)throw new Error('不支持的采样率。');
      if(!Number.isInteger(event.epoch)||event.epoch<0||event.epoch>0xffffffff)throw new Error('无效音轨epoch。');
      if(event.next_seq!==undefined&&BigInt(event.next_seq)!==0n)throw new Error('该客户端不支持隐式断线重放，请创建新的音轨。');
      if(event.accepted_pts_end!==undefined&&BigInt(event.accepted_pts_end)!==0n)throw new Error('音轨媒体时基不是新起点。');
      this.epoch=event.epoch;this.trackId=event.track_id;
      if(this.enableGapReplay&&event.audio_replay!==undefined)this.negotiateReplay(event);
      this.credit=Math.min(2000,Math.max(0,Number(event.credit_ms)||0));this.ready=true;
      this.applyTTL(event.expires_in??this.expiresIn);
      this.heartbeat=setInterval(()=>{if(this.socket?.readyState===1&&!this.failure)this.sendControl({type:'ping'});},5000);
      this.pumpTimer=setInterval(()=>{try{this.pump();}catch(e){this.fail(e);}},50);
      this.notify('onState',{state:'connected',event});this.settleConnect?.();this.pump();
    }else if(event.type==='audio.ack'){
      if(!this.ready||event.epoch!==undefined&&event.epoch!==this.epoch)throw new Error('ACK音轨不匹配。');
      const ack=BigInt(event.highest_contiguous_seq);
      if(ack>this.highestSent||ack< -1n)throw new Error('ACK确认了未发送音频。');
      if(ack>=this.highestAck){this.highestAck=ack;for(const [seq,entry]of this.unacked)if(seq<=ack){this.totalBufferedSamples-=entry.samples;this.unacked.delete(seq);}this.updateCredit(event);this.pump();this.maybeSendEnd();}
    }else if(event.type==='flow.credit'||event.type==='flow'){this.updateCredit(event);this.pump();}
    else if(event.type==='stream.reauthenticated'){
      if(!this.renewing)throw new Error('未经请求的续签事件。');this.renewing=false;clearTimeout(this.renewTimer);this.applyTTL(event.expires_in??300);this.notify('onState',{state:'connected',renewed:true});
    }else if(event.type==='stream.ended'){
      if(this.repair)throw replayError('audio_replay_incomplete');
      if(!this.ending||this.pending.length||this.unacked.size)throw new Error('服务在未完成已发送音频前结束。');
      this.ended=true;this.notify('onState',{state:'ended'});this.endResolve?.(event);this.cleanup();this.socket.close(1000,'capture complete');
    }else if(event.type==='error'||event.error){throw Object.assign(new Error(event.error?.message||event.message||'音频服务拒绝继续接纳。'),{code:event.error?.code||event.code});}
    this.notify('onEvent',event);
  }
  negotiateReplay(event){
    if(!exactFields(event.audio_replay,Object.keys(REPLAY_LIMITS))||!Object.entries(REPLAY_LIMITS).every(([key,value])=>event.audio_replay[key]===value))throw replayError('audio_replay_invalid');
    if(typeof event.track_id!=='string'||!event.track_id.length||event.track_id.length>128||!Number.isSafeInteger(event.lease_generation)||event.lease_generation<1)throw replayError('audio_replay_scope');
    this.leaseGeneration=event.lease_generation;this.replayNegotiated=true;
  }
  replayScope(event){
    if(event.track_id!==this.trackId||typeof event.track_id!=='string'||!Number.isSafeInteger(event.epoch)||event.epoch!==this.epoch||!Number.isSafeInteger(event.lease_generation)||event.lease_generation<1||event.lease_generation!==this.leaseGeneration)throw replayError('audio_replay_scope');
  }
  checkReplay(){
    if(this.repair&&(replayNow()>=this.repair.deadline||Date.now()>=this.expiresAt))throw this.fail(replayError('audio_replay_timeout'));
  }
  cachedReplay(seq,pts){
    const entry=this.unacked.get(seq);
    if(!entry||entry.seq!==seq||entry.pts!==pts||!Number.isSafeInteger(entry.samples)||entry.samples<1||entry.samples>MAX_SAMPLES||!(entry.buffer instanceof ArrayBuffer)||entry.buffer.byteLength!==40+entry.samples*2)throw replayError('audio_replay_cache_missing');
    const view=new DataView(entry.buffer);
    if(view.getUint32(8)!==this.epoch||view.getBigUint64(12)!==seq||view.getBigUint64(20)!==pts||view.getUint32(28)!==entry.samples)throw replayError('audio_replay_cache_missing');
    return entry;
  }
  beginReplay(event){
    if(!this.ready||!this.replayNegotiated)throw replayError('audio_replay_not_negotiated');
    if(!exactFields(event,REPLAY_REQUEST))throw replayError('audio_replay_invalid');
    this.replayScope(event);
    if(this.repair||this.endSent||!replayId(event.repair_id)||this.repairIds.has(event.repair_id))throw replayError('audio_replay_invalid');
    if(!Number.isSafeInteger(event.attempt)||event.attempt!==this.replayAttempts+1||event.attempt>REPLAY_LIMITS.max_attempts)throw replayError('audio_replay_budget');
    if(event.max_frames!==100||event.max_samples!==32000||event.timeout_ms!==2000||!Number.isSafeInteger(event.credit_ms)||event.credit_ms<0||event.credit_ms>2000)throw replayError('audio_replay_invalid');
    const expected=replayU64(event.expected_seq),expectedPts=replayU64(event.expected_pts),observed=replayU64(event.observed_seq),observedPts=replayU64(event.observed_pts);
    if(expected<=this.highestAck||observed<=expected||observed-expected>=100n||observed>this.highestSent||observedPts<=expectedPts)throw replayError('audio_replay_invalid');
    const through=this.highestSent;
    if(through<expected||through-expected>=100n)throw replayError('audio_replay_budget');
    let pts=expectedPts,samples=0;
    for(let seq=expected;seq<=through;seq++){
      const entry=this.cachedReplay(seq,pts);
      if(seq===observed&&pts!==observedPts)throw replayError('audio_replay_invalid');
      samples+=entry.samples;pts+=BigInt(entry.samples);
      if(samples>32000||pts>MAX_U64)throw replayError('audio_replay_budget');
    }
    if(Date.now()>=this.expiresAt)throw replayError('audio_replay_timeout');
    // Only metadata is frozen. PCM remains in the existing bounded unacked cache.
    this.repair={id:event.repair_id,throughSeq:through,throughPtsEnd:pts,firstSeq:expected,nextSeq:expected,resentThrough:expected-1n,deadline:replayNow()+2000};
    this.replayAttempts=event.attempt;this.repairIds.add(event.repair_id);
    this.repairTimer=setTimeout(()=>this.fail(replayError('audio_replay_timeout')),2000);
    // Request credit is current server free space; old unacked originals were discarded.
    this.creditWatermark=expected-1n;this.credit=event.credit_ms;
    this.sendControl({type:'audio.replay_begin',repair_id:event.repair_id,through_seq:String(through),through_pts_end:String(pts)});
    this.pump();
  }
  pumpReplay(){
    const repair=this.repair;
    if(repair.nextSeq<=this.highestAck)repair.nextSeq=this.highestAck+1n;
    while(repair.nextSeq<=repair.throughSeq){
      this.checkReplay();
      const entry=this.unacked.get(repair.nextSeq);
      if(!entry)throw replayError('audio_replay_cache_missing');
      const ms=entry.samples/SAMPLE_RATE*1000;
      if(this.credit<ms||this.socket.bufferedAmount>131072)return;
      this.credit-=ms;repair.resentThrough=repair.nextSeq;repair.nextSeq++;
      try{this.socket.send(entry.buffer);}catch{this.fail(replayError('audio_replay_incomplete'));return;}
      if(this.failure||this.closed||this.repair!==repair)return;
    }
  }
  completeReplay(event){
    if(!this.ready||!this.replayNegotiated)throw replayError('audio_replay_not_negotiated');
    if(!exactFields(event,REPLAY_COMPLETE))throw replayError('audio_replay_invalid');
    this.replayScope(event);
    const repair=this.repair,next=replayU64(event.next_seq),pts=replayU64(event.accepted_pts_end);
    if(!repair||event.repair_id!==repair.id||next!==repair.throughSeq+1n||pts!==repair.throughPtsEnd||this.highestAck<repair.throughSeq||repair.nextSeq<=repair.throughSeq)throw replayError('audio_replay_incomplete');
    clearTimeout(this.repairTimer);this.repairTimer=null;this.repair=null;
    this.pump();this.maybeSendEnd();
  }
  applyTTL(seconds){
    if(!validTTL(seconds))throw new Error('无效授权期限。');
    clearTimeout(this.expiryTimer);clearTimeout(this.renewSchedule);
    this.expiresAt=Date.now()+seconds*1000;
    this.expiryTimer=setTimeout(()=>{if(this.repair)this.fail(replayError('audio_replay_timeout'));else if(!this.ending)this.fail(new Error('音轨授权已到期，请重新授权后开始。'));},seconds*1000);
    if(this.renewToken)this.renewSchedule=setTimeout(()=>{void this.renew();},Math.max(100,seconds*800));
  }
  async renew(){
    if(!this.ready||this.ending||this.closed||this.failure||this.renewing||!this.renewToken)return;
    this.renewing=true;
    try{
      const grant=await Promise.race([this.renewToken(),new Promise((_,reject)=>{this.renewTimer=setTimeout(()=>reject(new Error('音轨续签超时。')),10000);})]);
      clearTimeout(this.renewTimer);
      if(this.ending||this.closed||this.failure){this.renewing=false;return;}
      if(!grant||typeof grant.stream_token!=='string'||grant.track_id&&this.trackId&&grant.track_id!==this.trackId||!validTTL(grant.expires_in??300))throw new Error('无效的音轨续签。');
      this.sendControl({type:'reauthenticate',token:grant.stream_token});
      this.renewTimer=setTimeout(()=>this.fail(new Error('服务未确认音轨续签。')),5000);
    }catch(error){this.renewing=false;this.fail(error instanceof Error?error:new Error('续签失败。'));}
  }
  sendControl(value){try{if(this.socket?.readyState!==1)throw new Error();this.socket.send(JSON.stringify(value));}catch{this.fail(new Error('音频控制连接已中断。'));}}
  sendSamples(samples){
    if(!(samples instanceof Int16Array)||!samples.length||samples.length>MAX_SAMPLES)throw new Error('需要1..3200个PCM16采样。');
    if(this.ending||this.closed||this.failure)throw this.failure||new Error('音轨已结束。');
    this.checkReplay();
    if(this.ready&&Date.now()>=this.expiresAt)throw this.fail(new Error('音轨授权已到期。'));
    if(this.seq>=MAX_U64||this.pts+BigInt(samples.length)>MAX_U64)throw this.fail(new Error('音频时基范围耗尽。'));
    if(this.totalBufferedSamples+samples.length>SAMPLE_RATE*12)throw this.fail(new Error('音频积压超过12秒，已停止；未确认尾段不完整。'));
    const seq=this.seq++,pts=this.pts;this.pts+=BigInt(samples.length);this.totalBufferedSamples+=samples.length;
    this.pending.push({seq,pts,buffer:encodeAudioFrame({epoch:this.epoch,seq,ptsSamples:pts,samples}),samples:samples.length});this.pump();
  }
  updateCredit(event){
    if(!Number.isFinite(event.credit_ms))return;
    let watermark=this.highestAck;if(event.highest_contiguous_seq!==undefined)watermark=BigInt(event.highest_contiguous_seq);
    if(watermark>this.highestSent||watermark< -1n)throw new Error('无效的流控水位。');
    if(watermark<this.creditWatermark||watermark<this.highestAck)return;
    this.creditWatermark=watermark;
    let inflight=0;for(const [seq,entry]of this.unacked)if(seq>watermark&&(!this.repair||seq>=this.repair.firstSeq&&seq<=this.repair.resentThrough))inflight+=entry.samples;
    this.credit=Math.max(0,Math.min(2000,event.credit_ms)-inflight/SAMPLE_RATE*1000);
  }
  pump(){
    if(!this.ready||this.failure||this.closed||this.socket?.readyState!==1)return;
    this.checkReplay();
    if(this.repair){this.pumpReplay();return;}
    while(this.pending.length){
      const next=this.pending[0],ms=next.samples/SAMPLE_RATE*1000;
      const inflight=[...this.unacked.values()].reduce((n,x)=>n+x.samples,0);
      if(this.credit<ms||inflight+next.samples>32000||this.socket.bufferedAmount>131072)return;
      this.pending.shift();this.unacked.set(next.seq,next);this.highestSent=next.seq;this.credit-=ms;
      try{this.socket.send(next.buffer);}catch{this.fail(new Error('音频帧发送失败，未确认尾段可能缺失。'));return;}
    }
    this.maybeSendEnd();
  }
  maybeSendEnd(){if(!this.repair&&this.ending&&!this.endSent&&!this.pending.length&&!this.unacked.size&&this.ready&&this.socket?.readyState===1){this.endSent=true;this.sendControl({type:'end'});}}
  end(){
    if(this.ended)return Promise.resolve();if(this.failure)return Promise.reject(this.failure);if(this.closed)return Promise.reject(new Error('音轨已关闭。'));if(this.endPromise)return this.endPromise;
    this.ending=true;clearTimeout(this.renewSchedule);if(!this.repair)clearTimeout(this.expiryTimer);this.notify('onState',{state:'draining'});
    this.endPromise=new Promise((resolve,reject)=>{this.endResolve=resolve;this.endReject=reject;this.endTimer=setTimeout(()=>this.fail(new Error('尾段处理未确认，请刷新会话查看缺口与结果。')),180000);});
    this.pump();return this.endPromise;
  }
  fail(error){
    if(this.failure||this.ended||this.closed)return this.failure||error;
    this.failure=error;this.token=null;this.cleanup();this.settleConnect?.(error);this.endReject?.(error);
    this.pending=[];this.unacked.clear();this.totalBufferedSamples=0;
    this.notify('onState',{state:'error',error});try{this.onError(error);}catch{}
    if(this.socket&&this.socket.readyState<2){try{this.socket.close(4000,'stream interrupted');}catch{}}return error;
  }
  cleanup(){clearInterval(this.heartbeat);clearInterval(this.pumpTimer);for(const name of ['connectTimer','endTimer','expiryTimer','renewTimer','renewSchedule','repairTimer'])clearTimeout(this[name]);this.repairTimer=null;this.repair=null;}
  close(){
    if(this.closed)return;this.closed=true;this.token=null;this.cleanup();const e=new Error('音轨已关闭。');this.settleConnect?.(e);this.endReject?.(e);
    this.pending=[];this.unacked.clear();this.totalBufferedSamples=0;if(this.socket&&this.socket.readyState<2){try{this.socket.close(1000,'client closed');}catch{}}
  }
}
