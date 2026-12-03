import {message,isOwnSender} from './messages.mjs';
import {normalizeBase,originPattern} from './config.mjs';
import {createCaptionState} from './caption-state.mjs';
import {createCaptionFeed} from './caption-feed.mjs';
import {sanitizeInputDiagnostics} from './offscreen-core.mjs';
import {createExportPanel} from './export-panel.mjs';
import {createContentPanel} from './content-panel.mjs';
import {createSessionManagementPanel} from './management-panel.mjs';
import {validateRetentionDocument} from './session-management.mjs';
import {createLoginInventoryPanel} from './login-panel.mjs';
import {createCaptureGatePanel} from './capture-gate-panel.mjs';
import {validateCaptureGate} from './capture-gate.mjs';

const sourceLabels={requesting:'等待授权（尚未录音）',prepared:'授权已就绪，等待服务（尚未录音）',connecting:'连接服务（尚未录音）',connected:'服务已就绪（尚未录音）',starting:'启动采集处理器',capturing:'正在录音 / 上传',stopping:'音源已停止，整理尾段',draining:'音源已停止，等待识别 / 翻译尾段'};
const diagnosticLabels={warming_up:'等待处理后 PCM',no_frames:'尚未收到 PCM 帧',stalled:'PCM 帧已停滞',clipping:'电平削波偏多',all_zero:'窗口样本全零',near_silence:'电平接近静音',low_level:'电平偏低',signal_present:'已观察到电平'};
const workspaceRoles={org_admin:'空间管理员',member:'空间成员'};
const sessionStates={created:'已创建',idle:'待采集',active:'进行中',live:'正在采集',draining:'正在整理尾段',completed:'已完成',expired:'已过期',deleted:'已删除'};
const labels={permission_required:'请先授权所填后端地址。',login_required:'请先登录字幕服务。',login_failed:'登录失败，请检查账户和服务的客户端来源配置。',invoke_current_tab:'回到要收听的标签页，点击扩展图标，再点击采集。',NotAllowedError:'权限被拒绝；没有开始该音源采集。',NotFoundError:'没有可用的音频设备。',NotReadableError:'音频设备不可读取，请检查占用情况。',invalid_backend:'地址须为 HTTPS 或本机 HTTP，不能包含路径、凭据或参数。',session_cleanup_required:'本地音源已停止，但尾段或服务完成未确认。恢复连接后重试；未确认尾段不会标记为完整。重新登录可清除本地待处理会话。',source_already_active:'这个来源已在采集。',track_limit:'最多同时采集两个来源。',provider_not_ready:'服务的识别模型尚未准备好，未生成字幕。',capture_forbidden:'当前会话没有采集权限；仍可查看字幕。',session_completed:'当前会话已完成，请选择或新建其他会话。',session_expired:'会话或登录已过期，请刷新或重新登录。',workspace_required:'请先选择工作空间。',session_required:'请先选择字幕会话。',invalid_session_title:'请输入 1–200 字的会话名称。',invalid_scenario:'请选择对话或会议场景。',session_draining:'会话正在整理尾段，请等待完成后选择其他会话。'};
Object.assign(labels,{session_capture_paused:'新音轨准入已暂停；请先 Stop，再由控制者明确加载并恢复准入。恢复后须重新 Start，不会续传旧音频流。',invalid_response:'服务元数据未通过校验；未开始采集，请明确刷新。',idempotency_conflict:'同一创建操作的内容已变化，请先核对原会话。',idempotency_result_unavailable:'原音轨已连接、结束或过期，不能恢复创建结果；不会自动新建第二轨。',idempotency_resource_deleted:'原资源已删除，重试不会重新创建。',invalid_idempotency_key:'创建操作键无效，请核对客户端版本。',idempotency_limit:'未过期创建操作过多，请等待窗口到期后重试。',idempotency_window_expired:'创建重试窗口已到期，请先核对已有资源，再明确开始新操作。',creation_recovery_required:'创建结果未确认，请重试原操作或核对已有会话；不会自动创建第二个资源。',capture_not_allowed:labels.capture_forbidden,content_expired:labels.session_expired,content_unavailable:labels.session_expired,workspace_unavailable:labels.workspace_required,session_not_found:labels.session_required,resource_not_found:labels.session_required});

