// Memory-only, bounded transcript handoff. This module never writes files or storage.
export const EXPORT_MAX_BYTES=8*1024*1024,EXPORT_CHUNK_BYTES=32768;
export const EXPORT_MIMES=Object.freeze({txt:'text/plain',json:'application/json',srt:'application/x-subrip',vtt:'text/vtt'});
export const EXPORT_ERRORS=Object.freeze(['export_failed','export_cancelled','export_busy','export_selection_required','export_scope_changed','export_login_required','export_permission_required','export_forbidden','export_content_expired','export_invalid_response','export_too_large','export_timeout','export_receipt_invalid','export_receipt_expired','export_permit_invalid','export_permit_expired','export_offset_invalid','export_incomplete']);
const error=code=>Object.assign(new Error(code),{code});
const safe=problem=>error(EXPORT_ERRORS.includes(problem?.code)?problem.code:'export_failed');
const expiry=value=>value===null?Infinity:typeof value==='number'&&Number.isFinite(value)&&value>=0&&value<=Number.MAX_SAFE_INTEGER?Math.min(Number.MAX_SAFE_INTEGER,Math.floor(value*1000)):NaN;
const wipe=bytes=>{try{bytes?.fill(0);}catch{}};
const base64=bytes=>{const alphabet='ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';let out='';for(let i=0;i<bytes.length;i+=3){const a=bytes[i],b=bytes[i+1],c=bytes[i+2],n=(a<<16)|((b??0)<<8)|(c??0);out+=alphabet[n>>>18]+alphabet[(n>>>12)&63]+(b===undefined?'=':alphabet[(n>>>6)&63])+(c===undefined?'=':alphabet[n&63]);}return out;};
const uuid=()=>{const id=globalThis.crypto.randomUUID();if(typeof id!=='string'||(id.length<16||id.length>128||/[^A-Za-z0-9_-]/.test(id)))throw error('export_failed');return id;};
function header(response,name){if(typeof response.headers?.get!=='function')throw error('export_invalid_response');return response.headers.get(name);}
function headers(response,mime){
  const type=header(response,'Content-Type'),encoding=header(response,'Content-Encoding'),length=header(response,'Content-Length');
  // No comma folding, non-UTF8 charset, or unrecognized parameters are accepted.
  if(typeof type!=='string'||/[\r\n\u2028\u2029]/.test(type)||!new RegExp('^'+mime+'(?:;[ \t]*charset=(?:utf-8|"utf-8"))?$','i').test(type))throw error('export_invalid_response');
  if(encoding!==null&&encoding.toLowerCase()!=='identity')throw error('export_invalid_response');
  if(length!==null&&((/[^0-9]/.test(length)||!/^(0|[1-9][0-9]*)$/.test(length))||!Number.isSafeInteger(Number(length))))throw error('export_invalid_response');
  if(length!==null&&Number(length)>EXPORT_MAX_BYTES)throw error('export_too_large');
  return length===null?null:Number(length);
}
function authority(value,context){
  if(!value||typeof value!=='object'||Array.isArray(value)||value.id!==context.sessionId||value.tenant_id!==context.tenantId)throw error('export_scope_changed');
  if(value.permissions?.read!==true||value.permissions?.export!==true)throw error('export_forbidden');
  if(!Object.hasOwn(value,'expires_at'))throw error('export_invalid_response');
  const until=expiry(value.expires_at);if(Number.isNaN(until))throw error('export_invalid_response');
  if(until<=Date.now()||['deleted','expired','unavailable','failed'].includes(value.state))throw error('export_content_expired');
  return until;
}
export function createTranscriptExporter({fetcher,capture,guard,syncWorkspace,unauthorized,denied}){
  let nonce=0,receipt=null,preparing=null,timer=null;
  const readers=new Set(),controllers=new Set(),scrubbers=new Set();
  function invalidate(){
    nonce++;if(timer!==null){clearTimeout(timer);timer=null;}
    for(const scrub of scrubbers)scrub();
    for(const controller of controllers)controller.abort();
    for(const reader of readers){try{void Promise.resolve(reader.cancel()).catch(()=>{});}catch{}}
    wipe(preparing?.bytes);wipe(receipt?.payload);if(receipt)receipt.permit=null;
    preparing=null;receipt=null;
  }
  function check(op){
    if(op.nonce!==nonce)throw error('export_cancelled');
    if(Date.now()>=op.expiresAtMs)throw error('export_receipt_expired');
  }
  async function current(op){check(op);await guard(op.context);check(op);}
  async function request(op,path,mime,{version=false}={}){
    await current(op);
    const controller=new AbortController();controllers.add(controller);let reader,response,buffer=new Uint8Array(0),used=0,timeout,expired=false;
    const scrub=()=>wipe(buffer);scrubbers.add(scrub);
    const cancel=()=>{controller.abort();try{void Promise.resolve(reader?.cancel()).catch(()=>{});}catch{}};
    const deadline=new Promise((_,reject)=>{timeout=setTimeout(()=>{expired=true;cancel();reject(error('export_timeout'));},12000);});
    const work=(async()=>{
      response=await fetcher(op.context.base+path,{method:'GET',credentials:'omit',redirect:'error',cache:'no-store',signal:controller.signal,headers:{Accept:mime,Authorization:'Bearer '+op.context.auth.token}});
      // A current credential's 401 is authoritative even after export cancellation.
      // Do not decode ANY body (or consult the export nonce) before revoking it.
      if(response?.status===401){const revoked=await unauthorized(op.context);throw error(revoked?'export_login_required':'export_cancelled');}
      await current(op);if(expired)throw error('export_timeout');
      if([403,404,410].includes(response?.status)){await denied(op.context);await current(op);}
      if(response?.status!==200||response.ok!==true)throw error(response?.status===403?'export_forbidden':[404,410].includes(response?.status)?'export_content_expired':response?.status===413?'export_too_large':'export_failed');
      const length=headers(response,mime),resultVersion=version?header(response,'X-Result-Version'):null;
      if(version&&(typeof resultVersion!=='string'||resultVersion.length!==64||/[^a-f0-9]/.test(resultVersion)))throw error('export_invalid_response');
      if(typeof response.body?.getReader!=='function')throw error('export_invalid_response');
      reader=response.body.getReader();readers.add(reader);const decoder=new TextDecoder('utf-8',{fatal:true});
      while(true){
        const part=await reader.read();await current(op);if(expired)throw error('export_timeout');
        if(part.done)break;
        if(!(part.value instanceof Uint8Array))throw error('export_invalid_response');
        const next=used+part.value.byteLength;if(next>EXPORT_MAX_BYTES)throw error('export_too_large');
        if(length!==null&&next>length)throw error('export_invalid_response');
        if(next>buffer.length){const larger=new Uint8Array(Math.min(EXPORT_MAX_BYTES,Math.max(next,Math.max(4096,buffer.length*2))));larger.set(buffer.subarray(0,used));wipe(buffer);buffer=larger;}
        buffer.set(part.value,used);used=next;
        try{decoder.decode(part.value,{stream:true});}catch{throw error('export_invalid_response');}
      }
      try{decoder.decode();}catch{throw error('export_invalid_response');}
      if(length!==null&&used!==length)throw error('export_invalid_response');
      await current(op);if(expired)throw error('export_timeout');
      const bytes=buffer.slice(0,used);return {bytes,resultVersion};
    })();
    void work.catch(()=>{cancel();if(!reader)try{void Promise.resolve(response?.body?.cancel()).catch(()=>{});}catch{}});
    try{return await Promise.race([work,deadline]);}
    catch(problem){cancel();throw safe(problem);}
    finally{clearTimeout(timeout);scrubbers.delete(scrub);controllers.delete(controller);readers.delete(reader);wipe(buffer);try{reader?.releaseLock();}catch{}if(!reader)try{void Promise.resolve(response?.body?.cancel()).catch(()=>{});}catch{}}
  }
  async function json(op,path){
    const {bytes}=await request(op,path,'application/json');
    try{const value=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));await current(op);return value;}
    catch(problem){throw EXPORT_ERRORS.includes(problem?.code)?problem:error('export_invalid_response');}
    finally{wipe(bytes);}
  }
  async function fresh(op){
    await current(op);await syncWorkspace(op.context,path=>json(op,path));await current(op);
    const snapshot=await json(op,'/v1/sessions/'+encodeURIComponent(op.context.sessionId));await current(op);
    return authority(snapshot,op.context);
  }
  function publicMeta(value){const {receiptId,clientRequestId,sessionId,tenantId,format,edition,mime,filename,bytes,payloadSha256,resultVersion,expiresAtMs}=value;return {receiptId,clientRequestId,sessionId,tenantId,format,edition,mime,filename,bytes,payloadSha256,resultVersion,expiresAtMs};}
  async function prepare(value){
    invalidate();const op={nonce,clientRequestId:value.clientRequestId,expiresAtMs:Date.now()+60000,context:null,bytes:null};preparing=op;
    timer=setTimeout(()=>{if(preparing===op||receipt?.nonce===op.nonce)invalidate();},60000);timer.unref?.();
    try{
      op.context=await capture();await current(op);
      const before=await fresh(op);await current(op);
      const {bytes,resultVersion}=await request(op,'/v1/sessions/'+encodeURIComponent(op.context.sessionId)+'/transcript/export?format='+value.format+'&edition='+value.edition,EXPORT_MIMES[value.format],{version:true});
      op.bytes=bytes;await current(op);
      const digest=await globalThis.crypto.subtle.digest('SHA-256',bytes);await current(op);
      const payloadSha256=Array.from(new Uint8Array(digest),part=>part.toString(16).padStart(2,'0')).join('');
      const after=await fresh(op);await current(op);
      receipt={nonce:op.nonce,context:op.context,payload:bytes,contentUntilMs:Math.min(before,after),permit:null,readOffset:0,readDone:false,locked:false,receiptId:uuid(),clientRequestId:value.clientRequestId,sessionId:op.context.sessionId,tenantId:op.context.tenantId,format:value.format,edition:value.edition,mime:EXPORT_MIMES[value.format],filename:'transcript-'+op.context.sessionId+'-'+value.edition+'.'+value.format,bytes:bytes.byteLength,payloadSha256,resultVersion,expiresAtMs:op.expiresAtMs};
      preparing=null;op.bytes=null;return publicMeta(receipt);
    }catch(problem){wipe(op.bytes);if(preparing===op)invalidate();throw safe(problem);}
  }
  function matched(value){
    const found=receipt;if(!found||found.receiptId!==value.receiptId||found.clientRequestId!==value.clientRequestId)throw error('export_receipt_invalid');
    if(found.locked)throw error('export_busy');return found;
  }
  function permit(found,value){
    if(!found.permit||found.permit.id!==value.permitId)throw error('export_permit_invalid');
    if(found.permit.until<=Date.now())throw error('export_permit_expired');
  }
  function deadline(found){return Math.min(Date.now()+5000,found.expiresAtMs,found.contentUntilMs,found.context.auth.expiresAt);}
  async function use(value,work){
    const found=matched(value),op={nonce:found.nonce,context:found.context,expiresAtMs:found.expiresAtMs};found.locked=true;
    try{await current(op);if(found.contentUntilMs<=Date.now())throw error('export_content_expired');return await work(found,op);}
    catch(problem){if(receipt===found)invalidate();throw safe(problem);}
    finally{if(receipt===found)found.locked=false;}
  }
  async function authorize(value){return use(value,async(found,op)=>{
    found.permit=null;found.contentUntilMs=Math.min(found.contentUntilMs,await fresh(op));await current(op);
    const until=deadline(found);if(until<=Date.now())throw error('export_content_expired');
    found.permit={id:uuid(),until};found.readOffset=0;found.readDone=false;
    return {receiptId:found.receiptId,permitId:found.permit.id,authorizedUntilMs:until};
  });}
  async function chunk(value){return use(value,async(found,op)=>{
    permit(found,value);await current(op);permit(found,value);
    if(found.readDone||value.offset!==found.readOffset)throw error('export_offset_invalid');
    const nextOffset=Math.min(found.bytes,value.offset+EXPORT_CHUNK_BYTES),encoded=base64(found.payload.subarray(value.offset,nextOffset));
    check(op);permit(found,value);found.readOffset=nextOffset;found.readDone=nextOffset===found.bytes;
    return {receiptId:found.receiptId,permitId:found.permit.id,offset:value.offset,nextOffset,totalBytes:found.bytes,base64:encoded,done:found.readDone};
  });}
  async function commit(value){return use(value,async(found,op)=>{
    permit(found,value);if(!found.readDone||found.readOffset!==found.bytes)throw error('export_incomplete');
    found.contentUntilMs=Math.min(found.contentUntilMs,await fresh(op));await current(op);permit(found,value);
    const authorizedUntilMs=Math.min(deadline(found),found.permit.until);if(authorizedUntilMs<=Date.now())throw error('export_permit_expired');
    const {receiptId,sessionId,tenantId,format,edition,mime,filename,bytes,payloadSha256,resultVersion}=publicMeta(found),result={receiptId,permitId:found.permit.id,sessionId,tenantId,format,edition,mime,filename,bytes,payloadSha256,resultVersion,authorizedUntilMs};
    invalidate();return result;
  });}
  function cancel(value){
    const match=preparing?.clientRequestId===value.clientRequestId&&value.receiptId===undefined||receipt?.clientRequestId===value.clientRequestId&&(value.receiptId===undefined||receipt.receiptId===value.receiptId);
    if(match)invalidate();return {cancelled:!!match};
  }
  async function handle(value){if(value.type==='export.cancel')return cancel(value);if(value.type==='export.prepare')return prepare(value);if(value.type==='export.authorize')return authorize(value);if(value.type==='export.chunk')return chunk(value);if(value.type==='export.commit')return commit(value);throw error('export_failed');}
  return {handle,invalidate};
}
