import {validateRoleDocument,validateGlossaryDocument,validateRetentionDocument,parseGlossaryText,formatGlossaryText,parseRetentionDays} from './session-management.mjs';
import {validateRolePage} from './role-pages.mjs';

// Only this closure owns the one loaded card, its baseline and its operation ticket.
const cards=['roles','glossary','retention'];
const labels={roles:'会话角色',glossary:'会话术语',retention:'留存策略'};
const roles={viewer:'查看者',collector:'采集者',controller:'控制者'};
const identifier=value=>typeof value==='string'&&/^[A-Za-z0-9_-]{1,128}$(?![\s\S])/.test(value);
const nonce=value=>typeof value==='string'&&/^[A-Za-z0-9_-]{16,128}$(?![\s\S])/.test(value);
const identity=scope=>JSON.stringify([scope?.authenticated===true,scope?.base,scope?.authGeneration??null,scope?.uiGeneration??null,scope?.tenantId,scope?.sessionId]);
const selected=scope=>scope?.authenticated===true&&typeof scope.base==='string'&&!!scope.base&&identifier(scope.tenantId)&&identifier(scope.sessionId);
const invalid=()=>Object.assign(new Error('manage_invalid_response'),{code:'manage_invalid_response'});
const empty=()=>({load:async()=>false,page:async()=>false,save:async()=>false,cancel(){},reset(){},update(){},destroy(){},get busy(){return false;}});

