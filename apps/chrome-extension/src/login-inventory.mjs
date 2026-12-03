// Account credential inventory only. Importing this module has no side effects.
export const LOGIN_ERRORS=Object.freeze(['login_failed','login_cancelled','login_busy','login_required','login_scope_changed','login_invalid_request','login_invalid_response','login_too_large','login_timeout','login_conflict','login_not_found','login_wrong_password','login_reload_required']);
const MAX_BYTES=256*1024,BODY_BYTES=65536,MAX_TIME=253402300799;
const error=code=>Object.assign(new Error(code),{code});
const safe=problem=>error(LOGIN_ERRORS.includes(problem?.code)?problem.code:'login_failed');
const id=value=>typeof value==='string'&&value.length>=1&&value.length<=128&&!/[^A-Za-z0-9_-]/.test(value);
const requestId=value=>id(value)&&value.length>=16;
const own=(value,key)=>Object.hasOwn(value,key);
function exact(value,keys,code='login_invalid_response'){
  if(!value||typeof value!=='object'||Array.isArray(value)||![Object.prototype,null].includes(Object.getPrototypeOf(value))||Object.keys(value).length!==keys.length||keys.some(key=>!own(value,key)))throw error(code);
  return value;
}
export function validLoginPassword(value){
  if(typeof value!=='string'||!value.trim()||/[\p{Cc}\p{Cs}]/u.test(value)||[...value].length>1024)return false;
  return new TextEncoder().encode(value).byteLength<=4096;
}
export function validateLoginPage(value,after){
  exact(value,['logins','limit','next_after','scope','device_identity']);
  if(after!==undefined&&!id(after)||value.limit!==50||value.scope!=='account_credentials'||value.device_identity!=='not_attested'||!Array.isArray(value.logins)||value.logins.length>50)throw error('login_invalid_response');
  let previous=after??'',current=0;
  const logins=Array.from({length:value.logins.length},(_,index)=>{
    if(!own(value.logins,index))throw error('login_invalid_response');
    const row=exact(value.logins[index],['login_id','kind','created_at','expires_at','is_current']);
    if(!id(row.login_id)||row.login_id<=previous||!['cookie','bearer'].includes(row.kind)||typeof row.expires_at!=='number'||!Number.isFinite(row.expires_at)||row.expires_at<=0||row.expires_at>MAX_TIME||row.created_at!==null&&(typeof row.created_at!=='number'||!Number.isFinite(row.created_at)||row.created_at<0||row.created_at>row.expires_at)||typeof row.is_current!=='boolean'||row.is_current&&++current>1)throw error('login_invalid_response');
    previous=row.login_id;
    return {login_id:row.login_id,kind:row.kind,created_at:row.created_at,expires_at:row.expires_at,is_current:row.is_current};
  });
  if(value.next_after!==null&&(!id(value.next_after)||logins.length!==50||value.next_after!==previous))throw error('login_invalid_response');
  return {logins,limit:50,next_after:value.next_after,scope:'account_credentials',device_identity:'not_attested'};
}
export function validateLoginRevocation(value,loginId,isCurrent){
  exact(value,['ok','revoked_login_id','requires_login','revoked_tracks','scope']);
  if(!id(loginId)||typeof isCurrent!=='boolean'||value.ok!==true||value.revoked_login_id!==loginId||typeof value.requires_login!=='boolean'||value.requires_login!==isCurrent||!Number.isSafeInteger(value.revoked_tracks)||value.revoked_tracks<0||value.scope!=='selected_credential_only')throw error('login_invalid_response');
  return {ok:true,revoked_login_id:loginId,requires_login:isCurrent,revoked_tracks:value.revoked_tracks,scope:'selected_credential_only'};
}
function validRequest(value){
  if(!value||!requestId(value.clientRequestId))return false;
  const fields={'login.list':['clientRequestId','after'],'login.revoke':['clientRequestId','loadToken','loginId','currentPassword','confirmed'],'login.cancel':['clientRequestId','loadToken']}[value.type];
  if(!fields||Object.keys(value).some(key=>!['channel','target','type',...fields].includes(key)))return false;
  if(value.type==='login.list')return !own(value,'after')||id(value.after);
  if(value.type==='login.cancel')return !own(value,'loadToken')||requestId(value.loadToken);
  return requestId(value.loadToken)&&id(value.loginId)&&value.confirmed===true&&validLoginPassword(value.currentPassword);
}
const sameContext=(a,b)=>a.base===b.base&&a.auth.base===b.auth.base&&a.auth.token===b.auth.token&&a.auth.generation===b.auth.generation&&a.auth.expiresAt===b.auth.expiresAt&&a.auth.userId===b.auth.userId&&a.auth.tenantId===b.auth.tenantId;
// Host credential identity deliberately ignores cancellation and selected resources.
export function createLoginInventory({fetcher,capture,guard,credentialIdentity,unauthorized}){
  let nonce=0,inflight=null,baseline=null,timer=null;const transfers=new Set();
  function clearBaseline(){if(timer!==null){clearTimeout(timer);timer=null;}baseline=null;}
  function cancelTransfer(transfer){transfer.controller.abort();try{void Promise.resolve(transfer.reader?.cancel()).catch(()=>{});}catch{}}
  function invalidate(){nonce++;clearBaseline();for(const transfer of transfers)if(!transfer.self)cancelTransfer(transfer);inflight=null;}
  function check(op){if(inflight!==op||op.nonce!==nonce)throw error('login_cancelled');if(op.expiresAtMs<=Date.now())throw error('login_reload_required');}
  async function current(op){check(op);await guard(op.context);check(op);}
  async function identity(op){if(!await credentialIdentity(op.context))throw error('login_scope_changed');}
  async function json(op,path,{body,project,self=false}={}){
    if(body!==undefined&&(typeof body!=='string'||new TextEncoder().encode(body).byteLength>BODY_BYTES))throw error('login_too_large');
    if(path!=='/v1/auth/logins?limit=50'+(op.after===undefined?'':'&after='+encodeURIComponent(op.after))&&path!=='/v1/auth/logins/revoke'||body!==undefined&&path!=='/v1/auth/logins/revoke')throw error('login_invalid_request');
    await current(op);const transfer={controller:new AbortController(),reader:null,self};transfers.add(transfer);let response,timeout,timedOut=false,used=0,parts=[];
    const cancel=()=>cancelTransfer(transfer);
    const deadline=new Promise((_,reject)=>{timeout=setTimeout(()=>{timedOut=true;cancel();reject(error('login_timeout'));},12000);});
    const work=(async()=>{
      // A POST consumes its loaded capability even when transport becomes uncertain.
      if(body!==undefined)clearBaseline();
      response=await fetcher(op.context.base+path,{method:body===undefined?'GET':'POST',credentials:'omit',redirect:'error',cache:'no-store',signal:transfer.controller.signal,headers:{Accept:'application/json',Authorization:'Bearer '+op.context.auth.token,...(body===undefined?{}:{'Content-Type':'application/json'})},...(body===undefined?{}:{body})});
      if(response?.status===401){await identity(op);const applied=await unauthorized(op.context);throw error(applied?'login_required':'login_scope_changed');}
      await identity(op);
      // A valid self receipt may arrive after Cancel or a later operation. Parse it
      // under the captured full credential, before consulting the operation nonce.
      if(!(self&&response?.status===200))await current(op);
      if(timedOut)throw error('login_timeout');
      if(response?.status!==200||response.ok!==true)throw error(({403:'login_wrong_password',404:'login_not_found',409:'login_conflict',413:'login_too_large'})[response?.status]??'login_failed');
      if(typeof response.headers?.get!=='function')throw error('login_invalid_response');
      const type=response.headers.get('Content-Type'),encoding=response.headers.get('Content-Encoding'),rawLength=response.headers.get('Content-Length');
      if(typeof type!=='string'||/[\r\n\u2028\u2029]/.test(type)||!/^application\/json(?:;[ \t]*charset=(?:utf-8|"utf-8"))?$/i.test(type)||encoding!==null&&(typeof encoding!=='string'||encoding.toLowerCase()!=='identity'))throw error('login_invalid_response');
      if(rawLength!==null&&(typeof rawLength!=='string'||!/^(0|[1-9][0-9]*)$/.test(rawLength)||/[^0-9]/.test(rawLength)||!Number.isSafeInteger(Number(rawLength))))throw error('login_invalid_response');
      const length=rawLength===null?null:Number(rawLength);if(length>MAX_BYTES)throw error('login_too_large');
      if(typeof response.body?.getReader!=='function')throw error('login_invalid_response');transfer.reader=response.body.getReader();const decoder=new TextDecoder('utf-8',{fatal:true});
      while(true){
        const part=await transfer.reader.read();if(self)await identity(op);else await current(op);if(timedOut)throw error('login_timeout');if(part.done)break;
        if(!(part.value instanceof Uint8Array))throw error('login_invalid_response');used+=part.value.byteLength;if(used>MAX_BYTES)throw error('login_too_large');if(length!==null&&used>length)throw error('login_invalid_response');
        try{parts.push(decoder.decode(part.value,{stream:true}));}catch{throw error('login_invalid_response');}
      }
      try{parts.push(decoder.decode());}catch{throw error('login_invalid_response');}if(length!==null&&used!==length)throw error('login_invalid_response');
      let raw;try{raw=JSON.parse(parts.join(''));}catch{throw error('login_invalid_response');}const result=project(raw);
      if(self){await identity(op);if(!await unauthorized(op.context))throw error('login_scope_changed');return result;}
      await current(op);return result;
    })();
    void work.catch(()=>{cancel();if(!transfer.reader)try{void Promise.resolve(response?.body?.cancel()).catch(()=>{});}catch{}});
    try{return await Promise.race([work,deadline]);}catch(problem){cancel();throw safe(problem);}finally{clearTimeout(timeout);body=undefined;parts=[];transfers.delete(transfer);try{transfer.reader?.releaseLock();}catch{}if(!transfer.reader)try{void Promise.resolve(response?.body?.cancel()).catch(()=>{});}catch{}}
  }
  async function run(value){
    if(!validRequest(value))throw error('login_invalid_request');if(inflight)throw error('login_busy');
    const saving=value.type==='login.revoke',found=baseline,clientRequestId=value.clientRequestId,loadToken=value.loadToken,loginId=value.loginId,after=value.after;let body,row;
    if(saving){
      // Never let an old token or arbitrary ID clear a newer loaded page.
      if(!found||found.loadToken!==loadToken||found.expiresAtMs<=Date.now()||!found.rows.has(loginId))throw error('login_reload_required');
      row=found.rows.get(loginId);body=JSON.stringify({login_id:loginId,current_password:value.currentPassword,confirmed:true});if(new TextEncoder().encode(body).byteLength>BODY_BYTES)throw error('login_too_large');
    }
    value=null;const op={nonce:++nonce,clientRequestId,loadToken,after,context:null,expiresAtMs:Date.now()+300000};inflight=op;if(!saving)clearBaseline();
    try{
      op.context=await capture();await current(op);op.expiresAtMs=Math.min(op.expiresAtMs,op.context.auth.expiresAt,saving?found.expiresAtMs:Infinity);
      if(saving&&!sameContext(found.context,op.context))throw error('login_reload_required');
      if(saving){const result=await json(op,'/v1/auth/logins/revoke',{body,self:row,project:raw=>validateLoginRevocation(raw,loginId,row)});return {clientRequestId,loadToken,result};}
      const page=await json(op,'/v1/auth/logins?limit=50'+(after===undefined?'':'&after='+encodeURIComponent(after)),{project:raw=>validateLoginPage(raw,after)});await current(op);
      const token=globalThis.crypto.randomUUID();if(!requestId(token))throw error('login_failed');const expiresAtMs=op.expiresAtMs;
      baseline={loadToken:token,clientRequestId,expiresAtMs,context:structuredClone(op.context),rows:new Map(page.logins.map(row=>[row.login_id,row.is_current]))};
      timer=setTimeout(()=>{if(baseline?.loadToken===token)clearBaseline();},Math.max(0,expiresAtMs-Date.now()));timer.unref?.();
      return {clientRequestId,loadToken:token,expiresAtMs,page};
    }catch(problem){throw safe(problem);}finally{body=undefined;if(inflight===op)inflight=null;}
  }
  function cancel(value){
    if(!validRequest(value))throw error('login_invalid_request');
    const active=inflight,owned=active?active.clientRequestId===value.clientRequestId&&(value.loadToken===undefined||active.loadToken===value.loadToken):baseline?.clientRequestId===value.clientRequestId&&(value.loadToken===undefined||baseline.loadToken===value.loadToken);
    if(owned)invalidate();return {cancelled:!!owned};
  }
  return {handle:value=>value.type==='login.cancel'?cancel(value):run(value),invalidate,get busy(){return inflight!==null;}};
}
