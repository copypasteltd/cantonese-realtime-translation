import {validateHistory,validateSearch,validateSave,createEditPatch} from './transcript-content.mjs';

// Content and load receipts stay in this closure, never in browser storage.
const id=value=>typeof value==='string'&&/^[A-Za-z0-9_-]{1,128}$(?![\s\S])/.test(value);
const nonce=value=>typeof value==='string'&&/^[A-Za-z0-9_-]{16,128}$(?![\s\S])/.test(value);
const identity=scope=>JSON.stringify([scope?.authenticated===true,scope?.base,scope?.authGeneration??null,scope?.uiGeneration??null,scope?.tenantId,scope?.sessionId]);
const readable=scope=>scope?.authenticated===true&&typeof scope.base==='string'&&!!scope.base&&id(scope.tenantId)&&id(scope.sessionId)&&scope.read===true&&scope.owner===true;
const editable=scope=>readable(scope)&&scope.edit===true;
const scalar=value=>typeof value==='string'&&!/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/u.test(value);
const integer=value=>Number.isSafeInteger(value)&&value>=0;
const invalid=()=>Object.assign(new Error('content_invalid_response'),{code:'content_invalid_response'});
const empty=()=>({load:async()=>false,search:async()=>false,save:async()=>false,select:()=>false,cancel(){},reset(){},update(){},destroy(){},get busy(){return false;}});

