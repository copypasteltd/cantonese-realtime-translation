import {validateLoginPage,validateLoginRevocation,validLoginPassword,LOGIN_ERRORS} from './login-inventory.mjs';

// Only loaded account credential metadata is retained here, never a password or request body.
const nonce=value=>typeof value==='string'&&/^[A-Za-z0-9_-]{16,128}$(?![\s\S])/.test(value);
const identity=scope=>JSON.stringify([scope?.base,scope?.authenticated===true,scope?.authGeneration??null]);
const signedIn=scope=>scope?.authenticated===true&&typeof scope.base==='string'&&!!scope.base&&scope.authGeneration!==undefined&&scope.authGeneration!==null;
const invalid=()=>Object.assign(new Error('login_invalid_response'),{code:'login_invalid_response'});
const messages={login_wrong_password:'当前密码不正确；账户保持登录。请明确刷新清单后重新选择。',login_not_found:'所选登录凭据已不存在；账户保持登录。请明确刷新清单。',login_conflict:'账户安全状态已变化；撤销已冻结，请明确刷新清单。',login_required:'当前登录已失效，侧栏私密状态已清除。请重新登录。',login_scope_changed:'账户或操作范围已变化；清单已清除，请明确加载。',login_reload_required:'加载凭据已失效；请明确刷新清单。',login_busy:'其他操作正在进行；没有自动加载或重试。',login_timeout:'请求结果未确认；密码已清除。请明确刷新清单或重新登录，不会自动重试。'};
const empty=()=>({load:async()=>false,next:async()=>false,select:()=>false,revoke:async()=>false,cancel(){},reset(){},update(){},destroy(){},get busy(){return false;}});
function exact(value,keys){if(!value||typeof value!=='object'||Array.isArray(value)||Object.keys(value).length!==keys.length||keys.some(key=>!Object.hasOwn(value,key)))throw invalid();}

