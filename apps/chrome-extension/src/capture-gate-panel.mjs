import {validateCaptureGate,CAPTURE_GATE_ERRORS} from './capture-gate.mjs';

// The gate baseline is independent of caption/session versions and exists only in this closure.
const identifier=value=>typeof value==='string'&&/^[A-Za-z0-9_-]{1,128}$(?![\s\S])/.test(value);
const nonce=value=>typeof value==='string'&&/^[A-Za-z0-9_-]{16,128}$(?![\s\S])/.test(value);
const account=scope=>JSON.stringify([scope?.base,scope?.authenticated===true,scope?.authGeneration??null]);
const identity=scope=>JSON.stringify([account(scope),scope?.uiGeneration??null,scope?.tenantId,scope?.sessionId]);
const selected=scope=>scope?.authenticated===true&&typeof scope.base==='string'&&!!scope.base&&scope.authGeneration!==undefined&&scope.authGeneration!==null&&identifier(scope.tenantId)&&identifier(scope.sessionId);
const invalid=()=>Object.assign(new Error('gate_invalid_response'),{code:'gate_invalid_response'});
const empty=()=>({load:async()=>false,save:async()=>false,cancel(){},reset(){},update(){},destroy(){},get busy(){return false;}});
function exact(value,keys){if(!value||typeof value!=='object'||Array.isArray(value)||Object.keys(value).length!==keys.length||keys.some(key=>!Object.hasOwn(value,key)))throw invalid();}

