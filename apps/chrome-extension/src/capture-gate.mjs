// Stop-first NEW-TRACK admission policy only; no source, storage or import-time IO.
export const CAPTURE_GATE_ERRORS=Object.freeze(['gate_failed','gate_cancelled','gate_busy','gate_login_required','gate_scope_changed','gate_permission_required','gate_forbidden','gate_expired','gate_invalid_request','gate_invalid_response','gate_too_large','gate_timeout','gate_conflict','gate_reload_required']);
const MAX=Number.MAX_SAFE_INTEGER,MAX_BYTES=128*1024,BODY_BYTES=4096;
const error=code=>Object.assign(new Error(code),{code});
const safe=problem=>error(CAPTURE_GATE_ERRORS.includes(problem?.code)?problem.code:'gate_failed');
const id=value=>typeof value==='string'&&value.length>=1&&value.length<=128&&!/[^A-Za-z0-9_-]/.test(value);
const requestId=value=>id(value)&&value.length>=16;
const integer=(value,max=MAX)=>typeof value==='number'&&Number.isSafeInteger(value)&&value>=0&&value<=max;
const own=(value,key)=>Object.hasOwn(value,key);
export function validateCaptureGate(value,sessionId){
  const keys=['session_id','paused','version','scope','requires_explicit_start','applies_after_all_tracks_ended'];
  if(!id(sessionId)||!value||typeof value!=='object'||Array.isArray(value)||![Object.prototype,null].includes(Object.getPrototypeOf(value))||Object.keys(value).length!==keys.length||keys.some(key=>!own(value,key))||value.session_id!==sessionId||typeof value.paused!=='boolean'||!integer(value.version)||value.scope!=='new_tracks_only'||value.requires_explicit_start!==true||value.applies_after_all_tracks_ended!==true)throw error('gate_invalid_response');
  return {session_id:sessionId,paused:value.paused,version:value.version,scope:'new_tracks_only',requires_explicit_start:true,applies_after_all_tracks_ended:true};
}
function validRequest(value){
  if(!value||!requestId(value.clientRequestId))return false;
  const fields={'captureGate.load':['clientRequestId'],'captureGate.save':['clientRequestId','loadToken','paused','expectedVersion','confirmed'],'captureGate.cancel':['clientRequestId','loadToken']}[value.type];
  if(!fields||Object.keys(value).some(key=>!['channel','target','type',...fields].includes(key)))return false;
  if(value.type==='captureGate.load')return true;
  if(value.type==='captureGate.cancel')return !own(value,'loadToken')||requestId(value.loadToken);
  return requestId(value.loadToken)&&typeof value.paused==='boolean'&&integer(value.expectedVersion,MAX-1)&&value.confirmed===true;
}
const sameContext=(a,b)=>a.base===b.base&&a.auth.base===b.auth.base&&a.auth.token===b.auth.token&&a.auth.generation===b.auth.generation&&a.auth.expiresAt===b.auth.expiresAt&&a.auth.userId===b.auth.userId&&a.auth.tenantId===b.auth.tenantId&&a.tenantId===b.tenantId&&a.sessionId===b.sessionId;
// A separate memory-only ticket: ordinary metadata/caption polling does not consume it.
export function createCaptureGate({fetcher,capture,guard,identity,credentialIdentity,unauthorized,denied,accepted}){
  let nonce=0,inflight=null,baseline=null,timer=null;const controllers=new Set(),readers=new Set();
  function clearBaseline(){if(timer!==null){clearTimeout(timer);timer=null;}baseline=null;}
  function invalidate(){nonce++;clearBaseline();for(const c of controllers)c.abort();for(const r of readers)try{void Promise.resolve(r.cancel()).catch(()=>{});}catch{}inflight=null;}
  function check(op){if(inflight!==op||op.nonce!==nonce)throw error('gate_cancelled');if(op.expiresAtMs<=Date.now())throw error('gate_expired');}
  async function current(op){check(op);await guard(op.context);check(op);}
  async function json(op,body){
    if(body!==undefined&&(typeof body!=='string'||new TextEncoder().encode(body).byteLength>BODY_BYTES))throw error('gate_too_large');
    await current(op);const controller=new AbortController();controllers.add(controller);let reader,response,timeout,timedOut=false,used=0,parts=[];
    const cancel=()=>{controller.abort();try{void Promise.resolve(reader?.cancel()).catch(()=>{});}catch{}};
    const deadline=new Promise((_,reject)=>{timeout=setTimeout(()=>{timedOut=true;cancel();reject(error('gate_timeout'));},12000);});
    const work=(async()=>{
      const path='/v1/sessions/'+encodeURIComponent(op.context.sessionId)+'/capture-gate';
      response=await fetcher(op.context.base+path,{method:body===undefined?'GET':'POST',credentials:'omit',redirect:'error',cache:'no-store',signal:controller.signal,headers:{Accept:'application/json',Authorization:'Bearer '+op.context.auth.token,...(body===undefined?{}:{'Content-Type':'application/json'})},...(body===undefined?{}:{body})});
      // Status-first security fences intentionally precede cancellation, timeout and body.
      // 401 belongs to the account credential; resource denials need selected tenant+SID.
      if(response?.status===401){if(!await credentialIdentity(op.context))throw error('gate_scope_changed');const applied=await unauthorized(op.context);throw error(applied?'gate_login_required':'gate_scope_changed');}
      if(!await identity(op.context))throw error('gate_scope_changed');
      if([403,404,410].includes(response?.status)){const applied=await denied(op.context);throw error(applied?(response.status===403?'gate_forbidden':response.status===410?'gate_expired':'gate_scope_changed'):'gate_scope_changed');}
      await current(op);if(timedOut)throw error('gate_timeout');
      if(response?.status===409)throw error('gate_conflict');if(response?.status!==200||response.ok!==true)throw error(response?.status===413?'gate_too_large':'gate_failed');
      if(typeof response.headers?.get!=='function')throw error('gate_invalid_response');
      const type=response.headers.get('Content-Type'),encoding=response.headers.get('Content-Encoding'),rawLength=response.headers.get('Content-Length');
      if(typeof type!=='string'||/[\r\n\u2028\u2029]/.test(type)||!/^application\/json(?:;[ \t]*charset=(?:utf-8|"utf-8"))?$/i.test(type)||encoding!==null&&(typeof encoding!=='string'||encoding.toLowerCase()!=='identity'))throw error('gate_invalid_response');
      if(rawLength!==null&&(typeof rawLength!=='string'||!/^(0|[1-9][0-9]*)$/.test(rawLength)||/[^0-9]/.test(rawLength)||!integer(Number(rawLength))))throw error('gate_invalid_response');
      const length=rawLength===null?null:Number(rawLength);if(length>MAX_BYTES)throw error('gate_too_large');
      if(typeof response.body?.getReader!=='function')throw error('gate_invalid_response');reader=response.body.getReader();readers.add(reader);const decoder=new TextDecoder('utf-8',{fatal:true});
      while(true){const part=await reader.read();await current(op);if(timedOut)throw error('gate_timeout');if(part.done)break;if(!(part.value instanceof Uint8Array))throw error('gate_invalid_response');used+=part.value.byteLength;if(used>MAX_BYTES)throw error('gate_too_large');if(length!==null&&used>length)throw error('gate_invalid_response');try{parts.push(decoder.decode(part.value,{stream:true}));}catch{throw error('gate_invalid_response');}}
      try{parts.push(decoder.decode());}catch{throw error('gate_invalid_response');}if(length!==null&&used!==length)throw error('gate_invalid_response');await current(op);try{return JSON.parse(parts.join(''));}catch{throw error('gate_invalid_response');}
    })();
    void work.catch(()=>{cancel();if(!reader)try{void Promise.resolve(response?.body?.cancel()).catch(()=>{});}catch{}});
    try{return await Promise.race([work,deadline]);}catch(problem){cancel();throw safe(problem);}finally{clearTimeout(timeout);parts=[];controllers.delete(controller);readers.delete(reader);try{reader?.releaseLock();}catch{}if(!reader)try{void Promise.resolve(response?.body?.cancel()).catch(()=>{});}catch{}}
  }
  async function run(value){
    if(!validRequest(value))throw error('gate_invalid_request');if(inflight)throw error('gate_busy');
    const saving=value.type==='captureGate.save';let found,serialized;
    // Reject old/wrong token and mismatched version BEFORE touching a newer baseline.
    if(saving){found=baseline;if(!found||found.blocked||found.loadToken!==value.loadToken||found.expiresAtMs<=Date.now()||found.document.version!==value.expectedVersion)throw error('gate_reload_required');serialized=JSON.stringify({expected_version:value.expectedVersion,paused:value.paused,confirmed:true});if(new TextEncoder().encode(serialized).byteLength>BODY_BYTES)throw error('gate_too_large');}
    const op={nonce:++nonce,clientRequestId:value.clientRequestId,loadToken:value.loadToken,context:null,expiresAtMs:Date.now()+300000};inflight=op;if(!saving)clearBaseline();
    try{
      op.context=await capture(saving);op.expiresAtMs=Math.min(op.expiresAtMs,op.context.auth.expiresAt,op.context.contentExpiresAtMs,saving?found.expiresAtMs:Infinity);await current(op);
      if(saving&&!sameContext(found.context,op.context))throw error('gate_reload_required');
      // Once POST can be dispatched it is never replayed, including uncertain results.
      if(saving)found.blocked=true;
      const document=validateCaptureGate(await json(op,saving?serialized:undefined),op.context.sessionId);await current(op);
      if(saving&&(document.version!==value.expectedVersion+1||document.paused!==value.paused))throw error('gate_invalid_response');
      const sessionId=op.context.sessionId,tenantId=op.context.tenantId;
      if(saving){await accepted(op.context,document);await current(op);return {clientRequestId:value.clientRequestId,loadToken:value.loadToken,sessionId,tenantId,document};}
      const loadToken=globalThis.crypto.randomUUID();if(!requestId(loadToken))throw error('gate_failed');const expiresAtMs=op.expiresAtMs;await current(op);
      baseline={loadToken,clientRequestId:value.clientRequestId,context:structuredClone(op.context),document:Object.freeze({...document}),expiresAtMs,blocked:false};
      timer=setTimeout(()=>{if(baseline?.loadToken===loadToken)clearBaseline();},Math.max(0,expiresAtMs-Date.now()));timer.unref?.();
      return {clientRequestId:value.clientRequestId,loadToken,sessionId,tenantId,expiresAtMs,document};
    }catch(problem){if(!saving&&inflight===op)clearBaseline();throw safe(problem);}finally{if(inflight===op)inflight=null;}
  }
  function cancel(value){
    if(!validRequest(value))throw error('gate_invalid_request');
    const active=inflight,owned=active?active.clientRequestId===value.clientRequestId&&(value.loadToken===undefined||active.loadToken===value.loadToken):baseline?.clientRequestId===value.clientRequestId&&(value.loadToken===undefined||baseline.loadToken===value.loadToken);
    if(owned)invalidate();return {cancelled:!!owned};
  }
  return {handle:value=>value.type==='captureGate.cancel'?Promise.resolve(cancel(value)):run(value),invalidate,get busy(){return inflight!==null;}};
}