// Dependency injection is only for no-service DOM/message unit tests. Production
// still uses the extension page, and all reads/mutations go through its worker.
export function createSidepanel({document,window,chrome,navigator,FeedClass,now=()=>Date.now(),setInterval:repeat=globalThis.setInterval,clearInterval:cancel=globalThis.clearInterval}){
  const $=id=>document.getElementById(id);
  let busy=false,stopping=false,destroyed=false,uiGeneration=0,activeAction=null,refreshing=null;
  let exportBusy=false,exportPanel=null,contentBusy=false,contentPanel=null,managementBusy=false,managementPanel=null,loginBusy=false,loginPanel=null;
  let gateBusy=false,gatePanel=null;
  let managementMetadata=null,managementUnavailable=null;
  let state=null,workspaces=[],sessions=[],listsDirty=true,workspaceChoice=false,sessionChoice=false;
  const optionKeys={workspace:null,session:null};
  const listeners=[];
  let feed=null;
  const captionState=createCaptionState(()=>{feed?.reset();captions(null);clearPrivate();});
  if(FeedClass)feed=createCaptionFeed({FeedClass,send,now});
  const authenticated=()=>!!state?.authenticated&&!expiredAuth();
  const currentSession=()=>state?.run?.id||state?.selectedSession?.id||state?.lastSessionId||null;
  const canManage=()=>authenticated()&&!!state?.workspace?.id;
  const errorText=error=>labels[error?.code||error?.name]||'操作未完成。请检查服务连接、权限与模型状态；不会用模拟字幕替代。';
  function listen(id,type,fn){const node=$(id);node.addEventListener(type,fn);listeners.push(()=>node.removeEventListener(type,fn));}
  function expiry(value){if(value===undefined||value===null)return false;if(typeof value==='number')return value<=now();const parsed=Date.parse(value);return !Number.isNaN(parsed)&&parsed<=now();}
  function expiredAuth(){return state?.expired===true||expiry(state?.authExpiresAt);}
  function expiredSession(session){return session?.expired===true||session?.state==='expired'||session?.state==='deleted'||expiry(session?.expiresAt)||(typeof session?.expires_at==='number'&&session.expires_at*1000<=now());}
  function captureError(){
    if(!authenticated())return expiredAuth()?'session_expired':'login_required';
    if(!state.workspace?.id)return 'workspace_required';
    const selected=state.selectedSession;
    if(!selected?.id)return 'session_required';
    if(expiredSession(selected))return 'session_expired';
    if(selected.completed||selected.state==='completed')return 'session_completed';
    if(selected.state==='draining')return 'session_draining';
    if(Object.hasOwn(selected,'capture_paused')&&typeof selected.capture_paused!=='boolean')return 'invalid_response';
    if(selected.capture_paused===true)return 'session_capture_paused';
    if(selected.permissions?.capture!==true)return 'capture_forbidden';
    return null;
  }
  function contentIdentity(){return JSON.stringify([state?.base,!!state?.authenticated,state?.authGeneration??null,uiGeneration,state?.workspace?.id??null,state?.selectedSession?.id??null]);}
  // Credential/resource identity excludes operation tickets and locally invalidated permissions.
  const credentialIdentity=()=>JSON.stringify([state?.base,state?.authenticated===true,state?.authGeneration??null]);
  const managementIdentity=()=>JSON.stringify([credentialIdentity(),state?.workspace?.id??null,state?.selectedSession?.id??null]);
  const gateIdentity=()=>JSON.stringify([managementIdentity(),uiGeneration]);
  function observeManagementMetadata(snapshot){
    const selected=state?.selectedSession;
    if(!selected||snapshot?.id!==selected.id)return;
    const expiryKnown=Object.hasOwn(snapshot,'expires_at')&&(snapshot.expires_at===null||typeof snapshot.expires_at==='number'&&Number.isFinite(snapshot.expires_at));
    managementMetadata={key:managementIdentity(),at:now(),state:snapshot.state,completed:snapshot.completed,read:snapshot.permissions?.read===true,owner:snapshot.permissions?.owner===true,control:snapshot.permissions?.control===true,expiryKnown,expiresAt:snapshot.expires_at,allTracksEnded:Array.isArray(snapshot.tracks)&&snapshot.tracks.every(track=>track?.state==='ended')};
  }
  function managementScope(){
    const selected=state?.selectedSession,metadata=managementMetadata,key=managementIdentity(),fresh=metadata?.key===key&&now()-metadata.at>=0&&now()-metadata.at<=15000;
    const policyExpired=managementUnavailable?.key===key&&managementUnavailable.expired,sessionExpired=policyExpired||expiredSession(selected)||metadata?.key===key&&metadata.expiryKnown&&metadata.expiresAt!==null&&metadata.expiresAt*1000<=now();
    return {authenticated:authenticated(),base:state?.base,authGeneration:state?.authGeneration,uiGeneration,tenantId:state?.workspace?.id,sessionId:selected?.id,owner:selected?.permissions?.owner===true&&(!fresh||metadata.owner),read:selected?.permissions?.read===true&&(!fresh||metadata.read),idle:!state?.run&&!state?.sources?.length,sessionState:fresh?metadata.state:null,allTracksEnded:fresh&&metadata.allTracksEnded,snapshotFresh:fresh,sessionExpiryKnown:fresh&&metadata.expiryKnown,sessionExpired:!!sessionExpired,completed:fresh?metadata.completed:selected?.completed};
  }
  function gateScope(){
    const current=managementScope(),metadata=managementMetadata;
    return {...current,authenticated:state?.authenticated===true&&current.authenticated,control:state?.selectedSession?.permissions?.control===true&&(!current.snapshotFresh||metadata?.control===true)};
  }
  function clearExpiredContent(policy){
    const key=managementIdentity();managementUnavailable={key,expired:policy.expired};managementMetadata=null;
    feed?.reset();captions(null);exportPanel?.reset();contentPanel?.reset();
    if(state?.selectedSession?.id===policy.session_id)state={...state,selectedSession:{...state.selectedSession,expired:policy.expired,permissions:{...state.selectedSession.permissions,read:false,edit:false,export:false,capture:false,control:false}}};
    renderControls();
  }
  async function send(type,fields={}){
    const ticket=captionState.ticket(),generation=uiGeneration,contentTicket=contentIdentity(),credentialTicket=credentialIdentity(),resourceTicket=managementIdentity(),gateTicket=gateIdentity();
    const result=await chrome.runtime.sendMessage(message('worker',type,fields));
    if(!result?.ok){
      const error=new Error();error.code=result?.error;
      if(type!=='captureGate.cancel'&&type.startsWith('captureGate.')&&!destroyed){
        // Credential 401 outranks operation nonce, Cancel and selected-resource changes.
        if(error.code==='gate_login_required'&&credentialTicket===credentialIdentity()){
          captionState.invalidate();state={...state,authenticated:false,authGeneration:null,workspace:null,selectedSession:null,lastSessionId:null,run:null,sources:[]};renderControls();
        }else if(gateTicket===gateIdentity()&&['gate_forbidden','gate_expired','gate_scope_changed','gate_permission_required'].includes(error.code)){
          // Known current-resource denial clears newer private baselines before panel nonce checks.
          captionState.invalidate();state={...state,selectedSession:state?.selectedSession?{...state.selectedSession,permissions:{...state.selectedSession.permissions,read:false,owner:false,edit:false,export:false,capture:false,control:false}}:null};renderControls();
        }
      }
      if(type!=='manage.cancel'&&type.startsWith('manage.')&&!destroyed){
        // Current credential 401 applies before nonce/cancel; old credential identity loses first.
        if(error.code==='manage_login_required'&&credentialTicket===credentialIdentity()){
          captionState.invalidate();state={...state,authenticated:false,authGeneration:null,workspace:null,selectedSession:null,lastSessionId:null,run:null,sources:[]};renderControls();
        }else if(resourceTicket===managementIdentity()&&['manage_forbidden','manage_expired','manage_scope_changed','manage_permission_required'].includes(error.code)){
          captionState.invalidate();state={...state,selectedSession:state?.selectedSession?{...state.selectedSession,permissions:{...state.selectedSession.permissions,read:false,owner:false,edit:false}}:null};renderControls();
        }
      }
      // Authority denials apply to these credentials even after a local cancel,
      // but never to a newly selected account/session or to cancel acknowledgements.
      if(type!=='content.cancel'&&type.startsWith('content.')&&!destroyed&&contentTicket===contentIdentity()){
        if(error.code==='content_login_required'){
          captionState.invalidate();state={...state,authenticated:false,authGeneration:null,workspace:null,selectedSession:null,lastSessionId:null,run:null,sources:[]};renderControls();
        }else if(['content_forbidden','content_gone','content_expired','content_permission_required'].includes(error.code)){
          captionState.invalidate();state={...state,selectedSession:state?.selectedSession?{...state.selectedSession,permissions:{...state.selectedSession.permissions,read:false,owner:false,edit:false}}:null};renderControls();
        }
      }
      if(type!=='export.cancel'&&type.startsWith('export.')&&validRead(ticket,generation)&&error.code==='export_login_required'){
        captionState.invalidate();state={...state,authenticated:false,authGeneration:null,workspace:null,selectedSession:null,lastSessionId:null,run:null,sources:[]};renderControls();
      }
      if(!type.startsWith('captureGate.')&&!type.startsWith('login.')&&type!=='content.cancel'&&type!=='manage.cancel'&&validRead(ticket,generation)&&['capture_not_allowed','content_expired','content_unavailable','workspace_unavailable','session_not_found','resource_not_found'].includes(error.code)){
        captionState.invalidate();state={...state,selectedSession:null,lastSessionId:null,run:null,...(error.code==='workspace_unavailable'?{workspace:null}:{})};
        renderControls();$('status').textContent=errorText(error);
      }
      throw error;
    }
    if(type==='captureGate.save'&&!destroyed&&gateTicket===gateIdentity()){
      // A validated policy receipt can only restrict capture; it is never permission to record.
      try{
        const value=result.data,policy=validateCaptureGate(value?.document,state?.selectedSession?.id);
        const keys=['clientRequestId','loadToken','sessionId','tenantId','document'];
        if(value&&typeof value==='object'&&!Array.isArray(value)&&Object.keys(value).length===keys.length&&keys.every(key=>Object.hasOwn(value,key))&&value.clientRequestId===fields.clientRequestId&&value?.loadToken===fields.loadToken&&value?.sessionId===state?.selectedSession?.id&&value?.tenantId===state?.workspace?.id&&typeof fields.paused==='boolean'&&Number.isSafeInteger(fields.expectedVersion)&&fields.expectedVersion>=0&&fields.expectedVersion<Number.MAX_SAFE_INTEGER&&policy.version===fields.expectedVersion+1&&policy.paused===fields.paused){
          state={...state,selectedSession:{...state.selectedSession,capture_paused:policy.paused,permissions:{...state.selectedSession.permissions,capture:false}}};renderControls();
        }
      }catch{}
    }
    if(['manage.retention.load','manage.retention.save'].includes(type)&&!destroyed&&resourceTicket===managementIdentity()){
      // Validate before clearing private content. The owner metadata receipt may survive expiry.
      try{
        const policy=validateRetentionDocument(result.data?.document,state?.selectedSession?.id),saving=type==='manage.retention.save';
        const same=result.data?.clientRequestId===fields.clientRequestId&&result.data?.sessionId===state?.selectedSession?.id&&result.data?.tenantId===state?.workspace?.id;
        const valid=saving?result.data?.loadToken===fields.loadToken&&policy.version===fields.expectedVersion+1&&policy.retention_days===fields.retentionDays:typeof result.data?.loadToken==='string'&&/^[A-Za-z0-9_-]{16,128}$(?![\s\S])/.test(result.data.loadToken)&&Number.isSafeInteger(result.data?.expiresAtMs)&&result.data.expiresAtMs>now()&&result.data.expiresAtMs<=now()+300000;
        if(policy.accessible===false&&same&&valid)clearExpiredContent(policy);
      }catch{}
    }
    return result.data;
  }
  function placeholder(id,text){const option=document.createElement('option');option.value='';option.textContent=text;$(id).replaceChildren(option);$(id).value='';optionKeys[id]=null;}
  function clearPrivate(){
    managementMetadata=null;managementUnavailable=null;gatePanel?.reset();loginPanel?.reset();managementPanel?.reset();exportPanel?.reset();contentPanel?.reset();
    // Invalidate before any await; a later control repaint cannot revive old levels.
    if(state)state={...state,sources:[]};
    for(const source of ['tab','mic']){$(source+'-diagnostics').textContent='';$(source+'-diagnostics').hidden=true;}
    workspaces=[];sessions=[];listsDirty=true;workspaceChoice=false;sessionChoice=false;
    $('session-title').value='';$('scenario').value='conversation';$('email').value='';$('password').value='';$('export-metadata').textContent='';
    placeholder('workspace','刷新后选择工作空间');placeholder('session','刷新后选择字幕会话');
    $('workspace-state').textContent='尚未选择工作空间';$('selected-session-state').textContent='尚未选择会话';$('session-permissions').textContent='会话权限尚未确认';
  }
  function managementLink(base){
    const link=$('web-management');link.removeAttribute('href');link.hidden=true;
    link.setAttribute('rel','noopener noreferrer');link.setAttribute('referrerpolicy','no-referrer');
    try{link.setAttribute('href',normalizeBase(base)+'/');link.hidden=false;}catch{}
  }
  function sessionRole(selected){
    const permissions=selected?.permissions;if(!permissions)return '会话权限尚未确认';
    if(permissions.owner)return '会话所有者 · 可采集与管理';
    const roles=[];if(permissions.capture)roles.push('采集者');if(permissions.control)roles.push('控制者');
    if(!roles.length&&permissions.read)roles.push('只读查看者');
    return roles.length?'会话角色：'+roles.join(' / '):'当前会话无可用权限';
  }
  function renderDiagnostics(source,slot){
    const node=$(source+'-diagnostics'),sessionId=state?.run?.id;
    const scoped=authenticated()&&!stopping&&!!sessionId&&(!state.selectedSession?.id||state.selectedSession.id===sessionId)&&slot?.sessionId===sessionId&&['starting','capturing'].includes(slot.state);
    const diagnostics=scoped?sanitizeInputDiagnostics(slot.diagnostics,source):null;
    node.hidden=!diagnostics;node.textContent='';if(!diagnostics)return;
    const rate=diagnostics.input_sample_rate===null?'未知':Math.round(diagnostics.input_sample_rate)+' Hz';
    node.textContent='输入电平：'+diagnosticLabels[diagnostics.state]+' · 上下文采样率 '+rate+' → '+diagnostics.processed_sample_rate+' Hz'
      +' · 已运行 '+Math.floor(diagnostics.elapsed_ms/1000)+' 秒 · 最近 '+Math.round(diagnostics.window_audio_ms)+' ms / '+diagnostics.observed_frames+' 帧 / '+diagnostics.observed_samples+' 样本'
      +' · RMS '+diagnostics.rms.toFixed(4)+' / 峰值 '+diagnostics.peak.toFixed(4)+' · 零值 '+(diagnostics.zero_ratio*100).toFixed(1)+'% / 削波 '+(diagnostics.clip_ratio*100).toFixed(1)+'%';
  }
  function renderControls(){
    const auth=authenticated(),manage=canManage(),blocked=busy||stopping||exportBusy||contentBusy||managementBusy||loginBusy||gateBusy;
    $('login-form').hidden=auth;$('logout').hidden=!state?.authenticated;
    for(const id of ['authorize','login'])$(id).disabled=blocked;
    for(const id of ['base','email','password'])$(id).disabled=blocked;
    // Logout and the global stop are escape routes even during a pending grant/read.
    $('logout').disabled=false;$('stop').disabled=false;
    $('refresh-workspaces').disabled=blocked||!auth;$('workspace').disabled=blocked||!auth||!workspaces.length;
    $('select-workspace').disabled=blocked||!auth||!$('workspace').value;
    $('refresh-sessions').disabled=blocked||!manage;$('session').disabled=blocked||!manage||!sessions.length;
    $('select-session').disabled=blocked||!manage||!$('session').value;
    for(const id of ['session-title','scenario','create-session'])$(id).disabled=blocked||!manage;
    const reason=captureError();$('capture-state').textContent=reason?labels[reason]:'当前会话允许采集；每个音源仍需独立授权。';
    for(const source of ['tab','mic']){
      const slot=Array.isArray(state?.sources)?state.sources.find(item=>item?.source===source):null;
      renderDiagnostics(source,slot);
      $(source+'-state').textContent=slot?'采集状态：'+(sourceLabels[slot.state]||slot.state):source==='tab'?'尚未采集':'独立授权，不在扬声器自回放';
      $('start-'+source).disabled=blocked||!!reason||!!slot;
    }
    exportPanel?.update();contentPanel?.update();managementPanel?.update();loginPanel?.update();gatePanel?.update();
  }
  function render(next){
    if(!next||destroyed)return;
    // Invalidate export synchronously, before adopting a new identity or session.
    if(exportIdentity(state)!==exportIdentity(next)){managementMetadata=null;managementUnavailable=null;gatePanel?.reset();loginPanel?.reset();managementPanel?.reset();exportPanel?.invalidate();contentPanel?.reset();}
    captionState.observe(next);state=next;feed?.observe(next);
    if(document.activeElement!==$('base'))$('base').value=state.base;
    managementLink(state.base);
    $('login-form').hidden=authenticated();$('logout').hidden=!state.authenticated;
    const workspace=state.workspace;
    $('workspace-state').textContent=workspace?workspace.name+(workspace.role?' · '+(workspaceRoles[workspace.role]||workspace.role):''):'尚未选择工作空间';
    const selected=state.selectedSession;
    $('selected-session-state').textContent=selected?selected.title+' · '+(selected.completed?'已完成':sessionStates[selected.state]||selected.state||'状态待确认'):'尚未选择会话';
    $('session-permissions').textContent=sessionRole(selected);
    $('session-state').textContent=state.run?.id?'会话进行中':currentSession()?'会话可查看':'未开始';
    paintOptions();renderControls();
  }
  function paintOptions(){
    for(const [id,rows,selected,pending] of [['workspace',workspaces,state?.workspace?.id,workspaceChoice],['session',sessions,state?.selectedSession?.id,sessionChoice]]){
      // A native select may have an open picker. Do not replace its options or
      // selected value during ordinary polling; unsubmitted choices also survive.
      if(document.activeElement===$(id)||pending)continue;
      const key=JSON.stringify([rows,selected]);if(key===optionKeys[id])continue;
      const fragment=document.createDocumentFragment(),empty=document.createElement('option');
      empty.value='';empty.textContent=rows.length?'请选择'+(id==='workspace'?'工作空间':'会话'):id==='workspace'?'暂无可用工作空间':'暂无可见会话';fragment.append(empty);
      for(const row of rows){
        const option=document.createElement('option');option.value=row.id;
        option.textContent=id==='workspace'?row.name+(row.role?' · '+(workspaceRoles[row.role]||row.role):''):row.title+' · '+(row.completed?'已完成':sessionStates[row.state]||row.state||'状态待确认');
        fragment.append(option);
      }
      $(id).replaceChildren(fragment);$(id).value=rows.some(row=>row.id===selected)?selected:'';optionKeys[id]=key;
    }
  }
  function validRead(ticket,generation){return !destroyed&&!stopping&&generation===uiGeneration&&captionState.accepts(ticket);}
  async function refreshLists({force=false,generation=uiGeneration}={}){
    if(!authenticated()||(!force&&!listsDirty))return;
    const ticket=captionState.ticket();
    const result=await send('workspaces.list');
    if(!validRead(ticket,generation))return;
    if(!Array.isArray(result?.workspaces))throw {code:'invalid_response'};
    // A list from a different selected tenant must never populate the old UI.
    if(result.active_tenant_id&&result.active_tenant_id!==state.workspace?.id){listsDirty=true;return;}
    workspaces=result.workspaces.filter(row=>typeof row?.id==='string'&&typeof row?.name==='string');
    if(canManage()){
      const listed=await send('sessions.list');if(!validRead(ticket,generation))return;
      if(!Array.isArray(listed?.sessions))throw {code:'invalid_response'};
      sessions=listed.sessions.filter(row=>typeof row?.id==='string'&&typeof row?.title==='string');
    }else sessions=[];
    listsDirty=false;paintOptions();renderControls();
  }
  async function action(work,{scope=false,interrupt=false,text='操作已完成。'}={}){
    if((busy||stopping||exportBusy||contentBusy||managementBusy||loginBusy||gateBusy)&&!interrupt)return;
    managementMetadata=null;managementUnavailable=null;gatePanel?.reset();loginPanel?.reset();managementPanel?.reset();exportPanel?.reset();contentPanel?.reset();
    if(scope){uiGeneration++;refreshing=null;captionState.invalidate();}
    if(interrupt)stopping=false;
    const generation=uiGeneration,operation={};activeAction=operation;busy=true;
    const valid=()=>!destroyed&&activeAction===operation&&generation===uiGeneration;
    let ticket=captionState.ticket();const workValid=()=>valid()&&captionState.accepts(ticket);
    renderControls();$('status').textContent='正在处理，请稍候；仍可随时停止全部采集。';
    try{
      const pending=work(workValid);ticket=captionState.ticket();
      const next=await pending;if(!workValid())return;if(next)render(next);ticket=captionState.ticket();
      const confirmed=await send('status');if(!workValid())return;render(confirmed);ticket=captionState.ticket();
      await refreshLists({generation});if(workValid())$('status').textContent=text;
    }catch(error){if(workValid())$('status').textContent=errorText(error);}
    finally{if(activeAction===operation){activeAction=null;busy=false;renderControls();}}
  }
  listen('server-form','submit',event=>{
    event.preventDefault();if(busy||stopping||exportBusy||contentBusy||managementBusy||loginBusy||gateBusy)return;let base;
    try{base=normalizeBase($('base').value);}catch{$('status').textContent=labels.invalid_backend;return;}
    // Host permission must begin within this explicit gesture, never a poll.
    let permission;try{permission=chrome.permissions.request({origins:[originPattern(base)]});}catch(error){$('status').textContent=errorText(error);return;}
    void action(async valid=>{if(!await permission)throw {code:'permission_required'};if(valid())return send('configure',{base});},{scope:true});
  });
  listen('login-form','submit',event=>{
    event.preventDefault();if(busy||stopping||exportBusy||contentBusy||managementBusy||loginBusy||gateBusy)return;
    const email=$('email').value,password=$('password').value;
    void action(()=>send('login',{email,password}),{scope:true});
  });
  listen('logout','click',()=>{
    // No await before invalidation. It also cancels the UI continuation of an
    // in-flight mic grant/action; a late grant is stopped before checking valid().
    void action(()=>{const base=state?.base;render({base,authenticated:false,authGeneration:null,workspace:null,selectedSession:null,lastSessionId:null,run:null,sources:[]});return send('logout');},{scope:true,interrupt:true,text:'已退出账户，侧栏字幕与私密草稿已清空。'});
  });
  listen('workspace-form','submit',event=>{
    event.preventDefault();const tenantId=$('workspace').value;
    if(!authenticated()||!workspaces.some(row=>row.id===tenantId))return;
    void action(()=>send('workspaces.select',{tenantId}),{scope:true});
  });
  listen('session-form','submit',event=>{
    event.preventDefault();const sessionId=$('session').value;
    if(!canManage()||!sessions.some(row=>row.id===sessionId))return;
    void action(()=>send('sessions.select',{sessionId}),{scope:true});
  });
  listen('create-session-form','submit',event=>{
    event.preventDefault();if(busy||stopping||exportBusy||contentBusy||managementBusy||loginBusy||gateBusy||!canManage())return;
    const title=$('session-title').value.trim(),scenario=$('scenario').value;
    if(!title||title.length>200){$('status').textContent=labels.invalid_session_title;return;}
    if(!['conversation','meeting'].includes(scenario)){$('status').textContent=labels.invalid_scenario;return;}
    void action(()=>send('sessions.create',{title,scenario}),{scope:true});
  });
  for(const [id,flag] of [['workspace','workspace'],['session','session']]){
    listen(id,'change',()=>{if(flag==='workspace')workspaceChoice=true;else sessionChoice=true;renderControls();});
    listen(id,'blur',()=>{paintOptions();renderControls();});
  }
  listen('refresh-workspaces','click',()=>void action(async()=>{await refreshLists({force:true});}));
  listen('refresh-sessions','click',()=>void action(async()=>{await refreshLists({force:true});}));
  listen('start-tab','click',()=>{
    if(busy||stopping||exportBusy||contentBusy||managementBusy||loginBusy||gateBusy||captureError())return;
    void action(async valid=>{
      const [tab]=await chrome.tabs.query({active:true,lastFocusedWindow:true});if(!valid())return;
      if(tab?.id!==state.selectedTabId)throw {code:'invoke_current_tab'};
      if(captureError())throw {code:captureError()};return send('start.tab',{tabId:tab.id});
    });
  });
  listen('start-mic','click',()=>{
    if(busy||stopping||exportBusy||contentBusy||managementBusy||loginBusy||gateBusy||captureError())return;
    // Independently obtain consent in a visible user gesture; even a canceled
    // request can grant later, and every such temporary track must be disposed.
    managementMetadata=null;managementUnavailable=null;gatePanel?.reset();managementPanel?.reset();
    let permission;try{permission=navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true},video:false});}catch(error){$('status').textContent=errorText(error);return;}
    void action(async valid=>{
      const stream=await permission;try{for(const track of stream.getTracks())track.stop();}finally{if(!valid())return;}
      if(captureError())throw {code:captureError()};return send('start.mic');
    });
  });
  listen('stop','click',()=>{
    managementMetadata=null;managementUnavailable=null;gatePanel?.reset();loginPanel?.reset();managementPanel?.reset();exportPanel?.reset();contentPanel?.reset();
    uiGeneration++;activeAction=null;busy=false;stopping=true;captionState.invalidate();renderControls();
    const generation=uiGeneration;
    void send('stop.all').then(next=>{
      if(destroyed||generation!==uiGeneration)return;render(next);$('status').textContent='全部本地采集、音轨与连接已释放。';
    }).catch(error=>{if(!destroyed&&generation===uiGeneration)$('status').textContent=labels[error.code]||'本地停止请求未确认，请在扩展管理页停用扩展。';
    }).finally(()=>{if(!destroyed&&generation===uiGeneration){stopping=false;renderControls();}});
  });
  function captions(snapshot){
    const rows=Array.isArray(snapshot?.segments)?snapshot.segments:[];
    const tracks=new Map((snapshot?.tracks||[]).map(track=>[track.id,track.source_type]));
    const fragment=document.createDocumentFragment(),key=row=>row.track_id+':'+(row.segment_id??row.id);
    const drafts=new Map((Array.isArray(snapshot?.caption_translation_drafts)?snapshot.caption_translation_drafts:[]).map(row=>[key(row),row]));
    for(const row of rows.slice(-100)){
      const article=document.createElement('article'),source=tracks.get(row.track_id);article.className='caption '+(source==='mic'?'mic':'tab');
      const tag=document.createElement('small');tag.textContent=(source==='mic'?'本地麦克风':source==='tab'?'远端标签页':'服务音轨')+' · '+Math.floor((row.start_ms||0)/1000)+'s';article.append(tag);
      for(const [key,klass] of [['source_text','original'],['translated_text','translated']])if(typeof row[key]==='string'&&row[key]){const text=document.createElement('p');text.className=klass;text.textContent=row[key];article.append(text);}
      const draft=row.is_final===false?drafts.get(key(row)):null;
      if(draft){
        const label=document.createElement('small');label.className='translation-draft-label';label.textContent='机器快译草稿·可修订 · 候选依据：'+(draft.source_basis==='observed-prefix'?'观察前缀':'最长等待')+'；非定稿';
        const text=document.createElement('p');text.className='translation-draft';text.textContent=draft.translated_text;article.append(label,text);
      }
      fragment.append(article);
    }
    $('captions').replaceChildren(fragment);$('empty').hidden=rows.length>0;contentPanel?.update(snapshot);
  }
  // Integration seam: the lead wires the shared events feed here. Keep snapshot
  // readable for metadata/refresh; this hook must retain its read-generation guard.
  async function refreshCaptions(next,ticket,generation=uiGeneration){
    if(!next.authenticated||!currentSession())return;
    if(managementUnavailable?.key===managementIdentity()||expiredSession(state?.selectedSession)){captions(null);exportPanel?.reset();contentPanel?.reset();managementPanel?.update();return;}
    const snapshot=feed?await feed.read(next,{isCurrent:()=>validRead(ticket,generation)}):await send('snapshot');
    if(validRead(ticket,generation)&&snapshot){
      if(managementUnavailable?.key===managementIdentity()){captions(null);return;}
      if(Object.hasOwn(snapshot,'capture_paused')&&typeof snapshot.capture_paused!=='boolean'){
        if(state?.selectedSession?.id===snapshot.id)state={...state,selectedSession:{...state.selectedSession,permissions:{...state.selectedSession.permissions,capture:false}}};
        throw {code:'invalid_response'};
      }
      observeManagementMetadata(snapshot);
      if(state?.selectedSession?.id===snapshot.id){state={...state,selectedSession:{...state.selectedSession,state:snapshot.state,completed:snapshot.completed,capture_paused:snapshot.capture_paused??false,permissions:snapshot.capture_paused===true?{...(snapshot.permissions??state.selectedSession.permissions),capture:false}:snapshot.permissions??state.selectedSession.permissions,...(snapshot.expires_at!==undefined?{expires_at:snapshot.expires_at}:{})}};}
      if(expiredSession(state?.selectedSession)){captions(null);exportPanel?.reset();contentPanel?.reset();}else captions(snapshot);
      renderControls();
    }
  }
  async function refresh(){
    if(busy||stopping||managementBusy||loginBusy||gateBusy||destroyed||document.hidden||refreshing)return;
    const operation={};refreshing=operation;const generation=uiGeneration;let ticket=captionState.ticket();
    try{
      const next=await send('status');if(!validRead(ticket,generation))return;render(next);ticket=captionState.ticket();
      if(next.lastError)$('status').textContent='音源或上传已中断。请检查权限/连接，然后重新开始。';
      await refreshLists({generation});if(validRead(ticket,generation))await refreshCaptions(next,ticket,generation);
    }catch(error){if(validRead(ticket,generation)){captionState.invalidate();renderControls();$('status').textContent=labels[error.code]||'字幕状态未确认，已清空当前显示。请检查服务或重新登录。';}}
    finally{if(refreshing===operation){refreshing=null;managementPanel?.update();gatePanel?.update();}}
  }
  const exportIdentity=value=>JSON.stringify([value?.base,!!value?.authenticated,value?.authGeneration??null,value?.workspace?.id??null,value?.selectedSession?.id??null]);
  exportPanel=createExportPanel({document,window,send,clock:now,isBlocked:()=>busy||stopping||contentBusy||managementBusy||loginBusy||gateBusy||destroyed,onBusyChange:value=>{exportBusy=value;if(value){gatePanel?.reset();loginPanel?.reset();managementPanel?.reset();contentPanel?.reset();}renderControls();},getScope:()=>({authenticated:authenticated(),base:state?.base,authGeneration:state?.authGeneration,uiGeneration,tenantId:state?.workspace?.id,sessionId:state?.selectedSession?.id,read:state?.selectedSession?.permissions?.read===true,export:state?.selectedSession?.permissions?.export===true,idle:!state?.run&&!state?.sources?.length&&!expiredSession(state?.selectedSession)})});
  contentPanel=createContentPanel({document,window,send,clock:now,isBlocked:()=>busy||stopping||exportBusy||managementBusy||loginBusy||gateBusy||destroyed,onBusyChange:value=>{contentBusy=value;if(value){gatePanel?.reset();loginPanel?.reset();managementPanel?.reset();exportPanel?.reset();}renderControls();},getScope:()=>({authenticated:authenticated(),base:state?.base,authGeneration:state?.authGeneration,uiGeneration,tenantId:state?.workspace?.id,sessionId:state?.selectedSession?.id,read:state?.selectedSession?.permissions?.read===true,owner:state?.selectedSession?.permissions?.owner===true,edit:state?.selectedSession?.permissions?.edit===true,idle:!state?.run&&!state?.sources?.length&&!expiredSession(state?.selectedSession)})});
  managementPanel=createSessionManagementPanel({document,window,send,clock:now,getScope:managementScope,isBlocked:()=>busy||stopping||contentBusy||exportBusy||loginBusy||gateBusy||!!refreshing||destroyed,onBusyChange:value=>{managementBusy=value;if(value){gatePanel?.reset();loginPanel?.reset();exportPanel?.reset();contentPanel?.reset();}renderControls();}});
  // Account-only: no selected workspace, session, content/provider permission or snapshot.
  loginPanel=createLoginInventoryPanel({document,window,send,clock:now,getScope:()=>({base:state?.base,authenticated:authenticated(),authGeneration:state?.authGeneration,idle:!state?.run&&!state?.sources?.length}),isBlocked:()=>busy||stopping||contentBusy||exportBusy||managementBusy||gateBusy||!!refreshing||destroyed,onBusyChange:value=>{loginBusy=value;if(value){gatePanel?.reset();managementPanel?.reset();exportPanel?.reset();contentPanel?.reset();}renderControls();},onAccountInvalidated:accountKey=>{
    if(destroyed||accountKey!==credentialIdentity())return;
    // Worker already fences full credentials and releases only this extension's
    // owned sources. Clear synchronously here; never issue a second HTTP logout
    // or an unscoped delayed stop that could erase a successor login.
    uiGeneration++;activeAction=null;busy=false;stopping=false;refreshing=null;
    const base=state?.base;state={base,authenticated:false,authGeneration:null,workspace:null,selectedSession:null,lastSessionId:null,run:null,sources:[]};
    captionState.invalidate();render(state);$('status').textContent='当前登录凭据已失效；侧栏字幕、私密草稿与本地账户状态已清空。请重新登录。';
  }});
  gatePanel=createCaptureGatePanel({document,window,send,clock:now,getScope:gateScope,isBlocked:()=>busy||stopping||contentBusy||exportBusy||managementBusy||loginBusy||!!refreshing||destroyed,onBusyChange:value=>{gateBusy=value;if(value){loginPanel?.reset();managementPanel?.reset();exportPanel?.reset();contentPanel?.reset();}renderControls();}});
  const onMessage=(_value,sender)=>{if(!isOwnSender(sender,chrome.runtime))return false;return false;};
  chrome.runtime.onMessage.addListener(onMessage);
  const polling=repeat(refresh,1000);
  function destroy(){if(destroyed)return;destroyed=true;uiGeneration++;activeAction=null;gatePanel?.destroy();loginPanel?.destroy();managementPanel?.destroy();contentPanel?.destroy();exportPanel?.destroy();cancel(polling);captionState.invalidate();for(const remove of listeners)remove();chrome.runtime.onMessage.removeListener?.(onMessage);window.removeEventListener('pagehide',destroy);}
  window.addEventListener('pagehide',destroy,{once:true});renderControls();
  const ready=refresh();
  return {ready,refresh,refreshCaptions,render,destroy,exportPanel,contentPanel,managementPanel,loginPanel,gatePanel};
}

if(globalThis.document&&globalThis.chrome?.runtime&&globalThis.window){
  // Only the extension page loads published shared assets; importing tests starts no runtime.
  void import('./shared/event-feed.mjs').then(({SessionEventFeed})=>createSidepanel({document:globalThis.document,window:globalThis.window,chrome:globalThis.chrome,navigator:globalThis.navigator,FeedClass:SessionEventFeed})).catch(()=>{const status=globalThis.document.getElementById('status');if(status)status.textContent='共享字幕模块未构建完整，请重新构建扩展；尚未启动采集。';});
}