export function createLoginInventoryPanel({document,window,send,getScope=()=>({}),isBlocked=()=>false,onBusyChange=()=>{},onAccountInvalidated=()=>{},clock=Date.now,crypto=globalThis.crypto}={}){
  const names=['load','next','rows','selection','current-password','confirmed','revoke','cancel','status'];
  let nodes;try{nodes=Object.fromEntries(names.map(name=>[name,document?.getElementById('login-inventory-'+name)]));}catch{return empty();}
  if(Object.values(nodes).some(node=>!node))return empty();
  const $=name=>nodes[name],listeners=[],scope=()=>getScope()??{};
  let active=null,loaded=null,chosen=null,confirmation=null,generation=0,destroyed=false,observed=null,timer=null;
  const status=text=>{$('status').textContent=text;};
  const available=()=>!destroyed&&!document?.hidden&&!isBlocked()&&signedIn(scope())&&scope().idle===true;
  const sameAccount=owner=>!destroyed&&owner.key===identity(scope())&&signedIn(scope());
  const owns=owner=>sameAccount(owner)&&active===owner&&owner.generation===generation;
  function listen(name,event,fn){$(name).addEventListener(event,fn);listeners.push(()=>$(name).removeEventListener(event,fn));}
  function option(value,text){const node=document.createElement('option');node.value=value;node.textContent=text;return node;}
  function clearTimer(){if(timer!==null){window?.clearTimeout?.(timer);timer=null;}}
  function clearSecret(){$('current-password').value='';$('confirmed').checked=false;confirmation=null;}
  function clearSelection(){chosen=null;clearSecret();$('rows').value='';$('selection').textContent='尚未选择登录凭据；请先明确加载并选择一行。';}
  function blank(){clearSelection();$('rows').replaceChildren(option('','明确加载后选择登录凭据'));}
  function cancelWorker(owner,token=owner?.loadToken){
    if(!owner?.requested)return;
    try{Promise.resolve(send('login.cancel',{clientRequestId:owner.requestId,...(nonce(token)?{loadToken:token}:{})})).catch(()=>{});}catch{}
  }
  function reset(text='登录清单、选择、确认与密码已清除；请明确加载。'){
    const previous=active,receipt=loaded;active=null;loaded=null;generation++;clearTimer();blank();status(text);
    // Erase before any asynchronous cancel call. A cancel acknowledgement has no authority.
    cancelWorker(previous);if(receipt&&receipt!==previous)cancelWorker(receipt);
    if(previous)onBusyChange(false);paint();
  }
  function cancel(){reset('已取消；密码与清单已清除。已发送的撤销可能已生效，请明确刷新，不会自动重试。');}
  function paint(){
    const locked=!!active,usable=!!loaded&&!loaded.requiresReload&&loaded.expiresAtMs>clock(),selected=usable&&!!chosen&&loaded.page.logins.includes(chosen);
    $('load').disabled=locked||!available();$('next').disabled=locked||!available()||!usable||loaded.page.next_after===null;
    $('rows').disabled=locked||!available()||!usable;
    $('current-password').disabled=locked||!available()||!selected;$('confirmed').disabled=locked||!available()||!selected;
    $('revoke').disabled=locked||!available()||!selected||confirmation!==chosen||$('confirmed').checked!==true||!validLoginPassword($('current-password').value);
    $('cancel').disabled=!active&&!loaded&&!chosen&&!$('current-password').value;
  }
  function update(){
    const current=scope(),key=identity(current),changed=observed!==null&&observed!==key;observed=key;
    if(changed||!signedIn(current)||document?.hidden||current.idle!==true||loaded&&clock()>=loaded.expiresAtMs){
      if(loaded||active||chosen||$('current-password').value)reset('账户、采集状态或加载有效期已变化；登录清单与密码已清除。');else{clearSecret();paint();}return;
    }
    // Ordinary metadata polling does not replace a native selection or its confirmation.
    paint();
  }
  function begin(kind,extra={}){
    let requestId;try{requestId=crypto.randomUUID();}catch{return null;}if(!nonce(requestId))return null;
    const owner={kind,requestId,key:identity(scope()),generation:++generation,requested:false,...extra};active=owner;onBusyChange(true);paint();return owner;
  }
  function finish(owner){if(active!==owner)return;active=null;onBusyChange(false);paint();}
  function invalidateAccount(owner){
    if(!sameAccount(owner))return false;
    // Credential fence deliberately precedes the ordinary operation nonce and local Cancel.
    onAccountInvalidated(owner.key);reset(messages.login_required);return true;
  }
  function fail(owner,error){
    if(!sameAccount(owner))return;
    const code=LOGIN_ERRORS.includes(error?.code)?error.code:'login_failed';
    if(code==='login_required'){invalidateAccount(owner);return;}
    if(!owns(owner))return;
    if(owner.kind==='revoke'&&loaded){loaded.requiresReload=true;clearSelection();}
    status(messages[code]||(owner.kind==='revoke'?'撤销结果未确认；密码已清除，撤销已冻结。请明确刷新清单，不会自动重试。':'清单未通过校验或未完成；没有显示新内容，请明确加载。'));paint();
  }
  function describe(row){return row.login_id+' · '+row.kind+' · 创建（Unix 秒）：'+(row.created_at===null?'未知':row.created_at)+' · 到期（Unix 秒）：'+row.expires_at+' · '+(row.is_current?'当前登录':'其他登录');}
  async function loadPage(after){
    update();if(active||!available())return false;
    reset('正在明确加载账户登录凭据；不读取字幕会话。');const owner=begin('load',{after});if(!owner){status('无法生成安全请求标识；没有发送请求。');return false;}
    try{
      owner.requested=true;const value=await send('login.list',{clientRequestId:owner.requestId,...(after===undefined?{}:{after})});
      if(!owns(owner)){cancelWorker(owner,value?.loadToken);return false;}
      exact(value,['clientRequestId','loadToken','expiresAtMs','page']);
      if(value.clientRequestId!==owner.requestId||!nonce(value.loadToken)||!Number.isSafeInteger(value.expiresAtMs)||value.expiresAtMs<=clock()||value.expiresAtMs>clock()+300000)throw invalid();
      const page=validateLoginPage(value.page,after);
      if(!owns(owner)||!available()){cancelWorker(owner,value.loadToken);return false;}
      loaded={requestId:owner.requestId,requested:true,key:owner.key,loadToken:value.loadToken,expiresAtMs:value.expiresAtMs,page,requiresReload:false};
      $('rows').replaceChildren(option('','请选择本页已加载的登录凭据'),...page.logins.map((row,index)=>option('row-'+index,describe(row))));
      clearSelection();status('本页 '+page.logins.length+' 条登录凭据（每页最多 50 条）；不是物理设备认证。分页间清单可能变化，请明确刷新核对。');
      if(typeof window?.setTimeout==='function')timer=window.setTimeout(()=>{timer=null;update();},Math.max(0,value.expiresAtMs-clock()));return true;
    }catch(error){fail(owner,error);return false;}finally{finish(owner);}
  }
  const load=()=>loadPage(undefined);
  async function next(){update();if(active||!available()||!loaded||loaded.requiresReload||loaded.page.next_after===null)return false;return loadPage(loaded.page.next_after);}
  function select(value=$('rows').value){
    update();if(active||!available()||!loaded||loaded.requiresReload)return false;
    const match=typeof value==='string'&&/^row-(0|[1-9][0-9]?)$(?![\s\S])/.exec(value),row=match?loaded.page.logins[Number(match[1])]:null;
    clearSelection();if(!row){paint();return false;}
    chosen=row;$('rows').value=value;$('selection').textContent='确认目标：'+describe(row)+(row.is_current?'。撤销将退出此账户并停止本扩展自有音源。':'。仅撤销此凭据，不退出当前登录，不影响其他凭据。');paint();return true;
  }
  async function revoke(){
    // The secure DOM field is emptied synchronously, even for invalid/blocked submits.
    let currentPassword=$('current-password').value;const selected=chosen,confirmed=$('confirmed').checked===true&&confirmation===chosen;
    clearSecret();update();
    if(loaded?.requiresReload){currentPassword='';status('撤销已冻结；请明确刷新清单后重新选择，不会自动重试。');paint();return false;}
    if(active||!available()||!loaded||loaded.requiresReload||!selected||chosen!==selected||!loaded.page.logins.includes(selected)||!confirmed||!validLoginPassword(currentPassword)){currentPassword='';status('未发送：请选择本页已加载行、输入有效当前密码，并明确确认目标。');paint();return false;}
    if(new TextEncoder().encode(JSON.stringify({login_id:selected.login_id,current_password:currentPassword,confirmed:true})).byteLength>65536){currentPassword='';status('未发送：请求体超出本地字节上限。');paint();return false;}
    const owner=begin('revoke',{loadToken:loaded.loadToken,loginId:selected.login_id,isCurrent:selected.is_current});
    if(!owner){currentPassword='';status('无法生成安全请求标识；没有发送请求。');return false;}
    loaded.requiresReload=true;status('正在撤销明确选择的登录凭据；密码已从输入框清除，不会自动重试。');paint();
    try{
      owner.requested=true;
      const pending=send('login.revoke',{clientRequestId:owner.requestId,loadToken:owner.loadToken,loginId:owner.loginId,currentPassword,confirmed:true});currentPassword='';
      const value=await pending;
      // Reject another account before trusting a receipt, but honor valid self-success
      // under this captured credential even after Cancel or a later local request.
      if(!sameAccount(owner))return false;
      exact(value,['clientRequestId','loadToken','result']);if(value.clientRequestId!==owner.requestId||value.loadToken!==owner.loadToken)throw invalid();
      const result=validateLoginRevocation(value.result,owner.loginId,owner.isCurrent);
      if(result.requires_login){invalidateAccount(owner);return true;}
      if(!owns(owner))return false;
      reset('所选登录凭据已撤销；当前账户与其他凭据保持有效。请明确刷新清单。');return true;
    }catch(error){fail(owner,error);return false;}finally{currentPassword='';finish(owner);}
  }
  for(const [name,fn] of [['load',load],['next',next],['revoke',revoke]])listen(name,'click',()=>void fn());
  listen('rows','change',()=>select());listen('cancel','click',cancel);listen('current-password','input',paint);
  listen('confirmed','change',()=>{confirmation=$('confirmed').checked===true?chosen:null;paint();});
  function onVisibility(){if(document?.hidden)reset('侧栏已进入后台；登录清单、确认与密码已清除。');}
  function destroy(){if(destroyed)return;destroyed=true;reset('登录清单与密码已清除。');for(const remove of listeners)remove();document?.removeEventListener?.('visibilitychange',onVisibility);window?.removeEventListener?.('pagehide',destroy);}
  document?.addEventListener?.('visibilitychange',onVisibility);window?.addEventListener?.('pagehide',destroy,{once:true});blank();update();
  return {load,next,select,revoke,cancel,reset,update,destroy,get busy(){return !!active;}};
}
export default createLoginInventoryPanel;