export function createContentPanel({document,window,send,getScope,isBlocked=()=>false,onBusyChange=()=>{},clock=Date.now,crypto=globalThis.crypto}={}){
  const names=['segment','choice','select','load','reload','save','clear','cancel','query','search','prev','next','results','machine','history','human','source','translation','reason','version','status','selection'];
  let nodes;try{nodes=Object.fromEntries(names.map(name=>[name,document?.getElementById('content-'+name)]));}catch{return empty();}
  if(names.some(name=>!nodes[name]))return empty();
  const pagerNames=['machine-prev','machine-next','human-prev','human-next','history-page'];
  for(const name of pagerNames)nodes[name]=document?.getElementById('content-'+name);
  const $=name=>nodes[name],listeners=[];
  let active=null,receipt=null,selection='',page=null,durable=[],optionsKey='',generation=0,destroyed=false,timer=null,observed=null;
  const status=text=>{$('status').textContent=text;};
  const available=()=>!destroyed&&readable(getScope())&&getScope().idle===true&&!isBlocked();
  function listen(name,event,fn){$(name).addEventListener(event,fn);listeners.push(()=>$(name).removeEventListener(event,fn));}
  function clearTimer(){if(timer!==null){window?.clearTimeout?.(timer);timer=null;}}
  function cancelWorker(owner,token=owner?.loadToken){
    if(!owner?.requested)return;
    try{Promise.resolve(send('content.cancel',{clientRequestId:owner.requestId,...(nonce(token)?{loadToken:token}:{})})).catch(()=>{});}catch{}
  }
  function dropActive(){const previous=active;active=null;generation++;if(previous)cancelWorker(previous);return !!previous;}
  function clearLoaded(){
    clearTimer();if(receipt)cancelWorker(receipt);receipt=null;
    for(const name of ['machine','history','human','source','translation','reason'])$(name).value='';
    $('version').textContent='尚未加载历史；机器原稿只读。';
    if($('history-page'))$('history-page').textContent='';
  }
  function clearSelection(){selection='';$('segment').value='';$('selection').textContent='请先选段，再明确加载历史。';clearLoaded();}
  function reset(text='内容已清除；请重新选段并加载。'){
    const wasBusy=dropActive();clearSelection();page=null;durable=[];optionsKey='';$('query').value='';$('results').value='';paintChoices();
    status(text);if(wasBusy)onBusyChange(false);paint();
  }
  function cancel(){
    const wasBusy=dropActive();
    if(receipt){cancelWorker(receipt);receipt.requiresReload=true;status('已取消；草稿仅保留供复制，保存前须重新加载。');}
    else status('已取消；不会自动重试。');
    if(wasBusy)onBusyChange(false);paint();
  }
  function paintChoices(){
    const choices=page?page.segments.map(row=>({id:row.segment_id??row.id,revision:row.revision,edit:row.edit_version})):durable;
    const key=JSON.stringify(choices);if(key===optionsKey)return;optionsKey=key;
    const options=[],first=document.createElement('option');first.value='';first.textContent=page?'选择当前检索页中的段':'选择已确认的机器定稿段';options.push(first);
    for(const row of choices){const option=document.createElement('option');option.value=row.id;option.textContent='机器定稿 · '+row.id+' · 机器版本 '+row.revision+(integer(row.edit)?' / 人工版本 '+row.edit:'');options.push(option);}
    const chosen=$('choice').value;$('choice').replaceChildren(...options);$('choice').value=choices.some(row=>row.id===chosen)?chosen:'';
  }
  function paint(){
    const can=available(),locked=!!active,canEdit=editable(getScope());
    for(const name of ['segment','choice','select','load','query','search'])$(name).disabled=locked||!can;
    $('reload').disabled=locked||!can||!selection;
    $('save').disabled=locked||!can||!canEdit||!receipt||receipt.requiresReload;
    for(const name of ['source','translation','reason']){$(name).readOnly=locked||!can||!canEdit||!receipt||receipt.requiresReload;$(name).disabled=false;}
    for(const name of ['machine','history','human','results'])$(name).readOnly=true;
    $('prev').disabled=locked||!can||!page||page.offset<50;
    $('next').disabled=locked||!can||!page||page.segments.length!==50||page.offset+50>1000000;
    const historyPage=receipt?.history.history_page;
    for(const collection of ['machine','human'])for(const direction of ['prev','next']){const node=$(collection+'-'+direction);if(node){node.hidden=!historyPage;node.disabled=locked||!can||!historyPage||receipt.requiresReload||historyPage[collection+'_'+(direction==='prev'?'previous':'next')]===null;}}
    if($('history-page'))$('history-page').hidden=!historyPage;
    $('clear').disabled=false;$('cancel').disabled=!active&&!receipt;
  }
  function update(snapshot){
    const scope=getScope(),key=identity(scope),previous=observed;observed={key,read:scope.read,owner:scope.owner,edit:scope.edit};
    const changed=previous&&previous.key!==key;
    const lost=previous&&(previous.read===true&&scope.read!==true||previous.owner===true&&scope.owner!==true||receipt&&previous.edit===true&&scope.edit!==true);
    if(changed||lost||((!readable(scope)||scope.idle!==true)&&(receipt||active||selection||page||durable.length))||receipt&&clock()>=receipt.expiresAtMs){reset('账户、权限或历史凭据已变化；私密内容已清除。');return;}
    if(snapshot&&snapshot.id===scope.sessionId&&Array.isArray(snapshot.segments)&&readable(scope)){
      const seen=new Set();durable=snapshot.segments.filter(row=>row?.is_final===true&&id(row.segment_id??row.id)&&(!row.session_id||row.session_id===scope.sessionId)&&(!row.segment_id||row.id===undefined||row.id===row.segment_id)).map(row=>({id:row.segment_id??row.id,revision:integer(row.revision)?row.revision:0})).filter(row=>!seen.has(row.id)&&seen.add(row.id));paintChoices();
    }
    paint();
  }
  function current(owner){
    update();return !destroyed&&active===owner&&owner.generation===generation&&owner.key===identity(getScope())&&available()&&owner.selection===selection&&(owner.kind!=='search'||owner.query===$('query').value);
  }
  function select(segmentId=$('choice').value||$('segment').value){
    update();if(active||!available()||!id(segmentId)){if(!active)status('段标识须为 1–128 个安全 ASCII 字符。');return false;}
    if(selection!==segmentId){clearLoaded();selection=segmentId;}
    $('segment').value=segmentId;$('selection').textContent='已选段：'+segmentId+'；加载不会修改机器原稿。';paint();return true;
  }
  function begin(kind,extra={}){
    let requestId;try{requestId=crypto.randomUUID();}catch{return null;}if(!nonce(requestId))return null;
    const scope=getScope(),owner={kind,requestId,key:identity(scope),sessionId:scope.sessionId,tenantId:scope.tenantId,selection,generation:++generation,requested:false,...extra};
    active=owner;onBusyChange(true);paint();return owner;
  }
  function finish(owner){if(active!==owner)return;active=null;onBusyChange(false);paint();}
  function matches(value,owner){if(!value||value.clientRequestId!==owner.requestId||value.sessionId!==owner.sessionId||value.tenantId!==owner.tenantId)throw invalid();}
  function fail(owner,error){
    if(!current(owner))return;
    const code=error?.code||error?.message;
    if(['content_login_required','content_forbidden','content_gone','content_expired'].includes(code)){reset('登录、读取权限或会话已失效；私密内容已清除。');return;}
    if(owner.kind==='page'&&receipt){receipt.requiresReload=true;cancelWorker(owner,owner.responseToken??owner.loadToken);status(code==='content_history_changed'?'历史版本已变化：草稿、原基线与当前页保留供复制，请明确重新加载；不会自动重试。':'翻页结果未确认：草稿与原基线保留供复制，重新加载前不能保存或翻页。');}
    else if(owner.kind==='save'&&receipt){receipt.requiresReload=true;status(code==='content_conflict'?'人工版本冲突：草稿和原基线已保留供复制。请明确重新加载后再保存。':code==='content_reload_required'?'加载凭据已失效：草稿保留供复制，请重新加载后再保存。':'保存结果未确认：草稿保留供复制，必须重新加载核对；不会自动重试。');}
    else {cancelWorker(owner);status('历史或检索结果未通过校验，未显示新内容。请核对后明确重试。');}
  }
  function machineText(row){return '机器定稿 · 机器版本 '+row.revision+' / 原文版本 '+row.source_revision+'\n原文：'+(row.source_text??'')+'\n译文：'+(row.translated_text??'');}
  function latestText(history,field){return (history.history_page?history.latest_human_edit:history.human_edits.at(-1))?.[field]??history.machine[field]??'';}
  function showHistory(history){
    $('machine').value=machineText(history.machine);
    $('history').value=history.history.map(row=>'机器历史 · 记录 '+row.id+'\n'+machineText(row)).join('\n\n')||'暂无机器历史记录。';
    $('human').value=history.human_edits.map(row=>'人工记录 · 版本 '+row.edit_version+' · 记录 '+row.id+'\n原文：'+(row.source_text??'（沿用机器原文）')+'\n译文：'+(row.translated_text??'（沿用机器译文）')+(row.reason?'\n原因：'+row.reason:'')).join('\n\n')||'暂无人工记录。';
    if($('history-page'))$('history-page').textContent=history.history_page?'每页最多 20 条 · 机器游标 '+history.history_page.machine_after+' / 人工游标 '+history.history_page.human_after+' · 翻页替换当前记录，保留人工草稿。':'';
    $('version').textContent='已加载人工版本 '+history.edit_version+' · 机器原稿只读 · 凭据最多保留 5 分钟';
  }
  async function readHistory(owner,pageRequest){
    const previous=receipt;
    try{
      owner.requested=true;const fields={clientRequestId:owner.requestId,segmentId:owner.selection,...(pageRequest?{...pageRequest,loadToken:owner.loadToken}:{})};
      const value=await send('content.history',fields);owner.responseToken=value?.loadToken;
      if(!current(owner)){cancelWorker(owner,value?.loadToken);return false;}
      matches(value,owner);const now=clock();if(!nonce(value.loadToken)||!integer(value.expiresAtMs)||value.expiresAtMs<=now||value.expiresAtMs>now+300000)throw invalid();
      const history=validateHistory(value.history,owner.sessionId,owner.selection,pageRequest??{pageSize:20,machineAfter:'0',humanAfter:'0'});
      if(pageRequest&&(receipt!==previous||value.loadToken===previous.loadToken||history.edit_version!==previous.history.edit_version||JSON.stringify(history.machine)!==JSON.stringify(previous.history.machine)||JSON.stringify(history.latest_human_edit)!==JSON.stringify(previous.history.latest_human_edit)))throw invalid();
      if(!current(owner))return false;
      clearTimer();receipt={requestId:owner.requestId,requested:true,key:owner.key,loadToken:value.loadToken,expiresAtMs:value.expiresAtMs,history,requiresReload:false};showHistory(history);
      if(!pageRequest){$('source').value=latestText(history,'source_text');$('translation').value=latestText(history,'translated_text');$('reason').value='';}
      status(pageRequest?'历史页已替换；人工草稿保持原样，版本基线未变化。':editable(getScope())?'历史已加载；只会保存你明确改动的人工文本。':'历史已加载；当前仅可只读查看。');
      if(typeof window?.setTimeout==='function')timer=window.setTimeout(()=>{timer=null;update();},Math.max(0,receipt.expiresAtMs-clock()));
      return true;
    }catch(error){fail(owner,error);return false;}finally{finish(owner);}
  }
  async function load(segmentId){
    update();if(active||!available())return false;
    if(segmentId!==undefined&&!select(segmentId))return false;
    if(!selection&&!select($('segment').value))return false;
    if(!id(selection))return false;
    clearLoaded();const owner=begin('load');if(!owner){status('无法生成安全请求标识；没有加载历史。');return false;}
    status('正在加载只读机器历史与人工记录…');return readHistory(owner);
  }
  async function navigateHistory(collection,direction){
    update();if(active||!available()||!receipt||receipt.requiresReload||!['machine','human'].includes(collection)||!['prev','next'].includes(direction))return false;
    const p=receipt.history.history_page;if(!p)return false;const cursor=p[collection+'_'+(direction==='prev'?'previous':'next')];if(cursor===null)return false;
    const pageRequest={pageSize:20,machineAfter:collection==='machine'?cursor:p.machine_after,humanAfter:collection==='human'?cursor:p.human_after,historyVersion:p.version};
    const owner=begin('page',{loadToken:receipt.loadToken});if(!owner)return false;status('正在读取固定版本的历史页；不改动人工草稿…');return readHistory(owner,pageRequest);
  }
  async function search(query=$('query').value,offset=0){
    update();if(active||!available())return false;
    if(!scalar(query)||Array.from(query).length<1||Array.from(query).length>500||!integer(offset)||offset>1000000){status('请输入 1–500 个 Unicode 字符；检索仅按字面匹配。');return false;}
    clearSelection();page=null;$('results').value='';$('query').value=query;paintChoices();
    const owner=begin('search',{query,offset});if(!owner)return false;status('正在进行字面检索；每页最多 50 段…');
    try{
      owner.requested=true;const value=await send('content.search',{clientRequestId:owner.requestId,query,offset});if(!current(owner))return false;
      matches(value,owner);const next=validateSearch(value.page,owner.sessionId,query,offset);if(!current(owner))return false;
      page=next;paintChoices();$('results').value=next.segments.map(row=>'段 '+(row.segment_id??row.id)+' · 机器版本 '+row.revision+' / 人工版本 '+row.edit_version+'\n原文：'+(row.effective_source_text??row.source_text??'')+'\n译文：'+(row.effective_translated_text??row.translated_text??'')).join('\n\n');
      status('字面检索 · 当前页 '+next.segments.length+' 段 · 偏移 '+offset+'；不表示完整总数。选段后须明确加载历史。');return true;
    }catch(error){fail(owner,error);return false;}finally{finish(owner);}
  }
  async function save(){
    update();if(active||!available()||!editable(getScope())||!receipt||receipt.requiresReload)return false;
    let patch;try{patch=createEditPatch(receipt.history,$('source').value,$('translation').value,$('reason').value);if(new TextEncoder().encode(JSON.stringify(patch)).byteLength>65536)throw invalid();}
    catch{status('未发送：须有真正改动，文本每项最多 20000 个 Unicode 字符、原因为 1000 字符；不能为空白、含非法字符或超过 65536 字节。');paint();return false;}
    const owner=begin('save',{loadToken:receipt.loadToken,expected:receipt.history.edit_version});if(!owner)return false;status('正在保存人工稿；机器原稿不会改写…');
    try{
      const fields={clientRequestId:owner.requestId,loadToken:owner.loadToken,segmentId:owner.selection,expectedEditVersion:patch.expected_edit_version};
      if(Object.hasOwn(patch,'source_text'))fields.sourceText=patch.source_text;
      if(Object.hasOwn(patch,'translated_text'))fields.translatedText=patch.translated_text;
      if(Object.hasOwn(patch,'reason'))fields.reason=patch.reason;
      owner.requested=true;const value=await send('content.save',fields);if(!current(owner))return false;
      matches(value,owner);if(value.loadToken!==owner.loadToken)throw invalid();const result=validateSave(value.result,owner.sessionId,owner.selection,owner.expected);if(!current(owner))return false;
      receipt.requiresReload=true;$('version').textContent='服务已确认人工版本 '+result.edit_version+' · 当前显示仍为加载版本 '+receipt.history.edit_version+'；重新加载才能继续编辑。';
      status('人工稿已保存；草稿保留供复制。机器原稿未改写，请明确重新加载核对。');return true;
    }catch(error){fail(owner,error);return false;}finally{finish(owner);}
  }
  listen('select','click',()=>select());listen('load','click',()=>void load());listen('reload','click',()=>void load());listen('save','click',()=>void save());listen('clear','click',()=>reset());listen('cancel','click',cancel);
  for(const collection of ['machine','human'])for(const direction of ['prev','next'])if($(collection+'-'+direction))listen(collection+'-'+direction,'click',()=>void navigateHistory(collection,direction));
  listen('search','click',()=>void search());listen('prev','click',()=>{if(page)void search(page.q,page.offset-50);});listen('next','click',()=>{if(page&&page.segments.length===50)void search(page.q,page.offset+50);});
  listen('segment','input',()=>{if(active)return;const value=$('segment').value;if(value!==selection){clearSelection();$('segment').value=value;paint();}});
  listen('choice','change',()=>{if(active)return;const value=$('choice').value;clearSelection();$('choice').value=value;$('segment').value=value;paint();});
  listen('query','input',()=>{const value=$('query').value;if(active?.kind==='save')return;const wasBusy=dropActive();clearSelection();page=null;$('results').value='';$('query').value=value;paintChoices();if(wasBusy)onBusyChange(false);status('检索词已变化；请明确点击字面检索。');paint();});
  function destroy(){if(destroyed)return;destroyed=true;reset('内容已清除。');for(const remove of listeners)remove();window?.removeEventListener?.('pagehide',destroy);}
  window?.addEventListener?.('pagehide',destroy,{once:true});
  status('请先登录并选择有读取权限的会话，再选段加载历史。');update();paintChoices();
  return {load,navigateHistory,search,save,select,cancel,reset,update,destroy,get busy(){return !!active;}};
}
export default createContentPanel;