export function createSessionManagementPanel({document,window,send,getScope=()=>({}),isBlocked=()=>false,onBusyChange=()=>{},clock=Date.now,crypto=globalThis.crypto}={}){
  const names=['roles-previous','roles-next','roles-rows','roles-user','roles-role','roles-revoked','roles-confirm','glossary-mode','glossary-terms','glossary-effective','glossary-hash','glossary-applies','retention-days','retention-receipt',...cards.flatMap(card=>['load','reload','save','status','version'].map(name=>card+'-'+name))];
  let nodes;try{nodes=Object.fromEntries(names.map(name=>[name,document?.getElementById('manage-'+name)]));nodes.status=document?.getElementById('management-status');nodes.cancel=document?.getElementById('management-cancel');}catch{return empty();}
  if(Object.values(nodes).some(node=>!node))return empty();
  const $=name=>nodes[name],listeners=[];
  let active=null,receipt=null,generation=0,destroyed=false,observed=null,timer=null;
  const scope=()=>getScope()??{};
  const status=text=>{$('status').textContent=text;};
  const available=card=>!destroyed&&!document?.hidden&&!isBlocked()&&selected(scope())&&scope().owner===true&&scope().idle===true&&(card==='retention'||scope().read===true&&scope().snapshotFresh===true&&scope().sessionExpiryKnown===true&&scope().sessionExpired===false);
  const writable=card=>available(card)&&scope().read===true&&scope().snapshotFresh===true&&scope().sessionExpiryKnown===true&&scope().sessionExpired===false&&scope().sessionState==='idle'&&scope().allTracksEnded===true&&(card!=='glossary'||scope().completed===false)&&!(card==='retention'&&receipt?.document.accessible===false);
  function listen(name,event,fn){$(name).addEventListener(event,fn);listeners.push(()=>$(name).removeEventListener(event,fn));}
  function cancelWorker(owner,token=owner?.loadToken){
    if(!owner?.requested)return;
    try{Promise.resolve(send('manage.cancel',{clientRequestId:owner.requestId,...(nonce(token)?{loadToken:token}:{})})).catch(()=>{});}catch{}
  }
  function clearTimer(){if(timer!==null){window?.clearTimeout?.(timer.id);timer=null;}}
  function armTimer(loaded){
    clearTimer();if(typeof window?.setTimeout!=='function')return;
    const ticket={loaded,id:null};timer=ticket;
    ticket.id=window.setTimeout(()=>{if(timer!==ticket||receipt!==loaded)return;timer=null;update();},Math.max(0,loaded.expiresAtMs-clock()));
  }
  function blank(){
    for(const name of ['roles-user','glossary-terms','glossary-effective','retention-days','retention-receipt'])$(name).value='';
    $('roles-confirm').checked=false;$('roles-rows').replaceChildren(option('','新用户 + 角色（expected_version = 0）'));
    $('roles-role').value='viewer';$('roles-revoked').value='grant';$('glossary-mode').value='inherit';
    $('glossary-hash').textContent='尚未加载有效版本和哈希';$('glossary-applies').textContent='仅适用于后续片段：future_segments';
    for(const card of cards){$(card+'-version').textContent='尚未加载；保存使用本卡版本。';$(card+'-status').textContent='请明确加载此卡。';}
  }
  function reset(text='管理草稿与加载凭据已清除；请明确加载。'){
    const previous=active,loaded=receipt;active=null;receipt=null;generation++;clearTimer();blank();status(text);
    // Erase before crossing the asynchronous cancel boundary, including synchronous send callbacks.
    cancelWorker(previous);if(loaded&&loaded!==previous)cancelWorker(loaded);
    if(previous)onBusyChange(false);paint();
  }
  function cancel(){reset('已取消；角色、术语和策略草稿已清除，不会自动重试。');}
  function option(value,text){const node=document.createElement('option');node.value=value;node.textContent=text;return node;}
  function initializeSelect(name,values){if(!$(name).children?.length)for(const [value,text] of values)$(name).append(option(value,text));if(!values.some(([value])=>value===$(name).value))$(name).value=values[0][0];}
  initializeSelect('roles-role',Object.entries(roles));initializeSelect('roles-revoked',[['grant','授予 / 恢复'],['revoke','撤销']]);initializeSelect('glossary-mode',[['inherit','继承工作空间术语'],['override','覆盖：使用本会话术语（可为空）']]);
  function paint(){
    const locked=!!active;
    for(const card of cards){const loaded=receipt?.card===card;$(card+'-load').disabled=locked||!available(card);$(card+'-reload').disabled=locked||!available(card)||!loaded;$(card+'-save').disabled=locked||!loaded||receipt.requiresReload||!writable(card)||(card==='roles'&&$('roles-confirm').checked!==true);}
    const canPage=!locked&&receipt?.card==='roles'&&!receipt.requiresReload&&clock()<receipt.expiresAtMs&&writable('roles');
    for(const direction of ['previous','next'])$('roles-'+direction).disabled=!canPage||receipt.document.directory_page[direction]===null;
    const editable=card=>!locked&&receipt?.card===card&&!receipt.requiresReload&&writable(card);
    const existing=$('roles-rows').value!=='';
    $('roles-rows').disabled=!editable('roles');$('roles-user').readOnly=!editable('roles')||existing;$('roles-user').disabled=false;
    $('roles-role').disabled=!editable('roles')||existing;$('roles-revoked').disabled=!editable('roles');$('roles-confirm').disabled=!editable('roles');
    $('glossary-mode').disabled=!editable('glossary');$('glossary-terms').readOnly=!editable('glossary')||$('glossary-mode').value!=='override';$('glossary-terms').disabled=false;
    $('retention-days').readOnly=!editable('retention');$('retention-days').disabled=false;
    for(const name of ['glossary-effective','retention-receipt']){$(name).readOnly=true;$(name).disabled=false;}
    $('cancel').disabled=!active&&!receipt;
  }
  function update(){
    const current=scope(),key=identity(current),previous=observed;observed={key,owner:current.owner,read:current.read};
    const changed=previous&&previous.key!==key;
    const lost=previous&&(previous.owner===true&&current.owner!==true||receipt?.card!=='retention'&&previous.read===true&&current.read!==true);
    if(changed||lost||!selected(current)||(receipt||active)&&(document?.hidden||current.idle!==true||current.owner!==true)||receipt&&clock()>=receipt.expiresAtMs||current.sessionExpired===true&&(receipt?.card!=='retention'&&receipt||active?.card!=='retention'&&active)){
      if(receipt||active)reset('账户、会话、权限或加载凭据已变化；私密草稿已清除。');else paint();return;
    }
    paint();
  }
  function begin(card,kind,extra={}){
    let requestId;try{requestId=crypto.randomUUID();}catch{return null;}if(!nonce(requestId)||kind==='page'&&requestId===extra.previous?.requestId)return null;
    const current=scope(),owner={card,kind,requestId,key:identity(current),sessionId:current.sessionId,tenantId:current.tenantId,generation:++generation,requested:false,...extra};
    active=owner;onBusyChange(true);paint();return owner;
  }
  const sameScope=owner=>!destroyed&&owner.key===identity(scope());
  const owns=owner=>sameScope(owner)&&active===owner&&owner.generation===generation;
  function finish(owner){if(active!==owner)return;active=null;onBusyChange(false);paint();}
  function matches(value,owner){if(!value||value.clientRequestId!==owner.requestId||value.sessionId!==owner.sessionId||value.tenantId!==owner.tenantId)throw invalid();}
  function fail(owner,error){
    // Authority loss survives an old operation nonce and a self-invalidating API. Old accounts never clear new UI.
    if(!sameScope(owner))return;
    const code=error?.code;
    if(['manage_login_required','manage_forbidden','manage_expired','manage_scope_changed','manage_permission_required'].includes(code)){reset('登录、权限或会话已失效；管理草稿已清除。');return;}
    if(!owns(owner))return;
    if(owner.kind==='page'&&receipt===owner.previous){receipt.requiresReload=true;cancelWorker(owner,owner.responseToken);$('roles-status').textContent=code==='manage_conflict'?'目录版本冲突：原页面与输入保留供复制。请明确加载后再翻页或保存。':'翻页未通过校验或未完成：原页面与输入保留供复制。请明确加载；翻页与保存已冻结。';}
    else if(owner.kind==='save'&&receipt?.card===owner.card){receipt.requiresReload=true;$(owner.card+'-status').textContent=code==='manage_conflict'?'版本冲突：草稿与原加载版本保留供复制。请明确重新加载后再保存。':'保存结果未确认：草稿与原加载版本保留供复制。请明确重新加载；不会自动重试。';}
    else{cancelWorker(owner,owner.responseToken);$(owner.card+'-status').textContent='加载未通过校验或未完成；未显示新内容，请明确重试。';}
    status(labels[owner.card]+'操作未确认；没有自动加载或重试。');paint();
  }
  function showRetention(value){
    $('retention-receipt').value='会话：'+value.session_id+'\n保留天数：'+value.retention_days+'\n到期时间（Unix 秒）：'+(value.expires_at===null?'未设定':value.expires_at)+'\n策略版本：'+value.version+'\n已完成：'+(value.completed?'是':'否')+' / 存在：'+(value.exists?'是':'否')+' / 已过期：'+(value.expired?'是':'否')+'\n受阻：'+(value.blocked?'是':'否')+' / 可读取内容：'+(value.accessible?'是':'否')+'\n原始音频存储：否\n删除范围：local_sqlite_content\n另需约定：'+value.needs_contract.join('、');
  }
  function roleInputs(){return {userId:$('roles-user').value,role:$('roles-role').value,revoked:$('roles-revoked').value};}
  function rolePage(value,owner){
    const checked=validateRolePage(value,{tenantId:owner.tenantId,sessionId:owner.sessionId,after:owner.after,version:owner.version});
    return {...validateRoleDocument(checked),directory_page:checked.directory_page};
  }
  function show(card,value,draft=null){
    if(card==='roles'){
      $('roles-rows').replaceChildren(option('','新用户 / 本页之外的角色（expected_version = 0）'),...value.roles.map((row,i)=>option('row-'+i,row.user_id+' · '+roles[row.role]+' · '+(row.revoked?'已撤销':'已授予')+' · 版本 '+row.version)));
      if(draft){const index=value.roles.findIndex(row=>row.user_id===draft.userId&&row.role===draft.role);$('roles-rows').value=index<0?'':'row-'+index;$('roles-user').value=draft.userId;$('roles-role').value=draft.role;$('roles-revoked').value=draft.revoked;}
      $(card+'-version').textContent='当前角色页：after '+value.directory_page.after+' · '+value.roles.length+' / 最多 20 条；已有记录使用本页所选行版本。本页之外的用户 + 角色使用版本 0，可能冲突；请定位并加载目标页。此列表不表示完整角色或空间成员目录。';
    }
    if(card==='glossary'){$('glossary-mode').value=value.override?'override':'inherit';$('glossary-terms').value=formatGlossaryText(value.entries);$('glossary-effective').value=formatGlossaryText(value.effective.entries);$(card+'-version').textContent='本卡加载版本 '+value.version+' · 有效版本 '+value.effective.version;$('glossary-hash').textContent='本卡哈希：'+value.content_hash+'\n有效哈希：'+value.effective.content_hash+'\n仅校验哈希语法，未认证内容真实性。';$('glossary-applies').textContent='仅适用于后续片段：'+value.applies_to+'；不改写已有字幕或 ASR 原稿。';}
    if(card==='retention'){$('retention-days').value=String(value.retention_days);showRetention(value);$(card+'-version').textContent='本卡加载策略版本 '+value.version+(value.expired?' · 内容已过期，策略只读':'');}
  }
  async function load(card){
    update();if(!cards.includes(card)||active||!available(card))return false;
    reset('正在明确加载'+labels[card]+'；其他卡草稿已清除。');const owner=begin(card,'load',card==='roles'?{after:'0',version:null}:{});if(!owner){status('无法生成安全请求标识；没有发送请求。');return false;}
    $(card+'-status').textContent='正在加载；不会读取其他卡。';
    try{
      owner.requested=true;const value=await send('manage.'+card+'.load',{clientRequestId:owner.requestId,...(card==='roles'?{pageSize:20,after:'0'}:{})});owner.responseToken=value?.loadToken;
      if(!owns(owner)){cancelWorker(owner,value?.loadToken);return false;}
      matches(value,owner);const now=clock();if(!nonce(value.loadToken)||!Number.isSafeInteger(value.expiresAtMs)||value.expiresAtMs<=now||value.expiresAtMs>now+300000)throw invalid();
      const checked=card==='roles'?rolePage(value.document,owner):card==='glossary'?validateGlossaryDocument(value.document):validateRetentionDocument(value.document,owner.sessionId);
      if(!owns(owner)||!available(card)){cancelWorker(owner,value.loadToken);return false;}
      receipt={card,requestId:owner.requestId,requested:true,key:owner.key,loadToken:value.loadToken,expiresAtMs:value.expiresAtMs,originalExpiresAtMs:value.expiresAtMs,document:checked,requiresReload:false};show(card,checked);
      $(card+'-status').textContent=card==='retention'&&checked.expired?'内容已过期；所有者可查看策略元数据，保存已禁用。':'已加载；草稿只在本侧栏内存中保留，最长 5 分钟。';status('当前已加载：'+labels[card]+'。加载另一卡会清除本卡草稿。');
      armTimer(receipt);return true;
    }catch(error){fail(owner,error);return false;}finally{finish(owner);}
  }
  async function page(direction){
    update();if(!['previous','next'].includes(direction)||active||receipt?.card!=='roles'||receipt.requiresReload||!writable('roles'))return false;
    const previous=receipt,after=previous.document.directory_page[direction];if(after===null)return false;
    const owner=begin('roles','page',{previous,after,version:previous.document.directory_page.version,loadToken:previous.loadToken});
    if(!owner)return false;previous.requiresReload=true;paint();$('roles-status').textContent='正在明确翻页；原页面与输入保留，成功后须重新确认操作。';
    try{
      owner.requested=true;const value=await send('manage.roles.load',{clientRequestId:owner.requestId,pageSize:20,after:owner.after,directoryVersion:owner.version,loadToken:owner.loadToken});owner.responseToken=value?.loadToken;
      update();if(!owns(owner)){cancelWorker(owner,value?.loadToken);return false;}
      matches(value,owner);const now=clock();
      if(!nonce(value.loadToken)||value.loadToken===owner.loadToken||!Number.isSafeInteger(value.expiresAtMs)||value.expiresAtMs<=now||value.expiresAtMs>now+300000||value.expiresAtMs>previous.expiresAtMs||value.expiresAtMs>previous.originalExpiresAtMs)throw invalid();
      const checked=rolePage(value.document,owner);
      if(!owns(owner))return false;if(!writable('roles'))throw invalid();
      const draft=roleInputs();
      receipt={card:'roles',requestId:owner.requestId,requested:true,key:owner.key,loadToken:value.loadToken,expiresAtMs:value.expiresAtMs,originalExpiresAtMs:previous.originalExpiresAtMs,document:checked,requiresReload:false};
      show('roles',checked,draft);$('roles-confirm').checked=false;armTimer(receipt);
      $('roles-status').textContent='角色页已加载；用户、角色和操作输入已保留。请核对本页目标并重新明确确认，原加载到期时间不延长。';status('当前已加载：会话角色页；没有读取其他卡。');return true;
    }catch(error){fail(owner,error);return false;}finally{finish(owner);}
  }
  function roleDraft(){
    const userId=$('roles-user').value,role=$('roles-role').value,mode=$('roles-revoked').value;
    if(!identifier(userId)||!Object.hasOwn(roles,role)||!['grant','revoke'].includes(mode)||$('roles-confirm').checked!==true)throw invalid();
    const chosen=$('roles-rows').value,index=/^row-[0-9]+$/.test(chosen)?Number(chosen.slice(4)):null,row=index===null?null:receipt.document.roles[index];
    if(chosen&&(!row||row.user_id!==userId||row.role!==role)||!chosen&&receipt.document.roles.some(item=>item.user_id===userId&&item.role===role))throw invalid();
    return {userId,role,revoked:mode==='revoke',expectedVersion:row?.version??0,confirmed:true};
  }
  async function save(card){
    update();if(!cards.includes(card)||active||receipt?.card!==card||receipt.requiresReload||!writable(card))return false;
    let draft;try{
      draft=card==='roles'?roleDraft():card==='glossary'?{entries:$('glossary-mode').value==='inherit'?null:$('glossary-mode').value==='override'?parseGlossaryText($('glossary-terms').value):(()=>{throw invalid();})(),expectedVersion:receipt.document.version}:{retentionDays:parseRetentionDays($('retention-days').value),expectedVersion:receipt.document.version};
      if(!Number.isSafeInteger(draft.expectedVersion)||draft.expectedVersion<0||draft.expectedVersion>=Number.MAX_SAFE_INTEGER||new TextEncoder().encode(JSON.stringify(draft)).byteLength>65536)throw invalid();
    }catch{$(card+'-status').textContent=card==='roles'?'未发送：请选择已有行或填写安全 ASCII 用户标识，并明确确认所选角色的授予 / 撤销。':card==='glossary'?'未发送：每行须含一个 TAB；最多 50 对，每项 1–80 个 Unicode 字符，总计 4000，不能含控制字符或重复来源。':'未发送：保留天数须为 0–365 的规范十进制整数。';paint();return false;}
    const owner=begin(card,'save',{loadToken:receipt.loadToken,expected:draft.expectedVersion});if(!owner)return false;receipt.requiresReload=true;$('roles-confirm').checked=false;paint();$(card+'-status').textContent='正在提交本卡加载版本；不会自动重试。';
    try{
      owner.requested=true;const value=await send('manage.'+card+'.save',{clientRequestId:owner.requestId,loadToken:owner.loadToken,...draft});if(!owns(owner))return false;
      matches(value,owner);if(value.loadToken!==owner.loadToken)throw invalid();
      const checked=card==='roles'?validateRoleDocument(value.document,true):card==='glossary'?validateGlossaryDocument(value.document):validateRetentionDocument(value.document,owner.sessionId);
      const version=card==='roles'?checked.role.version:checked.version;if(version!==owner.expected+1)throw invalid();
      if(card==='roles'&&(checked.role.user_id!==draft.userId||checked.role.role!==draft.role||checked.role.revoked!==draft.revoked)||card==='glossary'&&JSON.stringify(checked.entries)!==JSON.stringify(draft.entries)||card==='retention'&&checked.retention_days!==draft.retentionDays)throw invalid();
      if(!owns(owner))return false;
      if(card==='retention'&&(!selected(scope())||scope().owner!==true)||card!=='retention'&&(!available(card)||scope().owner!==true||scope().read!==true)){reset('权限或内容有效期已变化；私密草稿已清除。');return false;}
      if(card==='retention')showRetention(checked);
      $(card+'-version').textContent='服务已确认'+(card==='roles'?'角色':'策略 / 术语')+'版本 '+version+'；当前草稿基于加载版本 '+owner.expected+'。'+(card==='retention'&&checked.expired?' 内容已过期，策略回执只读。':'');
      $(card+'-status').textContent='保存已确认；草稿保留供复制。请明确重新加载核对后再编辑或保存。';status(labels[card]+'保存已确认；重新加载前不能再次保存。');return true;
    }catch(error){fail(owner,error);return false;}finally{finish(owner);}
  }
  for(const card of cards){listen(card+'-load','click',()=>void load(card));listen(card+'-reload','click',()=>void load(card));listen(card+'-save','click',()=>void save(card));}
  for(const direction of ['previous','next'])listen('roles-'+direction,'click',()=>void page(direction));
  listen('cancel','click',cancel);
  listen('roles-rows','change',()=>{if(active||receipt?.card!=='roles'||receipt.requiresReload)return;const value=$('roles-rows').value,index=/^row-[0-9]+$/.test(value)?Number(value.slice(4)):null,row=index===null?null:receipt.document.roles[index];$('roles-user').value=row?.user_id??'';$('roles-role').value=row?.role??'viewer';$('roles-revoked').value=row?.revoked?'grant':'revoke';$('roles-confirm').checked=false;paint();});
  for(const name of ['roles-user','roles-role','roles-revoked'])listen(name,'input',()=>{$('roles-confirm').checked=false;paint();});
  for(const name of ['roles-role','roles-revoked'])listen(name,'change',()=>{$('roles-confirm').checked=false;paint();});
  listen('roles-confirm','change',paint);listen('glossary-mode','change',paint);
  function onVisibility(){if(document?.hidden)reset('侧栏已进入后台；私密管理草稿与凭据已清除。');}
  function destroy(){if(destroyed)return;destroyed=true;reset('管理内容已清除。');for(const remove of listeners)remove();document?.removeEventListener?.('visibilitychange',onVisibility);window?.removeEventListener?.('pagehide',destroy);}
  document?.addEventListener?.('visibilitychange',onVisibility);window?.addEventListener?.('pagehide',destroy,{once:true});blank();update();
  return {load,page,save,cancel,reset,update,destroy,get busy(){return !!active;}};
}
export default createSessionManagementPanel;
