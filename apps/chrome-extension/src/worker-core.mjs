import {DEFAULT_BASE,normalizeBase,originPattern,streamEndpoint,fail,fallbackCreationOperation} from './config.mjs';
import {message,validMessage} from './messages.mjs';
import {sanitizeInputDiagnostics} from './offscreen-core.mjs';
import {createTranscriptExporter} from './transcript-export.mjs';
import {createTranscriptContent} from './transcript-content.mjs';
import {createSessionManagement} from './session-management.mjs';
import {createLoginInventory} from './login-inventory.mjs';
import {createCaptureGate} from './capture-gate.mjs';
const SETTINGS='captionSettings',AUTH='captionAuth',RUN='captionRun',LAST='captionLastRun',SELECTED='captionSelectedTab',SCOPE='captionSelectedSession';
const identifier=value=>typeof value==='string'&&/^[A-Za-z0-9_-]{1,128}$/.test(value);
const emptyAudio=()=>({sources:[],events:[]});
const permissions=value=>Object.fromEntries(['read','capture','control','owner','export','edit'].map(key=>[key,value?.[key]===true]));
const stamp=auth=>auth?.generation??auth?.expiresAt??null;
const sameAuth=(left,right)=>left?.base===right?.base&&left?.token===right?.token&&stamp(left)===stamp(right);
const revoked=error=>[403,404,410].includes(error?.httpStatus);
function workspace(value){
  if(!value||!identifier(value.id)||typeof value.name!=='string')throw fail('invalid_response');
  return {id:value.id,name:value.name,...(['org_admin','member'].includes(value.role)?{role:value.role}:{})};
}
function sessionTenant(value,tenantId){
  // Nonowner full snapshots may omit tenant_id; present metadata must match raw scope.
  if(value&&Object.hasOwn(value,'tenant_id')&&(!identifier(value.tenant_id)||value.tenant_id!==tenantId))throw fail('invalid_response');
}
function selectedSession(value,tenantId){
  sessionTenant(value,tenantId);
  if(!value||!identifier(value.id)||typeof value.title!=='string'||typeof value.state!=='string'||typeof value.completed!=='boolean')throw fail('invalid_response');
  if(Object.hasOwn(value,'capture_paused')&&typeof value.capture_paused!=='boolean')throw fail('invalid_response');
  const capture_paused=value.capture_paused??false,rights=permissions(value.permissions);if(capture_paused)rights.capture=false;
  return {id:value.id,title:value.title,state:value.state,completed:value.completed,capture_paused,permissions:rights,...(value.expires_at===null||Number.isFinite(value.expires_at)?{expires_at:value.expires_at}:{})};
}
export function createWorkerController(chrome,fetcher=fetch,{CreationOperation}={}) {
  let creating=null,generation=0,stopping=null,operation=null,creationIdentity=null,creationAuth=null;
  const newCreation=()=>CreationOperation?new CreationOperation():fallbackCreationOperation();
  // Memory only: a worker crash loses replay keys. Persisted uncertain RUN fails
  // closed after restart rather than inventing a replacement track/session.
  const sessionCreation=newCreation(),trackCreations={tab:newCreation(),mic:newCreation()};
  function resetCreations(){sessionCreation.reset();for(const pending of Object.values(trackCreations))pending.reset();creationIdentity=null;creationAuth=null;}
  const creationScope=(captured,id='')=>JSON.stringify([captured.base,stamp(captured.auth),captured.auth?.tenantId??null,id]);
  function bindCreations(captured){const scope=creationScope(captured);if(creationIdentity!==scope||!sameAuth(creationAuth,captured.auth)){resetCreations();creationIdentity=scope;creationAuth=captured.auth;}}
  const requests=new Set(),session=chrome.storage.session;
  const get=async(key,fallback=null)=>(await session.get(key))[key]??fallback;
  const settings=async()=>(await chrome.storage.local.get(SETTINGS))[SETTINGS]||{base:DEFAULT_BASE};
  const authValid=(auth,base)=>!!auth&&auth.base===base&&auth.expiresAt>Date.now();
  const binding=context=>({base:context.base,authGeneration:stamp(context.auth)});
  const inScope=(value,context)=>!!value&&(!value.base||value.base===context.base)&&(value.authGeneration===undefined||value.authGeneration===stamp(context.auth));
  const exports=createTranscriptExporter({fetcher,capture:captureExport,guard:guardExport,syncWorkspace:syncExportWorkspace,unauthorized:exportUnauthorized,denied:denyExport});
  const contents=createTranscriptContent({fetcher,capture:captureContent,guard:guardContent,syncWorkspace:syncContentWorkspace,unauthorized:exportUnauthorized,denied:denyContent});
  const management=createSessionManagement({fetcher,capture:captureManagement,guard:guardManagement,identity:managementIdentity,credentialIdentity:managementCredentialIdentity,syncWorkspace:syncManagementWorkspace,unauthorized:managementUnauthorized,denied:denyManagement,expired:expireManagementContent});
  const logins=createLoginInventory({fetcher,capture:captureLogin,guard:guardLogin,credentialIdentity:loginCredentialIdentity,unauthorized:loginUnauthorized});
  const gates=createCaptureGate({fetcher,capture:captureGate,guard:guardGate,identity:managementIdentity,credentialIdentity:managementCredentialIdentity,unauthorized:managementUnauthorized,denied:denyGate,accepted:acceptGate});
  let exportWork=0,directoryWork=0;
  function invalidate(){gates.invalidate();logins.invalidate();management.invalidate();exports.invalidate();contents.invalidate();generation++;for(const request of requests)request.abort();}
  function check(context){if(context.ticket!==generation)throw fail('AbortError');}
  async function current(context){
    check(context);
    const [{base},auth]=await Promise.all([settings(),get(AUTH)]);check(context);
    if(base!==context.base||!sameAuth(auth,context.auth)){resetCreations();throw fail('AbortError');}
  }
  async function context({anonymous=false,ticket=generation}={}){
    const [{base},auth]=await Promise.all([settings(),get(AUTH)]);
    const captured={base,auth,ticket,anonymous};await current(captured);bindCreations(captured);
    if(!anonymous&&!authValid(auth,base))throw fail('login_required');return captured;
  }
  // Only one start/identity/scope mutation owns local resources. Logout (and Stop) may
  // cancel it; a late promise cannot unlock, persist state for, or clean up its successor.
  async function exclusive(kind,work,{cancel=false}={}){
    if(!cancel&&(operation||stopping||logins.busy||gates.busy))throw fail('busy');
    invalidate();if(['configure','login','logout','workspaces.select','sessions.select'].includes(kind))resetCreations();
    const owner={kind,ticket:generation};operation=owner;
    try{return await work(owner);}finally{if(operation===owner)operation=null;}
  }
  async function offscreenExists(){return (await chrome.runtime.getContexts({contextTypes:['OFFSCREEN_DOCUMENT'],documentUrls:[chrome.runtime.getURL('offscreen.html')]})).length>0;}
  async function ensureOffscreen(captured){
    const exists=await offscreenExists();await current(captured);if(exists)return;
    if(!creating)creating=chrome.offscreen.createDocument({url:'offscreen.html',reasons:['USER_MEDIA'],justification:'Capture explicitly authorized tab/microphone audio, restore tab playback and upload separate audio tracks.'}).finally(()=>{creating=null;});
    await creating;await current(captured);
  }
  async function offscreen(type,fields={}){
    const response=await chrome.runtime.sendMessage(message('offscreen',type,fields));
    if(!response?.ok)throw fail(response?.error||'offscreen_unavailable');return response.data;
  }
  async function requirePermission(base){if(!await chrome.permissions.contains({origins:[originPattern(base)]}))throw fail('permission_required');}
  const exportIdentifier=value=>typeof value==='string'&&value.length>=1&&value.length<=128&&!/[^A-Za-z0-9_-]/.test(value);
  function exportCheck(captured){
    if(!captured||captured.ticket!==generation)throw fail('export_scope_changed');
    if(operation||stopping||creating)throw fail('export_busy');
  }
  async function exportState(captured){
    exportCheck(captured);
    const [{base},auth,selected,run]=await Promise.all([settings(),get(AUTH),get(SCOPE),get(RUN)]);exportCheck(captured);
    if(base!==captured.base||!sameAuth(auth,captured.auth)||auth?.expiresAt!==captured.auth.expiresAt||auth?.tenantId!==captured.tenantId||auth?.userId!==captured.auth.userId)throw fail('export_scope_changed');
    if(!Number.isSafeInteger(auth?.expiresAt)||!authValid(auth,base))throw fail('export_login_required');
    if(!selected||selected.id!==captured.sessionId||selected.base!==base||selected.authGeneration!==stamp(auth))throw fail('export_scope_changed');
    if(run)throw fail('export_busy');
  }
  async function guardExport(captured){
    await exportState(captured);exportCheck(captured);
    const granted=await chrome.permissions.contains({origins:[originPattern(captured.base)]});await exportState(captured);
    if(!granted)throw fail('export_permission_required');
    const exists=await offscreenExists();await exportState(captured);
    if(exists)throw fail('export_busy');
  }
  async function captureExport(){
    const ticket=generation;if(operation||stopping||creating)throw fail('export_busy');
    const [{base},auth,selected]=await Promise.all([settings(),get(AUTH),get(SCOPE)]);
    if(ticket!==generation)throw fail('export_scope_changed');
    if(!authValid(auth,base)||!Number.isSafeInteger(auth?.expiresAt))throw fail('export_login_required');
    if(!exportIdentifier(auth?.tenantId)||!exportIdentifier(auth?.userId))throw fail('export_scope_changed');
    if(!selected||!exportIdentifier(selected.id)||selected.base!==base||selected.authGeneration!==stamp(auth))throw fail('export_selection_required');
    const captured={base,auth,ticket,sessionId:selected.id,tenantId:auth.tenantId};await guardExport(captured);return captured;
  }
  async function captureContent(){
    const captured=await captureExport();
    // Content is only a selected idle scope; cached roles never grant or deny access.
    if(typeof captured.auth.token!=='string'||!captured.auth.token||captured.auth.token.length>8192||/[\r\n]/.test(captured.auth.token)||!exportIdentifier(stamp(captured.auth)))throw fail('content_scope_changed');
    return structuredClone(captured);
  }
  async function guardContent(captured){await guardExport(captured);}
  function gateError(problem){return fail({'export_busy':'gate_busy','export_scope_changed':'gate_scope_changed','export_login_required':'gate_login_required','export_selection_required':'gate_scope_changed','export_permission_required':'gate_permission_required','content_scope_changed':'gate_scope_changed'}[problem?.code]??(problem?.code?.startsWith('gate_')?problem.code:'gate_failed'));}
  function gateCheck(){if(logins.busy||management.busy||contents.busy||exportWork||directoryWork||requests.size)throw fail('gate_busy');}
  function gateHints(selected,mutation=false){
    if(selected?.permissions?.read!==true||selected.permissions.control!==true)throw fail('gate_forbidden');
    if(Object.hasOwn(selected,'capture_paused')&&typeof selected.capture_paused!=='boolean')throw fail('gate_invalid_response');
    if(!Object.hasOwn(selected,'expires_at')||selected.expires_at!==null&&(!Number.isFinite(selected.expires_at)||selected.expires_at<0||selected.expires_at*1000>Number.MAX_SAFE_INTEGER))throw fail('gate_invalid_response');
    if(selected.expires_at!==null&&selected.expires_at*1000<=Date.now()||['deleted','expired','unavailable','failed'].includes(selected.state))throw fail('gate_expired');
    if(mutation&&(selected.state!=='idle'||selected.completed!==false))throw fail('gate_busy');
    return selected.expires_at===null?Infinity:Math.floor(selected.expires_at*1000);
  }
  async function captureGate(mutation=false){
    gateCheck();let captured;try{captured=await captureContent();}catch(problem){throw gateError(problem);}
    gateCheck();const selected=await get(SCOPE);try{await guardExport(captured);}catch(problem){throw gateError(problem);}gateCheck();
    return {...captured,contentExpiresAtMs:gateHints(selected,mutation)};
  }
  async function guardGate(captured){
    gateCheck();try{await guardExport(captured);}catch(problem){throw gateError(problem);}gateCheck();
    const selected=await get(SCOPE);try{await exportState(captured);}catch(problem){throw gateError(problem);}gateCheck();gateHints(selected);
  }
  async function denyGate(captured){
    // Cancellation is nonauthority: current same-resource denial invalidates any baseline.
    if(!await managementIdentity(captured))return false;
    gates.invalidate();management.invalidate();contents.invalidate();exports.invalidate();
    const selected=await get(SCOPE);if(!await managementIdentity(captured))return false;
    await session.set({[SCOPE]:{...selected,permissions:permissions(null)}});return true;
  }
  async function acceptGate(captured,document){
    await guardGate(captured);const selected=await get(SCOPE);await guardGate(captured);
    // A gate receipt grants no recording permission. Explicit ordinary Refresh is required.
    await session.set({[SCOPE]:{...selected,capture_paused:document.paused,permissions:{...permissions(selected.permissions),capture:false}}});
  }
  function managementError(problem){return fail({'export_busy':'manage_busy','export_scope_changed':'manage_scope_changed','export_login_required':'manage_login_required','export_selection_required':'manage_selection_required','export_permission_required':'manage_permission_required','content_scope_changed':'manage_scope_changed'}[problem?.code]??'manage_failed');}
  async function captureManagement(){try{return await captureContent();}catch(problem){throw managementError(problem);}}
  async function guardManagement(captured){try{await guardExport(captured);}catch(problem){throw managementError(problem);}}
  async function managementIdentity(captured){
    // Deliberately exclude operation/caption generations, cancellation, busy state,
    // permissions and content expiry. They do not make a current denial stale.
    const [{base},auth,selected]=await Promise.all([settings(),get(AUTH),get(SCOPE)]);
    return base===captured.base&&sameAuth(auth,captured.auth)&&auth?.expiresAt===captured.auth.expiresAt&&auth?.userId===captured.auth.userId&&auth?.tenantId===captured.tenantId&&selected?.id===captured.sessionId&&selected.base===base&&selected.authGeneration===stamp(auth);
  }
  async function managementCredentialIdentity(captured){
    const [{base},auth]=await Promise.all([settings(),get(AUTH)]);
    return base===captured.base&&sameAuth(auth,captured.auth)&&auth?.expiresAt===captured.auth.expiresAt&&auth?.userId===captured.auth.userId;
  }
  async function loginCredentialIdentity(captured){
    const [{base},auth]=await Promise.all([settings(),get(AUTH)]);
    return base===captured.base&&sameAuth(auth,captured.auth)&&auth?.base===captured.auth.base&&auth?.expiresAt===captured.auth.expiresAt&&auth?.userId===captured.auth.userId&&auth?.tenantId===captured.auth.tenantId;
  }
  function loginCheck(captured){
    if(captured.ticket!==generation)throw fail('login_scope_changed');
    if(operation||stopping||creating||requests.size||exportWork||directoryWork||contents.busy||management.busy||gates.busy)throw fail('login_busy');
  }
  async function guardLogin(captured){
    loginCheck(captured);if(!await loginCredentialIdentity(captured))throw fail('login_scope_changed');loginCheck(captured);
    if(!authValid(captured.auth,captured.base))throw fail('login_required');
    const run=await get(RUN);loginCheck(captured);if(run)throw fail('login_busy');
    const granted=await chrome.permissions.contains({origins:[originPattern(captured.base)]});loginCheck(captured);
    if(!granted)throw fail('login_scope_changed');
    const exists=await offscreenExists();loginCheck(captured);if(exists)throw fail('login_busy');
    if(!await loginCredentialIdentity(captured))throw fail('login_scope_changed');loginCheck(captured);
  }
  async function captureLogin(){
    const ticket=generation;const [{base},auth]=await Promise.all([settings(),get(AUTH)]);
    const captured={base,auth:auth?structuredClone(auth):null,ticket};loginCheck(captured);
    if(!authValid(auth,base)||!Number.isSafeInteger(auth?.expiresAt))throw fail('login_required');
    if(typeof auth.token!=='string'||!auth.token||auth.token.length>8192||/[\p{Cc}\p{Cs}]/u.test(auth.token))throw fail('login_scope_changed');
    await guardLogin(captured);return captured;
  }
  async function loginUnauthorized(captured){
    // Account-only full credential fence: never consult selected content, cancellation
    // or its operation generation when applying current401 or verified self200.
    if(!await loginCredentialIdentity(captured))return false;
    invalidate();resetCreations();const ticket=generation,owner={kind:'login.revocation',ticket};operation=owner;
    try{
      for(const key of [AUTH,SCOPE,LAST,RUN]){await session.remove(key);if(ticket!==generation)return true;}
      // Local sources only. No HTTP logout, completion, revoke-all or other collector.
      void stopAll({cancel:false,complete:false}).catch(()=>{});return true;
    }finally{if(operation===owner)operation=null;}
  }
  async function managementUnauthorized(captured){
    // 401 revokes the credential even when its selected session has changed.
    if(!await managementCredentialIdentity(captured))return false;
    invalidate();resetCreations();const ticket=generation,owner={kind:'manage.revocation',ticket};operation=owner;
    try{
      await session.remove(AUTH);if(ticket!==generation)return true;
      await session.remove(SCOPE);if(ticket!==generation)return true;
      await session.remove(LAST);if(ticket!==generation)return true;
      void stopAll({cancel:false,complete:false}).catch(()=>{});return true;
    }finally{if(operation===owner)operation=null;}
  }
  async function denyManagement(captured){
    if(!await managementIdentity(captured))return false;
    gates.invalidate();management.invalidate();contents.invalidate();exports.invalidate();
    const selected=await get(SCOPE);if(!await managementIdentity(captured))return false;
    await session.set({[SCOPE]:{...selected,permissions:permissions(null)}});
    return true;
  }
  async function expireManagementContent(captured,document){
    if(!await managementIdentity(captured))throw fail('manage_scope_changed');
    gates.invalidate();contents.invalidate();exports.invalidate();
    const selected=await get(SCOPE);if(!await managementIdentity(captured))throw fail('manage_scope_changed');
    // Metadata remains owner-readable after expiry; no content is fetched here.
    await session.set({[SCOPE]:{...selected,permissions:{...permissions(null),owner:true},expires_at:document.expires_at}});
  }
  async function syncManagementWorkspace(captured,read){
    const data=await read('/v1/workspaces');await guardManagement(captured);
    if(!data||!identifier(data.active_tenant_id)||!Array.isArray(data.workspaces)||data.workspaces.length>2000)throw fail('manage_invalid_response');
    const seen=new Set();let active=false;
    for(const row of data.workspaces){if(!row||!identifier(row.id)||seen.has(row.id)||typeof row.name!=='string')throw fail('manage_invalid_response');seen.add(row.id);if(row.id===captured.tenantId)active=true;}
    if(data.active_tenant_id!==captured.tenantId||!active){
      if(await managementIdentity(captured)){gates.invalidate();management.invalidate();contents.invalidate();exports.invalidate();resetCreations();await session.remove(SCOPE);}
      throw fail('manage_scope_changed');
    }
  }
  async function syncContentWorkspace(captured,read){
    try{await workspaceList(captured,{read});await guardContent(captured);}
    catch(problem){if(problem.code?.startsWith('content_')||problem.code?.startsWith('export_'))throw problem;throw fail('content_scope_changed');}
  }
  async function denyContent(captured){
    // A cancelled content nonce is not an identity change. Recheck the full current
    // credential and selection before invalidating, so a stale denial cannot erase its successor.
    try{await exportState(captured);}catch{return false;}
    gates.invalidate();contents.invalidate();await denyExport(captured);return true;
  }
  async function syncExportWorkspace(captured,read){
    try{await workspaceList(captured,{read});await guardExport(captured);}
    catch(problem){if(problem.code?.startsWith('export_'))throw problem;throw fail('export_scope_changed');}
  }
  async function denyExport(captured){
    await exportState(captured);const selected=await get(SCOPE);await exportState(captured);
    if(selected?.id===captured.sessionId){gates.invalidate();await session.set({[SCOPE]:{...selected,permissions:permissions(null)}});}
  }
  async function exportUnauthorized(captured){
    // Ignore only export cancellation, not a newer credential. Status/header first.
    const [{base},auth]=await Promise.all([settings(),get(AUTH)]);
    if(base!==captured.base||!sameAuth(auth,captured.auth)||auth?.tenantId!==captured.tenantId||auth?.userId!==captured.auth.userId)return false;
    invalidate();resetCreations();const ticket=generation,owner={kind:'export.revocation',ticket};operation=owner;
    try{
      await session.remove(AUTH);if(ticket!==generation)return true;
      await session.remove(SCOPE);if(ticket!==generation)return true;
      await session.remove(LAST);if(ticket!==generation)return true;
      void stopAll({cancel:false,complete:false}).catch(()=>{});return true;
    }finally{if(operation===owner)operation=null;}
  }
  // This is deliberately private and path-specific callers are the only capabilities.
  // Pin full base + credential + operation generation before *any* network await.
  async function api(path,{method='GET',body,context:captured,anonymous=false,creation}={}){
    captured??=await context({anonymous});await current(captured);
    await requirePermission(captured.base);await current(captured);
    if(!anonymous&&!authValid(captured.auth,captured.base))throw fail('login_required');
    const controller=new AbortController();requests.add(controller);
    const timeout=setTimeout(()=>controller.abort(),12000);
    try{
      const response=await fetcher(captured.base+path,{method,credentials:'omit',redirect:'error',signal:controller.signal,headers:{'Content-Type':'application/json',...(anonymous?{}:{Authorization:'Bearer '+captured.auth.token}),...(creation?{'Idempotency-Key':creation.key}:{})},...(body===undefined?{}:{body:JSON.stringify(body)})});
      await current(captured);
      let data;try{data=await response.json();}catch{await current(captured);throw fail('invalid_response');}
      await current(captured);
      if(!response.ok){
        const error=fail(path==='/v1/auth/client-login'?'login_failed':data?.error?.code||'backend_error');error.httpStatus=response.status;
        if(response.status===401&&!anonymous){
          // A stale 401 must never remove a newer account/workspace credential.
          invalidate();resetCreations();await session.remove(AUTH);await session.remove(SCOPE);await session.remove(LAST);
          void stopAll({cancel:false,complete:false}).catch(()=>{});
        }
        throw error;
      }
      if(!anonymous&&!authValid(captured.auth,captured.base))throw fail('login_required');
      return data;
    }catch(error){if(captured.ticket!==generation&&error.httpStatus!==401)throw fail('AbortError');throw error;}
    finally{clearTimeout(timeout);requests.delete(controller);}
  }
  async function clearSelection(captured){check(captured);gates.invalidate();logins.invalidate();management.invalidate();exports.invalidate();contents.invalidate();await current(captured);await session.remove(SCOPE);await session.remove(LAST);await current(captured);}
  async function saveSelection(captured,snapshot,createdByExtension=false){
    const selected=selectedSession(snapshot,captured.auth?.tenantId);await current(captured);
    const previous=await get(SCOPE);await current(captured);
    // A newly observed matching denial revokes an already prepared handoff now,
    // before persisting hints. Old hints alone never authorize or deny prepare.
    if(inScope(previous,captured)&&previous.id===selected.id){
      if(selected.permissions.read!==true||selected.permissions.control!==true||!Object.hasOwn(snapshot,'expires_at')||snapshot.expires_at!==null&&(!Number.isFinite(snapshot.expires_at)||snapshot.expires_at<=Date.now()/1000))gates.invalidate();
      if(selected.permissions.read!==true||selected.permissions.export!==true)exports.invalidate();
      if(selected.permissions.read!==true||selected.permissions.owner!==true||contents.editableBaseline&&selected.permissions.edit!==true)contents.invalidate();
      if(selected.permissions.owner!==true||management.loadedCard!=='retention'&&(selected.permissions.read!==true||!Object.hasOwn(snapshot,'expires_at')||snapshot.expires_at!==null&&(!Number.isFinite(snapshot.expires_at)||snapshot.expires_at<=Date.now()/1000)))management.invalidate();
    }
    await session.set({[SCOPE]:{...selected,...binding(captured),createdByExtension}});await current(captured);return selected;
  }
  async function finishRun(captured){
    const run=await get(RUN);if(!run)return;await current(captured);
    // Lost/failed drain is not completion, including for a shared collector.
    if(run.creationUncertain||run.drainConfirmed!==true)throw fail('session_cleanup_required');
    if(!inScope(run,captured))throw fail('session_cleanup_required');
    if(run.owned===true&&run.createdByExtension===true){
      const snapshot=await api('/v1/sessions/'+encodeURIComponent(run.id),{context:captured});
      if(snapshot.completed!==true){
        await api('/v1/sessions/'+encodeURIComponent(run.id)+'/complete',{method:'POST',body:{expected_version:snapshot.version},context:captured});
      }
      await current(captured);const selected=await get(SCOPE);await current(captured);
      if(inScope(selected,captured)&&selected.id===run.id)await session.set({[SCOPE]:{...selected,state:'completed',completed:true}});
    }
    // Merely owning a server session is insufficient: only our own creation may complete.
    await current(captured);await session.set({[LAST]:{id:run.id,...binding(captured)}});await session.remove(RUN);await current(captured);
  }
  function stopAll({cancel=true,complete=true,context:captured}={}){
    if(stopping)return stopping;
    if(cancel){invalidate();operation=null;}
    const ticket=generation;
    stopping=Promise.resolve().then(async()=>{
      captured??=await context({anonymous:true,ticket});
      // If a createDocument was already dispatched, release the resulting document too.
      if(creating)try{await creating;}catch{}
      const run=await get(RUN);let confirmed=run?.drainConfirmed===true,localError;
      if(await offscreenExists()){
        try{
          const audio=await offscreen('offscreen.stopAll');
          if(audio?.drainConfirmed!==true)throw fail('drain_unconfirmed');confirmed=true;
        }catch(error){localError=error;}
        finally{if(await offscreenExists())await chrome.offscreen.closeDocument();}
        if(run){await current(captured);await session.set({[RUN]:{...run,drainConfirmed:confirmed&&!localError}});}
      }
      if(localError||run&&(!confirmed||run.creationUncertain))throw fail('session_cleanup_required');
      if(run){
        if(complete){try{await finishRun(captured);}catch{throw fail('session_cleanup_required');}}
        else{await current(captured);await session.remove(RUN);}
      }
      return status(false);
    }).finally(()=>{stopping=null;});return stopping;
  }
  async function workspaceList(captured,{read}={}){
    const result=await (read?read('/v1/workspaces'):api('/v1/workspaces',{context:captured}));
    if(!Array.isArray(result?.workspaces)||!identifier(result.active_tenant_id))throw fail('invalid_response');
    const workspaces=result.workspaces.map(workspace),active=workspaces.find(item=>item.id===result.active_tenant_id)??null;
    await current(captured);
    if(!active){
      gates.invalidate();exports.invalidate();contents.invalidate();resetCreations();
      try{await stopAll({cancel:false,complete:false,context:captured});}catch{}
      await clearSelection(captured);throw fail('workspace_unavailable');
    }
    const changed=(captured.auth.tenantId??captured.auth.workspace?.id??null)!==result.active_tenant_id;
    let drainError;
    if(changed){
      gates.invalidate();exports.invalidate();contents.invalidate();resetCreations();
      // The server is authoritative, including externally changed credential scope.
      // Never complete the old session under the newly selected server workspace.
      try{await stopAll({cancel:false,complete:false,context:captured});}catch(error){drainError=error;}
      await clearSelection(captured);
    }
    const auth={...captured.auth,workspace:active,tenantId:result.active_tenant_id,...(changed?{generation:crypto.randomUUID()}:{})};
    await current(captured);await session.set({[AUTH]:auth});
    captured=await context({ticket:captured.ticket});
    if(drainError)throw drainError;
    return {context:captured,data:{workspaces,active_tenant_id:result.active_tenant_id}};
  }
  async function syncWorkspace(captured){
    // Pre-workspace fixture credentials remain an explicit identity-less legacy mode.
    // Do not invent an account, tenant, role or permission for those fixtures.
    return captured.auth?.userId?(await workspaceList(captured)).context:captured;
  }
  async function reconcile(captured){
    if(stopping){await stopping;return emptyAudio();}
    captured??=await context({anonymous:true});
    if(authValid(captured.auth,captured.base))captured=await syncWorkspace(captured);
    const run=await get(RUN);await current(captured);
    if(run?.creationUncertain&&!await offscreenExists())return emptyAudio();
    if(await offscreenExists()){
      let audio;try{audio=await offscreen('offscreen.status');}catch{}await current(captured);
      const tracked=audio?.sources?.every(source=>source.state==='capturing'&&(!source.sessionId||source.sessionId===run?.id)&&(!source.trackId||run?.tracks?.some(track=>track.id===source.trackId&&track.source===source.source)));
      if(authValid(captured.auth,captured.base)&&inScope(run,captured)&&audio?.sources?.length&&tracked&&audio.drainConfirmed!==false)return audio;
      await stopAll({cancel:false,context:captured});
    }else if(run)await finishRun(captured);
    return emptyAudio();
  }
  function audioSummary(audio,captured,run,authenticated){
    const sources=[],seen=new Set(),rows=Array.isArray(audio?.sources)?audio.sources.slice(0,2):[];
    for(const row of rows){
      if(!['tab','mic'].includes(row?.source)||seen.has(row.source)||!['requesting','prepared','connecting','connected','starting','capturing','stopping','draining'].includes(row.state))continue;
      seen.add(row.source);
      const slot={source:row.source,state:row.state,...(identifier(row.sessionId)?{sessionId:row.sessionId}:{}),...(identifier(row.trackId)?{trackId:row.trackId}:{})};
      // Diagnostics belong only to the current authenticated run/track, never storage.
      const active=authenticated&&!stopping&&(!operation||operation.kind==='start')&&inScope(run,captured)&&row.sessionId===run.id&&run.tracks?.some(track=>track.id===row.trackId&&track.source===row.source)&&['starting','capturing'].includes(row.state);
      const diagnostics=active?sanitizeInputDiagnostics(row.diagnostics,row.source):null;
      if(diagnostics)slot.diagnostics=diagnostics;
      sources.push(slot);
    }
    const lastError=['upload_failed','capture_ended','stream_error','stream_closed','token_renewal_failed','login_required','prepare_timeout','stream_ended','drain_unconfirmed'].includes(audio?.lastError)?audio.lastError:null;
    return {sources,events:Array.isArray(audio?.events)?audio.events.slice(-80):[],lastError,drainConfirmed:audio?.drainConfirmed!==false};
  }
  async function status(reconcileFirst=true){
    // Pin before the offscreen await: a late status cannot adopt a new identity/scope.
    let captured=await context({anonymous:true}),audio=emptyAudio();
    if(reconcileFirst&&!operation&&!logins.busy&&!gates.busy){
      audio=await reconcile(captured);
      // Reconciliation may rotate server-selected workspace auth, but only an empty
      // result may rebind. Never relabel a captured diagnostics response as new auth.
      if(!audio?.sources?.length)captured=await context({anonymous:true,ticket:captured.ticket});
    }
    else if(await offscreenExists())audio=await offscreen('offscreen.status');
    await current(captured);
    const selectedTab=await get(SELECTED),run=await get(RUN),selected=await get(SCOPE),last=await get(LAST);await current(captured);
    const authenticated=authValid(captured.auth,captured.base);
    return {base:captured.base,authenticated,authGeneration:authenticated?stamp(captured.auth):null,workspace:authenticated?captured.auth.workspace??null:null,selectedSession:authenticated&&inScope(selected,captured)?selectedSession(selected):null,lastSessionId:authenticated&&inScope(last,captured)?last.id:null,selectedTabId:selectedTab?.id??null,run:authenticated&&inScope(run,captured)?{id:run.id,...(run.creationUncertain?{creationUncertain:true,cleanupRequired:true}:{})}:null,...audioSummary(audio,captured,run,authenticated)};
  }
  async function denySession(captured,id){
    await current(captured);const selected=await get(SCOPE),run=await get(RUN);await current(captured);
    // Keep a denied selection tombstone: revocation cannot silently fall back to auto-create.
    if(inScope(selected,captured)&&selected.id===id){gates.invalidate();management.invalidate();exports.invalidate();contents.invalidate();}
    if(inScope(selected,captured)&&selected.id===id)await session.set({[SCOPE]:{...selected,permissions:permissions(null)}});
    if(inScope(run,captured)&&run.id===id)try{await stopAll({cancel:false,complete:false,context:captured});}catch{}
  }
  async function readSession(captured,id,{remember=false,createdByExtension=false}={}){
    try{
      const snapshot=await api('/v1/sessions/'+encodeURIComponent(id),{context:captured});
      if(snapshot?.id!==id)throw fail('invalid_response');sessionTenant(snapshot,captured.auth?.tenantId);
      if(remember)await saveSelection(captured,snapshot,createdByExtension);return snapshot;
    }catch(error){if(revoked(error))await denySession(captured,id);throw error;}
  }
  async function start(source,tabId){return exclusive('start',async owner=>{
    let captured,prepared=false;
    try{
      captured=await context({ticket:owner.ticket});await requirePermission(captured.base);await current(captured);
      const audio=await reconcile(captured);captured=await context({ticket:owner.ticket});
      const uncertain=await get(RUN);await current(captured);
      if(uncertain?.creationUncertain&&(uncertain.creationUncertain!==source||!inScope(uncertain,captured)||trackCreations[source].current?.scope!==creationScope(captured,uncertain.id)))throw fail('creation_recovery_required');
      if(audio.sources.some(item=>item.source===source))throw fail('source_already_active');
      if(audio.sources.length>=2)throw fail('track_limit');
      let streamId;
      if(source==='tab'){
        const selected=await get(SELECTED),[active]=await chrome.tabs.query({active:true,lastFocusedWindow:true});await current(captured);
        if(selected?.id!==tabId||active?.id!==tabId||Date.now()-selected.at>600000)throw fail('invoke_current_tab');
      }
      const selected=await get(SCOPE);await current(captured);
      if(inScope(selected,captured)){
        const snapshot=await readSession(captured,selected.id,{remember:true,createdByExtension:selected.createdByExtension===true});
        const capturePaused=selectedSession(snapshot,captured.auth?.tenantId).capture_paused;if(capturePaused)throw fail('session_capture_paused');
        if(snapshot.completed||snapshot.state==='completed')throw fail('session_completed');
        if(Number.isFinite(snapshot.expires_at)&&snapshot.expires_at<=Date.now()/1000)throw fail('content_unavailable');
        if(['draining','failed','deleted','expired','unavailable'].includes(snapshot.state)||snapshot.permissions?.capture!==true){
          await denySession(captured,selected.id);throw fail('capture_not_allowed');
        }
      }
      const capabilities=await api('/v1/capabilities',{context:captured});if(capabilities.provider_ready!==true)throw fail('provider_not_ready');
      if(source==='tab'){streamId=await chrome.tabCapture.getMediaStreamId({targetTabId:tabId});await current(captured);}
      await ensureOffscreen(captured);prepared=true;
      await offscreen('offscreen.prepare',{source,authExpiresAt:captured.auth.expiresAt,...(streamId?{streamId}:{})});await current(captured);
      let run=await get(RUN);await current(captured);
      if(!run){
        let id,owned=false,createdByExtension=false;
        if(inScope(selected,captured)){id=selected.id;owned=selected.permissions?.owner===true;createdByExtension=selected.createdByExtension===true;}
        else{
          const body={title:'浏览器粤语字幕',scenario:'meeting',language_pair:'yue-zh-CN'},creation=sessionCreation.begin(creationScope(captured),body);
          const response=await api('/v1/sessions',{method:'POST',body,context:captured,creation});
          const created=response?.session??response;if(!identifier(created?.id))throw fail('invalid_response');
          await current(captured);sessionCreation.succeed(creation);
          id=created.id;owned=true;createdByExtension=true;
        }
        run={id,...binding(captured),owned,createdByExtension,clientInstance:crypto.randomUUID(),tracks:[],drainConfirmed:false};
        await current(captured);await session.set({[RUN]:run});await current(captured);
      }
      if(!inScope(run,captured))throw fail('session_cleanup_required');
      const body={source_type:source,client_instance:run.clientInstance},pending=trackCreations[source],creation=pending.begin(creationScope(captured,run.id),body);
      // Persist uncertainty, never the key/body/token. Stop cannot complete an owned
      // session while the server may have created a grant we have not validated.
      run={...run,creationUncertain:source,drainConfirmed:false};
      await current(captured);await session.set({[RUN]:run});await current(captured);
      const created=await api('/v1/sessions/'+encodeURIComponent(run.id)+'/tracks',{method:'POST',body,context:captured,creation});
      if(!created?.track||!identifier(created.track.id)||typeof created.stream_token!=='string'||!created.stream_token||created.stream_token.length>=8192||typeof created.ws_url!=='string'||!Number.isInteger(created.track.epoch)||created.track.epoch<=0||created.track.epoch>0xffffffff||created.expires_in!==undefined&&(!Number.isFinite(created.expires_in)||created.expires_in<=0))throw fail('invalid_response');
      const url=streamEndpoint(captured.base,created.ws_url);
      await current(captured);
      run={...run,creationUncertain:false,drainConfirmed:false,tracks:[...(run.tracks||[]),{id:created.track.id,source}]};
      await session.set({[RUN]:run});await current(captured);pending.succeed(creation);
      await offscreen('offscreen.attach',{source,url,token:created.stream_token,epoch:created.track.epoch,sessionId:run.id,trackId:created.track.id,expiresIn:created.expires_in??300,authExpiresAt:captured.auth.expiresAt});await current(captured);
      return status(false);
    }catch(error){
      // Superseding logout/Stop owns cleanup. A late failed start must not stop new capture.
      if(owner.ticket===generation&&(prepared||!['source_already_active','track_limit','invoke_current_tab','login_required','permission_required','capture_not_allowed','session_capture_paused','session_completed','busy'].includes(error.code))){
        try{await stopAll({cancel:false,context:captured});}catch{if(!['creation_recovery_required','idempotency_window_expired','idempotency_result_unavailable','idempotency_conflict','idempotency_resource_deleted','invalid_idempotency_key','idempotency_limit'].includes(error.code))throw fail('session_cleanup_required');}
      }
      throw error;
    }
  });}
  async function renewTrack({source,sessionId,trackId}){
    const captured=await context(),run=await get(RUN);await current(captured);
    if(!inScope(run,captured)||run.id!==sessionId||!run.tracks?.some(track=>track.id===trackId&&track.source===source))throw fail('token_renewal_failed');
    try{
      const audio=await offscreen('offscreen.status');await current(captured);
      if(!audio.sources?.some(slot=>slot.source===source&&slot.sessionId===sessionId&&slot.trackId===trackId))throw fail('token_renewal_failed');
      const data=await api('/v1/sessions/'+encodeURIComponent(sessionId)+'/tracks/'+encodeURIComponent(trackId)+'/renew',{method:'POST',body:{},context:captured});
      if(typeof data.stream_token!=='string'||!data.stream_token||!Number.isFinite(data.expires_in)||data.expires_in<=0||data.track_id!==trackId)throw fail('invalid_response');
      return {stream_token:data.stream_token,expires_in:data.expires_in,track_id:data.track_id};
    }catch(error){if(captured.ticket===generation)void stopAll().catch(()=>{});throw error;}
  }
  async function selectTab(tab){if(!Number.isInteger(tab?.id))throw fail('invoke_current_tab');if(logins.busy||gates.busy)throw fail('busy');gates.invalidate();logins.invalidate();await session.set({[SELECTED]:{id:tab.id,at:Date.now()}});}
  async function chooseSession(captured,id,createdByExtension=false){
    // Never trust a list row or client-supplied permissions as authorization.
    const snapshot=await readSession(captured,id);selectedSession(snapshot,captured.auth?.tenantId);
    await clearSelection(captured);await saveSelection(captured,snapshot,createdByExtension);return status(false);
  }
  async function sessionRead(type,value){
    if(operation&&operation.kind!=='start'||type==='sessions.list'&&(management.busy||gates.busy))throw fail('busy');
    let captured=await context();captured=await syncWorkspace(captured);
    if(type==='sessions.list'){
      const data=await api('/v1/sessions',{context:captured});if(!Array.isArray(data?.sessions))throw fail('invalid_response');
      return {sessions:data.sessions.map(row=>selectedSession(row,captured.auth?.tenantId))};
    }
    const run=await get(RUN),selected=await get(SCOPE),last=await get(LAST);await current(captured);
    const target=[run,selected,last].find(item=>inScope(item,captured));if(!target)return null;
    if(type==='snapshot')return readSession(captured,target.id,{remember:inScope(selected,captured)&&selected.id===target.id,createdByExtension:selected?.createdByExtension===true});
    try{
      return await api('/v1/sessions/'+encodeURIComponent(target.id)+'/events?after='+encodeURIComponent(value.after)+(value.limit===undefined?'':'&limit='+value.limit),{context:captured});
    }catch(error){if(revoked(error))await denySession(captured,target.id);throw error;}
  }
  async function handle(value){
    // Routing validates exact extension senders; validate fields here too for direct callers/tests.
    const request=value?.channel===undefined?{...value,channel:message('worker','status').channel,target:'worker'}:value;
    if(!validMessage(request,'worker'))throw fail('invalid_extension_message');
    if(value.type.startsWith('captureGate.')){
      if(value.type==='captureGate.cancel')return gates.handle(value);
      if(operation||stopping||creating||requests.size||exportWork||directoryWork||contents.busy||management.busy||logins.busy)throw fail('gate_busy');
      return gates.handle(value);
    }
    if(value.type.startsWith('login.')){
      if(value.type==='login.cancel')return logins.handle(value);
      if(operation||stopping||creating||requests.size||exportWork||directoryWork||contents.busy||management.busy||gates.busy)throw fail('login_busy');
      // Reject old capability/ID before touching any loaded login baseline.
      exports.invalidate();contents.invalidate();management.invalidate();return logins.handle(value);
    }
    if(value.type.startsWith('manage.')){
      if(value.type==='manage.cancel')return management.handle(value);
      if(exportWork||directoryWork||contents.busy||logins.busy||gates.busy)throw fail('manage_busy');
      logins.invalidate();
      exports.invalidate();contents.invalidate();return management.handle(value);
    }
    if(value.type.startsWith('content.')){
      if(value.type==='content.cancel')return contents.handle(value);
      if(exportWork||management.busy||logins.busy||gates.busy)throw fail('content_busy');
      logins.invalidate();
      management.invalidate();
      // Invalidate only export handoffs, never an unrelated current content baseline.
      exports.invalidate();return contents.handle(value);
    }
    if(value.type.startsWith('export.')){
      if(value.type==='export.cancel')return exports.handle(value);
      if(contents.busy||management.busy||logins.busy||gates.busy)throw fail('export_busy');
      logins.invalidate();
      management.invalidate();contents.invalidate();exportWork++;
      try{return await exports.handle(value);}finally{exportWork--;}
    }
    if(value.type==='track.renew')return renewTrack(value);
    if(value.type==='status')return status();
    if(value.type==='stop.all')return stopAll();
    if(value.type==='configure')return exclusive('configure',async owner=>{
      const base=normalizeBase(value.base);await requirePermission(base);check(owner);
      await stopAll({cancel:false});check(owner);const captured=await context({anonymous:true,ticket:owner.ticket});
      await clearSelection(captured);await session.remove(AUTH);check(owner);await chrome.storage.local.set({[SETTINGS]:{base}});check(owner);return status(false);
    });
    if(value.type==='login')return exclusive('login',async owner=>{
      try{await stopAll({cancel:false});}catch(error){if(error.code!=='session_cleanup_required')throw error;}check(owner);
      const captured=await context({anonymous:true,ticket:owner.ticket});
      const data=await api('/v1/auth/client-login',{method:'POST',body:{email:value.email,password:value.password},anonymous:true,context:captured});
      if(typeof data.access_token!=='string'||!data.access_token||!Number.isFinite(data.expires_in)||data.expires_in<=0)throw fail('invalid_response');
      let identity={legacy:true,workspace:null};
      if(data.user!==undefined||data.tenant!==undefined){
        if(!identifier(data.user?.id))throw fail('invalid_response');
        const active=workspace(data.tenant);identity={legacy:false,userId:data.user.id,tenantId:active.id,workspace:active};
      }
      await clearSelection(captured);await current(captured);
      // Old resources are already stopped, but unconfirmed drain is never completed
      // using a new account's bearer. Re-login may discard that local cleanup record.
      await session.remove(RUN);await current(captured);
      await session.set({[AUTH]:{base:captured.base,token:data.access_token,expiresAt:Date.now()+data.expires_in*1000,generation:crypto.randomUUID(),...identity}});check(owner);return status(false);
    });
    if(value.type==='logout')return exclusive('logout',async owner=>{
      let error;
      try{await stopAll({cancel:false});}catch(problem){error=problem;}
      check(owner);await session.remove(AUTH);await session.remove(SCOPE);await session.remove(LAST);check(owner);
      if(error)throw error;return status(false);
    },{cancel:true});
    if(value.type==='workspaces.list'){
      if(operation||stopping||management.busy||logins.busy||gates.busy)throw fail('busy');directoryWork++;try{return (await workspaceList(await context())).data;}finally{directoryWork--;}
    }
    if(value.type==='workspaces.select')return exclusive('workspaces.select',async owner=>{
      let captured=await context({ticket:owner.ticket});await stopAll({cancel:false,context:captured});await clearSelection(captured);
      // Rotate even when selection fails/was already selected: in-flight UI scope is gone.
      const auth={...captured.auth,generation:crypto.randomUUID()};await current(captured);await session.set({[AUTH]:auth});
      captured=await context({ticket:owner.ticket});
      await api('/v1/workspaces/'+encodeURIComponent(value.tenantId)+'/select',{method:'POST',body:{},context:captured});
      await workspaceList(captured);check(owner);return status(false);
    });
    if(value.type==='sessions.select')return exclusive('sessions.select',async owner=>{
      let captured=await context({ticket:owner.ticket});captured=await syncWorkspace(captured);
      await stopAll({cancel:false,context:captured});return chooseSession(captured,value.sessionId);
    });
    if(value.type==='sessions.create')return exclusive('sessions.create',async owner=>{
      let captured=await context({ticket:owner.ticket});captured=await syncWorkspace(captured);await stopAll({cancel:false,context:captured});
      const body={title:value.title,scenario:value.scenario,language_pair:'yue-zh-CN'},creation=sessionCreation.begin(creationScope(captured),body);
      const response=await api('/v1/sessions',{method:'POST',body,context:captured,creation});
      const created=response?.session??response;if(!identifier(created?.id))throw fail('invalid_response');
      const result=await chooseSession(captured,created.id,true);await current(captured);sessionCreation.succeed(creation);return result;
    });
    if(value.type==='start.tab')return start('tab',value.tabId);
    if(value.type==='start.mic')return start('mic');
    if(value.type==='sessions.list'){if(management.busy||logins.busy||gates.busy)throw fail('busy');directoryWork++;try{return await sessionRead(value.type,value);}finally{directoryWork--;}}
    if(['snapshot','events'].includes(value.type)){if(logins.busy||gates.busy)throw fail('busy');return sessionRead(value.type,value);}
    throw fail('invalid_response');
  }
  return {handle,selectTab,reconcile,stopAll,status};
}