export function createCaptureGatePanel({document,window,send,getScope=()=>({}),isBlocked=()=>false,onBusyChange=()=>{},clock=Date.now,crypto=globalThis.crypto}={}){
  const names=['panel','load','action','confirmed','confirmation-label','save','cancel','version','state','status'];
  let nodes;try{nodes=Object.fromEntries(names.map(name=>[name,document?.getElementById('capture-gate-'+name)]));}catch{return empty();}
  if(Object.values(nodes).some(node=>!node))return empty();
  const $=name=>nodes[name],listeners=[],scope=()=>getScope()??{};
  let active=null,loaded=null,confirmation=null,generation=0,destroyed=false,observed=null,timer=null;
  const status=text=>{$('status').textContent=text;};
  const permitted=()=>selected(scope())&&scope().read===true&&scope().control===true;
  const available=()=>!destroyed&&!document?.hidden&&!isBlocked()&&permitted()&&scope().idle===true&&scope().sessionExpired!==true;
  const writable=()=>available()&&scope().snapshotFresh===true&&scope().sessionExpiryKnown===true&&scope().sessionExpired===false&&scope().sessionState==='idle'&&scope().allTracksEnded===true&&scope().completed===false;
  const sameAccount=owner=>!destroyed&&owner.account===account(scope());
  const sameScope=owner=>sameAccount(owner)&&owner.key===identity(scope());
  const owns=owner=>sameScope(owner)&&active===owner&&owner.generation===generation;
  const chosen=()=>$('action').value==='pause'?true:$('action').value==='resume'?false:null;
  function listen(name,event,fn){$(name).addEventListener(event,fn);listeners.push(()=>$(name).removeEventListener(event,fn));}
  function clearTimer(){if(timer!==null){window?.clearTimeout?.(timer);timer=null;}}
  function clearConfirmation(){$('confirmed').checked=false;confirmation=null;}
  function describeAction(){
    const value=chosen();$('confirmation-label').textContent=value===true?'我确认暂停新音轨准入（Pause new tracks）；已先明确 Stop，且所有音轨均已 ended。不会强停其他采集者。':value===false?'我确认恢复新音轨准入（Resume admission）；这不会恢复旧音轨或音频流。仍须刷新权限并重新明确 Start。':'请明确选择暂停或恢复新音轨准入，再逐项确认；不会自动采集。';
  }
  function blank(){
    $('action').value='';clearConfirmation();describeAction();
    $('version').textContent='尚未加载独立准入版本；不能保存。';
    $('state').textContent='准入策略尚未确认；不是录音状态。';
  }
  function cancelWorker(owner,token=owner?.loadToken){
    if(!owner?.requested)return;
    try{Promise.resolve(send('captureGate.cancel',{clientRequestId:owner.requestId,...(nonce(token)?{loadToken:token}:{})})).catch(()=>{});}catch{}
  }
  function reset(text='准入策略、加载凭据与确认已清除；请明确 Load / Refresh。'){
    const previous=active,receipt=loaded;active=null;loaded=null;generation++;clearTimer();blank();status(text);
    // Erase before sending even a synchronous mock Cancel; acknowledgement has no permission authority.
    cancelWorker(previous);if(receipt&&receipt!==previous)cancelWorker(receipt);
    if(previous)onBusyChange(false);paint();
  }
  function cancel(){reset('已取消并清空。已提交的变更可能已生效；请明确 Load / Refresh，不会自动重试或采集。');}
  function paint(){
    const usable=!!loaded&&!loaded.requiresReload&&loaded.expiresAtMs>clock(),change=chosen(),canWrite=usable&&loaded.document.version<Number.MAX_SAFE_INTEGER&&writable();
    $('panel').hidden=!permitted();
    $('load').disabled=!!active||!available();
    $('action').disabled=!!active||!canWrite;
    $('confirmed').disabled=!!active||!canWrite||change===null||change===loaded?.document.paused;
    $('save').disabled=!!active||!canWrite||change===null||change===loaded?.document.paused||$('confirmed').checked!==true||confirmation?.loaded!==loaded||confirmation?.paused!==change;
    $('save').textContent=change===true?'确认 Pause new tracks':change===false?'确认 Resume admission':'确认所选准入变更';
    $('cancel').disabled=!active&&!loaded;
  }
  function update(){
    const current=scope(),key=identity(current),previous=observed;observed={key,read:current.read,control:current.control};
    const changed=previous&&previous.key!==key,lost=previous&&(previous.read===true&&current.read!==true||previous.control===true&&current.control!==true);
    if(changed||lost||!permitted()||document?.hidden||current.idle!==true||current.sessionExpired===true||loaded&&clock()>=loaded.expiresAtMs){
      if(active||loaded)reset('账户、会话、读取 / 控制权限、采集状态或加载有效期已变化；准入策略已清除。');else paint();return;
    }
    // Metadata polls only update safety hints, never the loaded version, choice or confirmation.
    paint();
  }
  function begin(kind,extra={}){
    let requestId;try{requestId=crypto.randomUUID();}catch{return null;}if(!nonce(requestId))return null;
    const current=scope(),owner={kind,requestId,account:account(current),key:identity(current),sessionId:current.sessionId,tenantId:current.tenantId,generation:++generation,requested:false,...extra};
    active=owner;onBusyChange(true);paint();return owner;
  }
  function finish(owner){if(active!==owner)return;active=null;onBusyChange(false);paint();}
  function matches(value,owner){if(value.clientRequestId!==owner.requestId||value.sessionId!==owner.sessionId||value.tenantId!==owner.tenantId)throw invalid();}
  function show(value,receipt=false){
    $('version').textContent=(receipt?'只读确认回执 · 独立准入版本 ':'已加载独立准入版本 ')+value.version+'；不是字幕 / 会话版本。';
    $('state').textContent='new_tracks_only · 新音轨准入：'+(value.paused?'已暂停':'已开放')+' · requires_explicit_start=true · applies_after_all_tracks_ended=true。不是正在录音或权限授予。';
  }
  function fail(owner,error){
    const code=CAPTURE_GATE_ERRORS.includes(error?.code)?error.code:'gate_failed';
    // Credential 401 first, then current full-resource denials, before operation nonce/Cancel.
    if(code==='gate_login_required'&&sameAccount(owner)){reset('当前登录凭据已失效；准入策略已清除。请重新登录。');return;}
    if(!sameScope(owner))return;
    if(['gate_forbidden','gate_expired','gate_scope_changed','gate_permission_required'].includes(code)){reset('读取 / 控制权限或内容有效期已失效；准入策略已清除。');return;}
    if(!owns(owner))return;
    if(owner.kind==='save'&&loaded){
      loaded.requiresReload=true;clearConfirmation();
      status(code==='gate_conflict'?'版本冲突；必须明确 Load / Refresh 后重新选择并确认。不会自动重试。':'变更结果未确认，可能已生效；必须明确 Load / Refresh。不会自动重试或采集。');
    }else{cancelWorker(owner,owner.responseToken);status('加载未通过校验或未完成；没有显示新策略，请明确 Load / Refresh。');}
    paint();
  }
  async function load(){
    update();if(active||!available())return false;
    reset('正在明确加载准入策略；旧版本与确认已清除。');const owner=begin('load');if(!owner){status('无法生成安全请求标识；没有发送请求。');return false;}
    try{
      owner.requested=true;const value=await send('captureGate.load',{clientRequestId:owner.requestId});owner.responseToken=value?.loadToken;
      if(!owns(owner)){cancelWorker(owner,value?.loadToken);return false;}
      exact(value,['clientRequestId','loadToken','sessionId','tenantId','expiresAtMs','document']);matches(value,owner);
      if(!nonce(value.loadToken)||!Number.isSafeInteger(value.expiresAtMs)||value.expiresAtMs<=clock()||value.expiresAtMs>clock()+300000)throw invalid();
      const result=validateCaptureGate(value.document,owner.sessionId);
      if(!owns(owner)||!available()){cancelWorker(owner,value.loadToken);return false;}
      loaded={requestId:owner.requestId,requested:true,account:owner.account,key:owner.key,loadToken:value.loadToken,expiresAtMs:value.expiresAtMs,document:result,requiresReload:false};show(result);
      status(scope().completed===true?'已完成会话：准入策略只读，不能变更；采集须另选或新建会话。':result.version===Number.MAX_SAFE_INTEGER?'独立版本已达安全整数上限；只读，不能变更。':'已加载；保存前须 Stop-first、刷新 idle / 所有音轨 ended 的元数据，再明确选择和确认。');
      if(typeof window?.setTimeout==='function')timer=window.setTimeout(()=>{timer=null;update();},Math.max(0,value.expiresAtMs-clock()));return true;
    }catch(error){fail(owner,error);return false;}finally{finish(owner);}
  }
  async function save(paused){
    update();const baseline=loaded;
    if(active||typeof paused!=='boolean'||!baseline||baseline.requiresReload||!writable()||baseline.document.version>=Number.MAX_SAFE_INTEGER||paused===baseline.document.paused||chosen()!==paused||$('confirmed').checked!==true||confirmation?.loaded!==baseline||confirmation?.paused!==paused)return false;
    const owner=begin('save',{loadToken:baseline.loadToken,expectedVersion:baseline.document.version,paused});if(!owner)return false;
    baseline.requiresReload=true;clearConfirmation();status('正在提交一次准入变更；结果未确认前不能再次提交，仍可取消、退出或 Stop。');paint();
    try{
      owner.requested=true;const value=await send('captureGate.save',{clientRequestId:owner.requestId,loadToken:owner.loadToken,paused,expectedVersion:owner.expectedVersion,confirmed:true});
      if(!owns(owner))return false;
      exact(value,['clientRequestId','loadToken','sessionId','tenantId','document']);matches(value,owner);if(value.loadToken!==owner.loadToken)throw invalid();
      const result=validateCaptureGate(value.document,owner.sessionId);if(result.version!==owner.expectedVersion+1||result.paused!==paused)throw invalid();
      if(!owns(owner)||loaded!==baseline)return false;
      baseline.document=result;show(result,true);
      status(paused?'已确认暂停新音轨准入；不会强停采集者。回执只读，再次变更必须明确 Load / Refresh。':'已确认恢复新音轨准入；不恢复旧流、不授予采集权限。请明确刷新会话权限，再重新明确 Start；再次变更必须 Load / Refresh。');return true;
    }catch(error){fail(owner,error);return false;}finally{finish(owner);}
  }
  if(!$('action').children?.length){for(const [value,text] of [['','明确选择本次操作'],['pause','Pause new tracks · 暂停新音轨准入'],['resume','Resume admission · 恢复新音轨准入']]){const option=document.createElement('option');option.value=value;option.textContent=text;$('action').append(option);}}
  listen('load','click',()=>void load());listen('action','change',()=>{clearConfirmation();describeAction();paint();});
  listen('confirmed','change',()=>{confirmation=$('confirmed').checked===true&&loaded?{loaded,paused:chosen()}:null;paint();});
  listen('save','click',()=>void save(chosen()));listen('cancel','click',cancel);
  const visibility=()=>{if(document?.hidden)reset('页面转入后台；准入策略与确认已清除。');else update();};
  document?.addEventListener?.('visibilitychange',visibility);window?.addEventListener?.('pagehide',cancel);blank();update();
  function destroy(){if(destroyed)return;reset('准入面板已关闭；不会自动采集。');destroyed=true;clearTimer();for(const remove of listeners)remove();document?.removeEventListener?.('visibilitychange',visibility);window?.removeEventListener?.('pagehide',cancel);paint();}
  return {load,save,cancel,reset,update,destroy,get busy(){return !!active;}};
}
export default createCaptureGatePanel;
