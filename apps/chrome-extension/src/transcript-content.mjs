// Pure wire projections and a memory-only owner transcript capability. No storage or app imports.
export const CONTENT_ERRORS=Object.freeze(['content_failed','content_cancelled','content_busy','content_selection_required','content_scope_changed','content_login_required','content_permission_required','content_forbidden','content_expired','content_invalid_response','content_too_large','content_timeout','content_reload_required','content_history_changed','content_conflict','content_invalid_request','content_unchanged']);
const MAX_BYTES=8*1024*1024,MAX_INT=Number.MAX_SAFE_INTEGER,MAX_VERSION=2147483647;
const error=code=>Object.assign(new Error(code),{code});
const safe=problem=>error(CONTENT_ERRORS.includes(problem?.code)?problem.code:({'export_busy':'content_busy','export_scope_changed':'content_scope_changed','export_login_required':'content_login_required','export_selection_required':'content_selection_required','export_permission_required':'content_permission_required','AbortError':'content_cancelled'}[problem?.code]??'content_failed'));
const id=value=>typeof value==='string'&&value.length>=1&&value.length<=128&&!/[^A-Za-z0-9_-]/.test(value);
const requestId=value=>id(value)&&value.length>=16;
const integer=(value,min=0,max=MAX_INT)=>typeof value==='number'&&Number.isSafeInteger(value)&&value>=min&&value<=max;
function object(value){if(!value||typeof value!=='object'||Array.isArray(value)||![Object.prototype,null].includes(Object.getPrototypeOf(value)))throw error('content_invalid_response');return value;}
function required(value,key){if(!Object.hasOwn(value,key))throw error('content_invalid_response');return value[key];}
function number(value,min=0,max=MAX_INT){if(!integer(value,min,max))throw error('content_invalid_response');return value;}
function text(value,max,meaningful=false,code='content_invalid_response'){
  if(typeof value!=='string')throw error(code);let count=0,visible=false;
  for(const point of value){const cp=point.codePointAt(0);if(++count>max||cp>=0xd800&&cp<=0xdfff||/\p{Cc}/u.test(point)&&!['\t','\r','\n'].includes(point))throw error(code);if(!/[\p{C}\p{Z}\s]/u.test(point))visible=true;}
  if(meaningful&&!visible)throw error(code);return value;
}
function queryText(value){text(value,500,false,'content_invalid_request');if(!value.length||!value.trim())throw error('content_invalid_request');return value;}
function size(value){let serialized;try{serialized=JSON.stringify(value);}catch{throw error('content_invalid_response');}if(typeof serialized!=='string'||new TextEncoder().encode(serialized).byteLength>MAX_BYTES)throw error('content_too_large');return value;}
function array(value,max){if(!Array.isArray(value)||value.length>max)throw error('content_invalid_response');for(let i=0;i<value.length;i++)if(!Object.hasOwn(value,i))throw error('content_invalid_response');return value;}
function scope(row,sid,seg){object(row);if(!id(sid)||required(row,'session_id')!==sid||seg!==undefined&&(!id(seg)||required(row,'segment_id')!==seg))throw error('content_invalid_response');}
function machine(value,sid,seg,history=false){
  object(value);scope(value,sid);const segment=required(value,'segment_id');if(!id(segment)||seg!==undefined&&segment!==seg)throw error('content_invalid_response');
  const rowId=required(value,'id');if(history)number(rowId,1);else if(!id(rowId)||rowId!==segment)throw error('content_invalid_response');
  const track=required(value,'track_id');if(!id(track))throw error('content_invalid_response');
  const start=number(required(value,'start_ms'),0,359999999),end=number(required(value,'end_ms'),start,359999999),revision=number(required(value,'revision'),1),sourceRevision=number(required(value,'source_revision'),1,revision);
  if(required(value,'is_final')!==true)throw error('content_invalid_response');
  const profile=required(value,'model_profile_version'),state=required(value,'translation_state');
  if(typeof profile!=='string'||profile.length<1||profile.length>128||/[^A-Za-z0-9_.:-]/.test(profile)||typeof state!=='string'||state.length<1||state.length>64||/[^A-Za-z0-9_-]/.test(state))throw error('content_invalid_response');
  const translated=required(value,'translated_text');
  const out={id:rowId,session_id:sid,segment_id:segment,track_id:track,start_ms:start,end_ms:end,source_text:text(required(value,'source_text'),20000),translated_text:translated===null?null:text(translated,20000),revision,source_revision:sourceRevision,is_final:true,model_profile_version:profile,translation_state:state};
  if(history){if(Object.hasOwn(value,'operation')){if(!['insert','update','baseline'].includes(value.operation))throw error('content_invalid_response');out.operation=value.operation;}if(Object.hasOwn(value,'captured_at'))out.captured_at=text(value.captured_at,128);}
  return out;
}
function human(value,sid,seg,maxRevision=MAX_INT){
  scope(value,sid,seg);const revision=number(required(value,'machine_revision'),1,maxRevision),sourceRevision=number(required(value,'source_revision'),1,revision);
  const source=required(value,'source_text'),translation=required(value,'translated_text'),reason=required(value,'reason');if(source===null&&translation===null)throw error('content_invalid_response');
  const out={id:number(required(value,'id'),1),session_id:sid,segment_id:seg,edit_version:number(required(value,'edit_version'),1,MAX_VERSION),machine_revision:revision,source_revision:sourceRevision,source_text:source===null?null:text(source,20000,true),translated_text:translation===null?null:text(translation,20000,true),reason:reason===null?null:text(reason,1000,true)};
  if(Object.hasOwn(value,'created_at'))out.created_at=text(value.created_at,128);return out;
}
const pageCursor=value=>typeof value==='string'&&value.length<=16&&/^(0|[1-9][0-9]*)$/.test(value)&&! /[^0-9]/.test(value)&&Number(value)<=MAX_INT;
const pageVersion=value=>typeof value==='string'&&value.length===64&&!/[^a-f0-9]/.test(value);
function pageMetadata(value,request){
  object(value);const keys=['version','page_size','machine_after','human_after','machine_next','human_next','machine_previous','human_previous'];
  if(Object.keys(value).length!==keys.length||keys.some(key=>!Object.hasOwn(value,key))||!pageVersion(value.version)||value.page_size!==20)throw error('content_invalid_response');
  for(const key of keys.slice(2))if(!((key.endsWith('_next')||key.endsWith('_previous'))&&value[key]===null)&&!pageCursor(value[key]))throw error('content_invalid_response');
  if(request){if((request.machineAfter!=='0'||request.humanAfter!=='0')&&!pageVersion(request.historyVersion)||request.pageSize!==20||!pageCursor(request.machineAfter)||!pageCursor(request.humanAfter)||request.historyVersion!==undefined&&!pageVersion(request.historyVersion)||value.page_size!==request.pageSize||value.machine_after!==request.machineAfter||value.human_after!==request.humanAfter||request.historyVersion!==undefined&&value.version!==request.historyVersion)throw error('content_invalid_response');}
  return {...value};
}
function pageEdges(page,name,rows){
  const after=page[name+'_after'],next=page[name+'_next'],previous=page[name+'_previous'];
  if(after==='0'?previous!==null:previous===null||Number(previous)>=Number(after))throw error('content_invalid_response');
  if(next!==null&&(!rows.length||rows.length!==page.page_size||next!==String(rows.at(-1).id)||Number(next)<=Number(after)))throw error('content_invalid_response');
}
export function validateHistory(value,sid,seg,pageRequest){
  object(value);size(value);scope(value,sid,seg);const paged=Object.hasOwn(value,'history_page'),page=paged?pageMetadata(value.history_page,pageRequest):null;
  if(!paged&&pageRequest&&(pageRequest.historyVersion!==undefined||pageRequest.machineAfter!=='0'||pageRequest.humanAfter!=='0'))throw error('content_invalid_response');
  const current=machine(required(value,'machine'),sid,seg),rows=[],edits=[],version=number(required(value,'edit_version'),0,MAX_VERSION);
  const latest=paged?(required(value,'latest_human_edit')===null?null:human(value.latest_human_edit,sid,seg,current.revision)):null;
  if(paged&&version!==(latest?.edit_version??0))throw error('content_invalid_response');
  let lastRow=page?Number(page.machine_after):0,lastRevision=0,lastEditRow=page?Number(page.human_after):0,editVersion=page&&page.human_after!=='0'?null:0;
  if(paged&&lastEditRow>(latest?.id??0))throw error('content_invalid_response');
  for(const valueRow of array(required(value,'history'),paged?20:200)){const row=machine(valueRow,sid,seg,true);if(row.id<=lastRow||row.revision<lastRevision||row.revision>current.revision)throw error('content_invalid_response');lastRow=row.id;lastRevision=row.revision;rows.push(row);}
  for(const valueRow of array(required(value,'human_edits'),paged?20:200)){
    const row=human(valueRow,sid,seg,current.revision);
    if(row.id<=lastEditRow||paged&&page.human_after!=='0'&&editVersion===null&&row.edit_version<2||editVersion!==null&&row.edit_version!==editVersion+1||paged&&(!latest||row.id>latest.id||row.edit_version>latest.edit_version||row.id===latest.id&&JSON.stringify(row)!==JSON.stringify(latest)||row.id<latest.id&&row.edit_version>=latest.edit_version))throw error('content_invalid_response');
    lastEditRow=row.id;editVersion=row.edit_version;edits.push(row);
  }
  if(!paged){if(version!==editVersion)throw error('content_invalid_response');}
  else {
    pageEdges(page,'machine',rows);pageEdges(page,'human',edits);
    if(page.human_next===null?(latest&&(lastEditRow!==latest.id||edits.length&&editVersion!==version)):!latest||!edits.length||lastEditRow>=latest.id||editVersion>=version)throw error('content_invalid_response');
  }
  return size({session_id:sid,segment_id:seg,machine:current,history:rows,human_edits:edits,edit_version:version,...(paged?{latest_human_edit:latest,history_page:page}:{})});
}
export function validateSearch(value,sid,query,offset){
  object(value);size(value);scope(value,sid);queryText(query);if(!integer(offset,0,1000000)||required(value,'q')!==query||required(value,'limit')!==50||required(value,'offset')!==offset)throw error('content_invalid_response');
  const seen=new Set(),segments=[];
  for(const raw of array(required(value,'segments'),50)){
    const row=machine(raw,sid),seg=row.segment_id;if(seen.has(seg))throw error('content_invalid_response');seen.add(seg);
    const editRaw=required(raw,'human_edit'),edit=editRaw===null?null:human(editRaw,sid,seg,row.revision),version=edit?.edit_version??0,source=edit?.source_text??row.source_text,translation=edit?.translated_text??row.translated_text;
    if(required(raw,'edit_version')!==version||required(raw,'human_edit_version')!==version||required(raw,'effective_source_text')!==source||required(raw,'effective_translated_text')!==translation||required(raw,'reviewed_source_text')!==source||required(raw,'reviewed_translated_text')!==translation)throw error('content_invalid_response');
    segments.push({...row,human_edit:edit,edit_version:version,human_edit_version:version,effective_source_text:source,effective_translated_text:translation,reviewed_source_text:source,reviewed_translated_text:translation});
  }
  return size({session_id:sid,q:query,limit:50,offset,segments});
}
export function validateSave(value,sid,seg,expected){
  object(value);size(value);scope(value,sid,seg);if(!integer(expected,0,MAX_VERSION-1))throw error('content_invalid_response');const edit=human(required(value,'human_edit'),sid,seg),version=number(required(value,'edit_version'),1,MAX_VERSION);if(version!==expected+1||edit.edit_version!==version)throw error('content_invalid_response');
  return size({session_id:sid,segment_id:seg,edit_version:version,human_edit:edit});
}
export function createEditPatch(history,source,translation,reason=''){
  const parsed=validateHistory(history,history?.session_id,history?.segment_id);if(parsed.edit_version>MAX_VERSION-1)throw error('content_invalid_request');const latest=parsed.history_page?parsed.latest_human_edit:parsed.human_edits.at(-1),effectiveSource=latest?.source_text??parsed.machine.source_text,effectiveTranslation=latest?.translated_text??parsed.machine.translated_text??'',patch={expected_edit_version:parsed.edit_version};
  if(source!==undefined){text(source,20000,false,'content_invalid_request');if(source!==effectiveSource)patch.source_text=text(source,20000,true,'content_invalid_request');}
  if(translation!==undefined){text(translation,20000,false,'content_invalid_request');if(translation!==effectiveTranslation)patch.translated_text=text(translation,20000,true,'content_invalid_request');}
  if(reason!=='')patch.reason=text(reason,1000,true,'content_invalid_request');
  if(!Object.hasOwn(patch,'source_text')&&!Object.hasOwn(patch,'translated_text'))throw error('content_unchanged');return patch;
}
const freeze=value=>{if(value&&typeof value==='object'){for(const child of Object.values(value))freeze(child);Object.freeze(value);}return value;};
const authExpiry=value=>value===null?Infinity:typeof value==='number'&&Number.isFinite(value)&&value>=0&&value<=MAX_INT?Math.min(MAX_INT,Math.floor(value*1000)):NaN;
function authority(value,context,edit){
  object(value);if(required(value,'id')!==context.sessionId||required(value,'tenant_id')!==context.tenantId)throw error('content_scope_changed');const permissions=object(required(value,'permissions'));
  if(permissions.read!==true||permissions.owner!==true||edit&&permissions.edit!==true)throw error('content_forbidden');
  const until=authExpiry(required(value,'expires_at'));if(Number.isNaN(until))throw error('content_invalid_response');if(until<=Date.now()||['deleted','expired','unavailable','failed'].includes(value.state))throw error('content_expired');return {until,editable:permissions.edit===true};
}
// Capture/guard bind full credential and selected workspace/session; all JSON reads use this dedicated bound reader.
export function createTranscriptContent({fetcher,capture,guard,syncWorkspace,unauthorized,denied}){
  let nonce=0,inflight=null,baseline=null,timer=null;const controllers=new Set(),readers=new Set();
  function clearBaseline(){if(timer!==null){clearTimeout(timer);timer=null;}baseline=null;}
  function invalidate(){nonce++;clearBaseline();for(const controller of controllers)controller.abort();for(const reader of readers)try{void Promise.resolve(reader.cancel()).catch(()=>{});}catch{}inflight=null;}
  function check(op){if(op.nonce!==nonce||inflight!==op)throw error('content_cancelled');if(op.expiresAtMs<=Date.now())throw error('content_expired');}
  async function current(op){check(op);await guard(op.context);check(op);}
  async function json(op,path,{body,status=200,historyRoute=false}={}){
    await current(op);const controller=new AbortController();controllers.add(controller);let reader,response,timeout,expired=false,used=0,parts=[];
    const cancel=()=>{controller.abort();try{void Promise.resolve(reader?.cancel()).catch(()=>{});}catch{}};
    const deadline=new Promise((_,reject)=>{timeout=setTimeout(()=>{expired=true;cancel();reject(error('content_timeout'));},12000);});
    const work=(async()=>{
      response=await fetcher(op.context.base+path,{method:body===undefined?'GET':'POST',credentials:'omit',redirect:'error',cache:'no-store',signal:controller.signal,headers:{Accept:'application/json',Authorization:'Bearer '+op.context.auth.token,...(body===undefined?{}:{'Content-Type':'application/json'})},...(body===undefined?{}:{body})});
      // Header-first credential revocation remains authoritative after nonce cancellation.
      if(response?.status===401){const revoked=await unauthorized(op.context);throw error(revoked?'content_login_required':'content_cancelled');}
      if([403,404,410].includes(response?.status)){const currentScope=await denied(op.context);throw error(currentScope?(response.status===403?'content_forbidden':'content_expired'):'content_cancelled');}
      await current(op);if(expired)throw error('content_timeout');
      if(response?.status===409)throw error(historyRoute?'content_history_changed':'content_conflict');
      if(response?.status!==status||response.ok!==true)throw error(response?.status===413?'content_too_large':'content_failed');
      if(typeof response.headers?.get!=='function')throw error('content_invalid_response');
      const type=response.headers.get('Content-Type'),encoding=response.headers.get('Content-Encoding'),rawLength=response.headers.get('Content-Length');
      if(typeof type!=='string'||/[\r\n\u2028\u2029]/.test(type)||!/^application\/json(?:;[ \t]*charset=(?:utf-8|"utf-8"))?$/i.test(type)||encoding!==null&&(typeof encoding!=='string'||encoding.toLowerCase()!=='identity'))throw error('content_invalid_response');
      if(rawLength!==null&&(typeof rawLength!=='string'||!/^(0|[1-9][0-9]*)$/.test(rawLength)||/[^0-9]/.test(rawLength)||!integer(Number(rawLength))))throw error('content_invalid_response');const length=rawLength===null?null:Number(rawLength);if(length>MAX_BYTES)throw error('content_too_large');
      if(typeof response.body?.getReader!=='function')throw error('content_invalid_response');reader=response.body.getReader();readers.add(reader);const decoder=new TextDecoder('utf-8',{fatal:true});
      while(true){const part=await reader.read();await current(op);if(expired)throw error('content_timeout');if(part.done)break;if(!(part.value instanceof Uint8Array))throw error('content_invalid_response');used+=part.value.byteLength;if(used>MAX_BYTES)throw error('content_too_large');if(length!==null&&used>length)throw error('content_invalid_response');try{parts.push(decoder.decode(part.value,{stream:true}));}catch{throw error('content_invalid_response');}}
      try{parts.push(decoder.decode());}catch{throw error('content_invalid_response');}if(length!==null&&used!==length)throw error('content_invalid_response');await current(op);let value;try{value=JSON.parse(parts.join(''));}catch{throw error('content_invalid_response');}return value;
    })();
    void work.catch(()=>{cancel();if(!reader)try{void Promise.resolve(response?.body?.cancel()).catch(()=>{});}catch{}});
    try{return await Promise.race([work,deadline]);}catch(problem){cancel();throw safe(problem);}finally{clearTimeout(timeout);parts=[];controllers.delete(controller);readers.delete(reader);try{reader?.releaseLock();}catch{}if(!reader)try{void Promise.resolve(response?.body?.cancel()).catch(()=>{});}catch{}}
  }
  async function fresh(op,edit=false){await current(op);await syncWorkspace(op.context,path=>json(op,path));await current(op);const value=await json(op,'/v1/sessions/'+encodeURIComponent(op.context.sessionId));await current(op);return authority(value,op.context,edit);}
  function begin(value){if(inflight)throw error('content_busy');const op={nonce:++nonce,clientRequestId:value.clientRequestId,loadToken:value.loadToken,context:null,expiresAtMs:Date.now()+300000};inflight=op;return op;}
  async function run(value){
    const isSave=value.type==='content.save',isPage=value.type==='content.history'&&value.loadToken!==undefined;let found;
    if(inflight)throw error('content_busy');
    if(isSave||isPage){
      found=baseline;if(!found||found.blocked||found.loadToken!==value.loadToken||found.segmentId!==value.segmentId||found.expiresAtMs<=Date.now()||isSave&&found.history.edit_version!==value.expectedEditVersion)throw error('content_reload_required');
      if(isPage){
        const p=found.history.history_page,m=value.machineAfter,h=value.humanAfter;
        if(!p||value.pageSize!==20||value.historyVersion!==p.version||!pageCursor(m)||!pageCursor(h)||!((h===p.human_after&&m!==p.machine_after&&[p.machine_next,p.machine_previous].includes(m))||(m===p.machine_after&&h!==p.human_after&&[p.human_next,p.human_previous].includes(h))))throw error('content_reload_required');
      }
    }
    const op=begin(value);if(!isSave&&!isPage)clearBaseline();if(isPage)found.blocked=true;
    try{
      op.context=await capture();await current(op);op.expiresAtMs=Math.min(op.expiresAtMs,op.context.auth.expiresAt);
      if((isSave||isPage)&&(found.context.base!==op.context.base||found.context.ticket!==op.context.ticket||found.context.auth.token!==op.context.auth.token||found.context.auth.generation!==op.context.auth.generation||found.context.auth.expiresAt!==op.context.auth.expiresAt||found.context.auth.userId!==op.context.auth.userId||found.context.tenantId!==op.context.tenantId||found.context.sessionId!==op.context.sessionId))throw error('content_reload_required');
      let patch,serialized;
      if(isSave){patch=createEditPatch(found.history,value.sourceText,value.translatedText,value.reason??'');serialized=JSON.stringify(patch);if(new TextEncoder().encode(serialized).byteLength>65536)throw error('content_too_large');}
      const before=await fresh(op,isSave);op.expiresAtMs=Math.min(op.expiresAtMs,before.until,isSave||isPage?found.expiresAtMs:Infinity);await current(op);
      const sid=op.context.sessionId,tenantId=op.context.tenantId,prefix='/v1/sessions/'+encodeURIComponent(sid);
      if(isSave){
        // Block before dispatch: conflict, uncertain transport, or malformed 201 never silently resubmits.
        found.blocked=true;const raw=await json(op,prefix+'/segments/'+encodeURIComponent(value.segmentId)+'/edits',{body:serialized,status:201}),result=validateSave(raw,sid,value.segmentId,value.expectedEditVersion);
        await fresh(op,true);await current(op);return {clientRequestId:value.clientRequestId,sessionId:sid,tenantId,loadToken:value.loadToken,result};
      }
      if(value.type==='content.history'){
        const pageRequest={pageSize:20,machineAfter:value.machineAfter??'0',humanAfter:value.humanAfter??'0',...(isPage?{historyVersion:value.historyVersion}:{})};
        if(!isPage&&(pageRequest.machineAfter!=='0'||pageRequest.humanAfter!=='0'||value.historyVersion!==undefined))throw error('content_invalid_request');
        const query='?page_size=20&machine_after='+pageRequest.machineAfter+'&human_after='+pageRequest.humanAfter+(isPage?'&history_version='+pageRequest.historyVersion:'');
        const raw=await json(op,prefix+'/segments/'+encodeURIComponent(value.segmentId)+'/history'+query,{historyRoute:true}),history=validateHistory(raw,sid,value.segmentId,pageRequest);
        if(isPage&&(JSON.stringify(history.machine)!==JSON.stringify(found.history.machine)||JSON.stringify(history.latest_human_edit)!==JSON.stringify(found.history.latest_human_edit)||history.edit_version!==found.history.edit_version))throw error('content_invalid_response');
        const after=await fresh(op);await current(op);
        const expiresAtMs=Math.min(op.expiresAtMs,after.until),loadToken=globalThis.crypto.randomUUID();if(!requestId(loadToken))throw error('content_failed');
        clearBaseline();baseline={loadToken,clientRequestId:value.clientRequestId,segmentId:value.segmentId,context:freeze(structuredClone(op.context)),history:freeze(structuredClone(history)),expiresAtMs,editable:before.editable&&after.editable,blocked:false};timer=setTimeout(()=>{if(baseline?.loadToken===loadToken)clearBaseline();},Math.max(0,expiresAtMs-Date.now()));timer.unref?.();
        return {clientRequestId:value.clientRequestId,loadToken,sessionId:sid,tenantId,expiresAtMs,history};
      }
      const raw=await json(op,prefix+'/search?q='+encodeURIComponent(value.query)+'&offset='+value.offset+'&limit=50'),page=validateSearch(raw,sid,value.query,value.offset);await fresh(op);await current(op);return {clientRequestId:value.clientRequestId,sessionId:sid,tenantId,page};
    }catch(problem){const mapped=safe(problem);if(isSave&&found?.blocked&&['content_failed','content_timeout','content_cancelled'].includes(mapped.code))throw error('content_reload_required');if((isSave||isPage)&&['content_forbidden','content_expired','content_scope_changed','content_login_required'].includes(mapped.code)&&baseline===found)clearBaseline();if(!isSave&&!isPage&&op.nonce===nonce)clearBaseline();throw mapped;}
    finally{if(inflight===op)inflight=null;}
  }
  function cancel(value){const active=inflight,match=active?active.clientRequestId===value.clientRequestId&&(value.loadToken===undefined||active.loadToken===value.loadToken):baseline?.clientRequestId===value.clientRequestId&&(value.loadToken===undefined||baseline.loadToken===value.loadToken);if(match)invalidate();return {cancelled:!!match};}
  async function handle(value){if(value.type==='content.cancel')return cancel(value);return run(value);}
  return {handle,invalidate,get busy(){return inflight!==null;},get editableBaseline(){return baseline?.editable===true;}};
}
