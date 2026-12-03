import {validateRolePage,rolePagePath} from './role-pages.mjs';
// Session-owner policy documents and a dedicated bounded memory-only capability.
// No storage, DOM, network, or timers run when this module is imported.
export const MANAGEMENT_ERRORS=Object.freeze(['manage_failed','manage_cancelled','manage_busy','manage_login_required','manage_scope_changed','manage_selection_required','manage_permission_required','manage_forbidden','manage_expired','manage_invalid_response','manage_invalid_request','manage_too_large','manage_timeout','manage_conflict','manage_reload_required']);
const MAX=Number.MAX_SAFE_INTEGER,MAX_BYTES=1024*1024,BODY_BYTES=65536;
const error=code=>Object.assign(new Error(code),{code});
const safe=problem=>error(MANAGEMENT_ERRORS.includes(problem?.code)?problem.code:'manage_failed');
const id=value=>typeof value==='string'&&value.length>=1&&value.length<=128&&!/[^A-Za-z0-9_-]/.test(value);
const requestId=value=>id(value)&&value.length>=16;
const integer=(value,min=0,max=MAX)=>typeof value==='number'&&Number.isSafeInteger(value)&&value>=min&&value<=max;
const own=(value,key)=>Object.hasOwn(value,key);
function object(value,code='manage_invalid_response'){if(!value||typeof value!=='object'||Array.isArray(value)||![Object.prototype,null].includes(Object.getPrototypeOf(value)))throw error(code);return value;}
function array(value,max,code='manage_invalid_response'){if(!Array.isArray(value)||value.length>max)throw error(code);for(let n=0;n<value.length;n++)if(!own(value,n))throw error(code);return value;}
function number(value,min=0,max=MAX){if(!integer(value,min,max))throw error('manage_invalid_response');return value;}
function bool(value){if(typeof value!=='boolean')throw error('manage_invalid_response');return value;}
function hash(value){if(typeof value!=='string'||value.length!==64||/[^0-9a-f]/.test(value))throw error('manage_invalid_response');return value;}
function roleRow(value,saved){
  object(value);if(!id(value.user_id)||!['viewer','collector','controller'].includes(value.role)||!(saved?typeof value.revoked==='boolean':value.revoked===0||value.revoked===1))throw error('manage_invalid_response');
  return {user_id:value.user_id,role:value.role,revoked:saved?value.revoked:value.revoked===1,version:number(value.version,1)};
}
export function validateRoleDocument(value,saved=false){
  object(value);if(typeof saved!=='boolean')throw error('manage_invalid_response');
  if(saved)return {role:roleRow(value.role,true)};
  const seen=new Set(),roles=array(value.roles,200).map(row=>{const out=roleRow(row,false),key=out.user_id+'|'+out.role;if(seen.has(key))throw error('manage_invalid_response');seen.add(key);return out;});return {roles};
}
function term(value,code){
  if(typeof value!=='string'||/[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}]/u.test(value))throw error(code);
  const length=[...value].length,normal=value.normalize('NFKC');if(length<1||length>80||!normal.trim()||[...normal].length>80)throw error(code);return value;
}
function terms(value,code='manage_invalid_response'){
  let total=0;const seen=new Set();return array(value,50,code).map(row=>{
    object(row,code);if(Object.keys(row).length!==2||!own(row,'source')||!own(row,'target'))throw error(code);
    const source=term(row.source,code),target=term(row.target,code),normal=source.normalize('NFKC').trim();
    // Native JS has no Python Unicode casefold. This deliberately checks only
    // normalized ASCII duplicates; the server decides every Unicode collision.
    const key=/^[\x00-\x7f]*$/.test(normal)?normal.toLowerCase():null;
    if(key!==null){if(seen.has(key))throw error(code);seen.add(key);}
    total+=[...source].length+[...target].length;if(total>4000)throw error(code);return {source,target};
  });
}
export function validateGlossaryDocument(value){
  object(value);const version=number(value.version),entries=value.entries===null?null:terms(value.entries),override=bool(value.override),content_hash=hash(value.content_hash),effective=object(value.effective);
  const match=typeof effective.version==='string'&&/^tenant(0|[1-9][0-9]*)\/session(0|[1-9][0-9]*)$/.exec(effective.version);
  if(!match||match[0]!==effective.version||!integer(Number(match[1]))||!integer(Number(match[2]))||Number(match[2])!==version||override!==(entries!==null)||value.applies_to!=='future_segments')throw error('manage_invalid_response');
  const effectiveEntries=terms(effective.entries),effectiveHash=hash(effective.content_hash);
  if(override&&(JSON.stringify(entries)!==JSON.stringify(effectiveEntries)||content_hash!==effectiveHash))throw error('manage_invalid_response');
  // Hashes are checked for wire syntax only, never claimed as authenticated digests.
  return {version,entries,content_hash,override,effective:{version:effective.version,entries:effectiveEntries,content_hash:effectiveHash},applies_to:'future_segments'};
}
const NEEDS=Object.freeze(['database_backups','exported_files','object_storage','physical_sqlite_erasure']);
export function validateRetentionDocument(value,sid){
  object(value);if(!id(sid)||value.session_id!==sid||value.original_audio_stored!==false||value.deletion_scope!=='local_sqlite_content')throw error('manage_invalid_response');
  const needs=array(value.needs_contract,4);if(needs.length!==4||new Set(needs).size!==4||NEEDS.some(item=>!needs.includes(item)))throw error('manage_invalid_response');
  const expires=value.expires_at;if(expires!==null&&(typeof expires!=='number'||!Number.isFinite(expires)))throw error('manage_invalid_response');
  const exists=bool(value.exists),expired=bool(value.expired),blocked=bool(value.blocked),accessible=bool(value.accessible);
  if(accessible!==(exists&&!expired&&!blocked)||expired&&expires===null||!exists&&(expired||blocked||expires!==null))throw error('manage_invalid_response');
  return {session_id:sid,retention_days:number(value.retention_days,0,365),expires_at:expires,version:number(value.version,1),completed:bool(value.completed),exists,expired,blocked,accessible,original_audio_stored:false,deletion_scope:'local_sqlite_content',needs_contract:[...needs]};
}
export function parseGlossaryText(text){
  if(typeof text!=='string'||new TextEncoder().encode(text).byteLength>BODY_BYTES)throw error('manage_invalid_request');
  if(text==='')return [];const lines=text.split(/\r\n|\n|\r/);if(lines.at(-1)==='')lines.pop();
  return terms(lines.map(line=>{const fields=line.split('\t');if(fields.length!==2)throw error('manage_invalid_request');return {source:fields[0],target:fields[1]};}),'manage_invalid_request');
}
export function formatGlossaryText(entries){return entries===null?'':terms(entries,'manage_invalid_request').map(row=>row.source+'\t'+row.target).join('\n');}
export function parseRetentionDays(text){if(typeof text!=='string'||!/^(0|[1-9][0-9]{0,2})$/.test(text)||/[^0-9]/.test(text)||Number(text)>365)throw error('manage_invalid_request');return Number(text);}
const pageCursor=value=>typeof value==='string'&&value.length<=16&&/^(0|[1-9][0-9]*)$/.test(value)&&! /[^0-9]/.test(value)&&Number(value)<=MAX;
const pageVersion=value=>typeof value==='string'&&value.length===64&&!/[^a-f0-9]/.test(value);
// Shared by the message fence and direct handle; own undefined is never omission.
export function validManagementRequest(value){
  if(!value||typeof value!=='object'||Array.isArray(value)||![Object.prototype,null].includes(Object.getPrototypeOf(value))||!own(value,'type')||!own(value,'clientRequestId')||!requestId(value.clientRequestId))return false;
  if(own(value,'channel')&&value.channel!=='cantonese-captions/v1'||own(value,'target')&&value.target!=='worker')return false;
  const match=typeof value.type==='string'&&/^manage\.(roles|glossary|retention)\.(load|save)$/.exec(value.type);
  if((!match||match[0]!==value.type)&&value.type!=='manage.cancel')return false;
  const card=match?.[1],action=match?.[2],fields=value.type==='manage.cancel'?['loadToken']:action==='load'?(card==='roles'?['pageSize','after','directoryVersion','loadToken']:[]):['loadToken','expectedVersion',...(card==='roles'?['userId','role','revoked','confirmed']:card==='retention'?['retentionDays']:['entries'])];
  if(Reflect.ownKeys(value).some(key=>!['channel','target','type','clientRequestId',...fields].includes(key)))return false;
  if(value.type==='manage.cancel')return !own(value,'loadToken')||requestId(value.loadToken);
  if(action==='load'){
    if(card!=='roles'||!fields.some(key=>own(value,key)))return true;
    if(!own(value,'pageSize')||value.pageSize!==20||!own(value,'after')||!pageCursor(value.after))return false;
    const continuation=own(value,'loadToken')||own(value,'directoryVersion')||value.after!=='0';
    return !continuation||own(value,'loadToken')&&requestId(value.loadToken)&&own(value,'directoryVersion')&&pageVersion(value.directoryVersion);
  }
  if(fields.some(key=>!own(value,key))||!requestId(value.loadToken)||!integer(value.expectedVersion,0,MAX-1))return false;
  if(card==='roles')return id(value.userId)&&['viewer','collector','controller'].includes(value.role)&&typeof value.revoked==='boolean'&&value.confirmed===true;
  if(card==='retention')return integer(value.retentionDays,0,365);
  try{if(value.entries!==null)terms(value.entries,'manage_invalid_request');return true;}catch{return false;}
}
const freeze=value=>{if(value&&typeof value==='object'){for(const child of Object.values(value))freeze(child);Object.freeze(value);}return value;};
const sameContext=(a,b)=>a.base===b.base&&a.auth.token===b.auth.token&&a.auth.generation===b.auth.generation&&a.auth.expiresAt===b.auth.expiresAt&&a.auth.userId===b.auth.userId&&a.tenantId===b.tenantId&&a.sessionId===b.sessionId;
const until=value=>value===null?Infinity:typeof value==='number'&&Number.isFinite(value)&&value>=0&&value<=MAX?Math.min(MAX,Math.floor(value*1000)):NaN;
function snapshot(value,context,mutation,card){
  object(value);if(value.id!==context.sessionId||value.tenant_id!==context.tenantId)throw error('manage_scope_changed');
  const permissions=object(value.permissions);if(permissions.read!==true||permissions.owner!==true)throw error('manage_forbidden');
  if(!own(value,'expires_at'))throw error('manage_invalid_response');const expiry=until(value.expires_at);
  if(Number.isNaN(expiry))throw error('manage_invalid_response');if(expiry<=Date.now()||['deleted','expired','unavailable','failed'].includes(value.state))throw error('manage_expired');
  if(mutation){if(value.state!=='idle'||typeof value.completed!=='boolean'||card==='glossary'&&value.completed)throw error('manage_busy');const tracks=array(value.tracks,10000);if(tracks.some(row=>!row||typeof row!=='object'||row.state!=='ended'))throw error('manage_busy');}
  return expiry;
}
// Host identity is independent from operation ownership: cancellation is never an
// authority change. All three fixed policy routes and fresh reads share this cap.
export function createSessionManagement({fetcher,capture,guard,identity,credentialIdentity,syncWorkspace,unauthorized,denied,expired}){
  let nonce=0,inflight=null,baseline=null,timer=null;const controllers=new Set(),readers=new Set();
  function clearBaseline(){if(timer!==null){clearTimeout(timer);timer=null;}baseline=null;}
  function invalidate(){nonce++;clearBaseline();for(const c of controllers)c.abort();for(const r of readers)try{void Promise.resolve(r.cancel()).catch(()=>{});}catch{}inflight=null;}
  function check(op){if(inflight!==op||op.nonce!==nonce)throw error('manage_cancelled');if(op.expiresAtMs<=Date.now())throw error('manage_expired');}
  async function current(op){check(op);await guard(op.context);check(op);}
  async function json(op,path,{body}={}){
    if(body!==undefined&&(typeof body!=='string'||new TextEncoder().encode(body).byteLength>BODY_BYTES))throw error('manage_too_large');
    const root='/v1/sessions/'+encodeURIComponent(op.context.sessionId);
    const fixed=['/v1/workspaces',root,root+'/roles',root+'/glossary',root+'/retention'];
    if(!fixed.includes(path)&&!(body===undefined&&typeof op.rolePagePath==='string'&&path===op.rolePagePath)||body!==undefined&&![root+'/roles',root+'/glossary',root+'/retention'].includes(path))throw error('manage_invalid_request');
    await current(op);const controller=new AbortController();controllers.add(controller);let reader,response,timeout,timedOut=false,used=0,parts=[];
    const cancel=()=>{controller.abort();try{void Promise.resolve(reader?.cancel()).catch(()=>{});}catch{}};
    const deadline=new Promise((_,reject)=>{timeout=setTimeout(()=>{timedOut=true;cancel();reject(error('manage_timeout'));},12000);});
    const work=(async()=>{
      response=await fetcher(op.context.base+path,{method:body===undefined?'GET':'POST',credentials:'omit',redirect:'error',cache:'no-store',signal:controller.signal,headers:{Accept:'application/json',Authorization:'Bearer '+op.context.auth.token,...(body===undefined?{}:{'Content-Type':'application/json'})},...(body===undefined?{}:{body})});
      // Credential revocation spans session selections; resource denial does not.
      // Neither fence consults cancellation or the operation nonce.
      if(response?.status===401){if(!await credentialIdentity(op.context))throw error('manage_scope_changed');const applied=await unauthorized(op.context);throw error(applied?'manage_login_required':'manage_scope_changed');}
      if(!await identity(op.context))throw error('manage_scope_changed');
      if([403,404,410].includes(response?.status)){const applied=await denied(op.context);throw error(applied?(response.status===403?'manage_forbidden':response.status===410?'manage_expired':'manage_scope_changed'):'manage_scope_changed');}
      await current(op);if(timedOut)throw error('manage_timeout');
      if(response?.status===409)throw error('manage_conflict');if(response?.status!==200||response.ok!==true)throw error(response?.status===413?'manage_too_large':'manage_failed');
      if(typeof response.headers?.get!=='function')throw error('manage_invalid_response');
      const type=response.headers.get('Content-Type'),encoding=response.headers.get('Content-Encoding'),rawLength=response.headers.get('Content-Length');
      if(typeof type!=='string'||/[\r\n\u2028\u2029]/.test(type)||!/^application\/json(?:;[ \t]*charset=(?:utf-8|"utf-8"))?$/i.test(type)||encoding!==null&&(typeof encoding!=='string'||encoding.toLowerCase()!=='identity'))throw error('manage_invalid_response');
      if(rawLength!==null&&(typeof rawLength!=='string'||!/^(0|[1-9][0-9]*)$/.test(rawLength)||/[^0-9]/.test(rawLength)||!integer(Number(rawLength))))throw error('manage_invalid_response');
      const length=rawLength===null?null:Number(rawLength);if(length>MAX_BYTES)throw error('manage_too_large');
      if(typeof response.body?.getReader!=='function')throw error('manage_invalid_response');reader=response.body.getReader();readers.add(reader);const decoder=new TextDecoder('utf-8',{fatal:true});
      while(true){const part=await reader.read();await current(op);if(timedOut)throw error('manage_timeout');if(part.done)break;if(!(part.value instanceof Uint8Array))throw error('manage_invalid_response');used+=part.value.byteLength;if(used>MAX_BYTES)throw error('manage_too_large');if(length!==null&&used>length)throw error('manage_invalid_response');try{parts.push(decoder.decode(part.value,{stream:true}));}catch{throw error('manage_invalid_response');}}
      try{parts.push(decoder.decode());}catch{throw error('manage_invalid_response');}if(length!==null&&used!==length)throw error('manage_invalid_response');await current(op);try{return JSON.parse(parts.join(''));}catch{throw error('manage_invalid_response');}
    })();
    void work.catch(()=>{cancel();if(!reader)try{void Promise.resolve(response?.body?.cancel()).catch(()=>{});}catch{}});
    try{return await Promise.race([work,deadline]);}catch(problem){cancel();throw safe(problem);}finally{clearTimeout(timeout);parts=[];controllers.delete(controller);readers.delete(reader);try{reader?.releaseLock();}catch{}if(!reader)try{void Promise.resolve(response?.body?.cancel()).catch(()=>{});}catch{}}
  }
  async function fresh(op,mutation=false){
    await current(op);await syncWorkspace(op.context,path=>json(op,path));await current(op);
    const value=await json(op,'/v1/sessions/'+encodeURIComponent(op.context.sessionId));await current(op);
    try{return snapshot(value,op.context,mutation,op.card);}catch(problem){if(['manage_forbidden','manage_expired'].includes(problem.code))await denied(op.context);throw problem;}
  }
  function begin(value,card){const op={nonce:++nonce,clientRequestId:value.clientRequestId,loadToken:value.loadToken,context:null,expiresAtMs:Date.now()+300000,card};inflight=op;return op;}
  function projection(raw,card,sid,saved=false){return card==='roles'?validateRoleDocument(raw,saved):card==='glossary'?validateGlossaryDocument(raw):validateRetentionDocument(raw,sid);}
  function patch(value,card,found){
    if(card==='roles'){
      const row=found.document.roles.find(row=>row.user_id===value.userId&&row.role===value.role);
      if((row?.version??0)!==value.expectedVersion)throw error('manage_reload_required');
      return {user_id:value.userId,role:value.role,revoked:value.revoked,expected_version:value.expectedVersion};
    }
    if(found.document.version!==value.expectedVersion)throw error('manage_reload_required');
    return card==='glossary'?{expected_version:value.expectedVersion,entries:value.entries===null?null:terms(value.entries,'manage_invalid_request'),allow_active:false}:{retention_days:value.retentionDays,expected_version:value.expectedVersion};
  }
  function savedMatches(document,value,card){
    const expected=value.expectedVersion+1;
    if(card==='roles'){const row=document.role;return row.version===expected&&row.user_id===value.userId&&row.role===value.role&&row.revoked===value.revoked;}
    if(document.version!==expected)return false;
    return card==='glossary'?JSON.stringify(document.entries)===JSON.stringify(value.entries===null?null:terms(value.entries,'manage_invalid_request'))&&document.override===(value.entries!==null):document.retention_days===value.retentionDays;
  }
  async function run(value){
    if(!validManagementRequest(value))throw error('manage_invalid_request');if(inflight)throw error('manage_busy');
    const [,card,action]=/^manage\.(roles|glossary|retention)\.(load|save)$/.exec(value.type),saving=action==='save',paged=card==='roles'&&!saving&&own(value,'pageSize'),continuing=paged&&own(value,'loadToken');let found,serialized;
    if(saving){found=baseline;if(!found||found.blocked||found.loadToken!==value.loadToken||found.card!==card||found.expiresAtMs<=Date.now())throw error('manage_reload_required');if(card==='retention'&&found.document.accessible!==true)throw error('manage_expired');serialized=JSON.stringify(patch(value,card,found));if(new TextEncoder().encode(serialized).byteLength>BODY_BYTES)throw error('manage_too_large');}
    if(continuing){
      found=baseline;const page=found?.document.directory_page;
      if(!found||found.blocked||found.card!=='roles'||!page||found.loadToken!==value.loadToken||found.expiresAtMs<=Date.now()||found.clientRequestId===value.clientRequestId||page.version!==value.directoryVersion||![page.next,page.previous].some(cursor=>cursor!==null&&cursor===value.after))throw error('manage_reload_required');
    }
    const op=begin(value,card);if(continuing){op.expiresAtMs=Math.min(op.expiresAtMs,found.expiresAtMs);found.blocked=true;}else if(!saving)clearBaseline();
    try{
      op.context=await capture();await current(op);op.expiresAtMs=Math.min(op.expiresAtMs,op.context.auth.expiresAt);
      if((saving||continuing)&&!sameContext(found.context,op.context))throw error('manage_reload_required');
      if(card==='retention'&&!saving){await syncWorkspace(op.context,path=>json(op,path));await current(op);}
      else{const before=await fresh(op,saving);op.expiresAtMs=Math.min(op.expiresAtMs,before,saving||continuing?found.expiresAtMs:Infinity);await current(op);}
      const sid=op.context.sessionId,tenantId=op.context.tenantId;
      if(paged)op.rolePagePath=rolePagePath(sid,{after:value.after,version:continuing?value.directoryVersion:null});
      const path=paged?op.rolePagePath:'/v1/sessions/'+encodeURIComponent(sid)+'/'+card;
      if(saving)found.blocked=true;
      const raw=await json(op,path,saving?{body:serialized}:{});
      const checked=paged?validateRolePage(raw,{tenantId,sessionId:sid,after:value.after,version:continuing?value.directoryVersion:null}):null;
      const document=paged?{...validateRoleDocument(checked),directory_page:checked.directory_page}:projection(raw,card,sid,saving);
      if(saving&&!savedMatches(document,value,card))throw error('manage_invalid_response');
      if(card==='retention'&&document.accessible===false){
        // A valid policy write may expire its content immediately. Keep the
        // confirmed metadata receipt without attempting another content read.
        await expired(op.context,document);await current(op);await syncWorkspace(op.context,path=>json(op,path));await current(op);
      }else if(card!=='retention'||saving){const after=await fresh(op);op.expiresAtMs=Math.min(op.expiresAtMs,after);await current(op);}
      else{await syncWorkspace(op.context,path=>json(op,path));await current(op);}
      if(saving)return {clientRequestId:value.clientRequestId,loadToken:value.loadToken,sessionId:sid,tenantId,document};
      const loadToken=globalThis.crypto.randomUUID();if(!requestId(loadToken)||continuing&&loadToken===found.loadToken)throw error('manage_failed');const expiresAtMs=op.expiresAtMs;await current(op);
      clearBaseline();baseline={loadToken,clientRequestId:value.clientRequestId,card,context:freeze(structuredClone(op.context)),document:freeze(structuredClone(document)),expiresAtMs,blocked:false};
      timer=setTimeout(()=>{if(baseline?.loadToken===loadToken)clearBaseline();},Math.max(0,expiresAtMs-Date.now()));timer.unref?.();
      return {clientRequestId:value.clientRequestId,loadToken,sessionId:sid,tenantId,expiresAtMs,document:paged?checked:card==='roles'?{roles:document.roles.map(row=>({...row,revoked:row.revoked?1:0}))}:document};
    }catch(problem){const mapped=safe(problem);if(!saving&&inflight===op&&(!continuing||baseline===found))clearBaseline();throw mapped;}finally{if(inflight===op)inflight=null;}
  }
  function cancel(value){
    if(!validManagementRequest(value))throw error('manage_invalid_request');
    const active=inflight,owned=active?active.clientRequestId===value.clientRequestId&&(!own(value,'loadToken')||active.loadToken===value.loadToken):baseline?.clientRequestId===value.clientRequestId&&(baseline.document.directory_page?own(value,'loadToken')&&baseline.loadToken===value.loadToken:!own(value,'loadToken')||baseline.loadToken===value.loadToken);
    if(owned)invalidate();return {cancelled:!!owned};
  }
  async function handle(value){if(!validManagementRequest(value))throw error('manage_invalid_request');return value.type==='manage.cancel'?cancel(value):run(value);}
  return {handle,invalidate,get busy(){return inflight!==null;},get loadedCard(){return baseline?.card??null;}};
}
