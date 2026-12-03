// Receipt/permit state and bytes are memory-only. This module never reads credentials.
const MAX_BYTES=8*1024*1024,MAX_CHUNK=32*1024;
const FORMATS=Object.freeze({txt:{mime:'text/plain',label:'TXT'},json:{mime:'application/json',label:'JSON'},srt:{mime:'application/x-subrip',label:'SRT'},vtt:{mime:'text/vtt',label:'WebVTT'}});
const EDITIONS=Object.freeze({machine:'机器版',reviewed:'审校版'});
const identifier=value=>typeof value==='string'&&/^[A-Za-z0-9_-]{1,128}$(?![\s\S])/.test(value);
const nonce=value=>typeof value==='string'&&/^[A-Za-z0-9_-]{16,128}$(?![\s\S])/.test(value);
const hash=value=>typeof value==='string'&&/^[a-f0-9]{64}$(?![\s\S])/.test(value);
const integer=value=>Number.isSafeInteger(value)&&value>=0;
const invalid=()=>new Error('export_unavailable');
const filename=(sessionId,edition,format)=>'transcript-'+sessionId+'-'+edition+'.'+format;
const scopeKey=scope=>JSON.stringify([scope?.authenticated===true,scope?.base,scope?.authGeneration??null,scope?.uiGeneration??null,scope?.tenantId,scope?.sessionId]);
const allowed=scope=>scope?.authenticated===true&&typeof scope.base==='string'&&scope.base.length>0&&identifier(scope.tenantId)&&identifier(scope.sessionId)&&scope.read===true&&scope.export===true&&scope.idle===true;

function metadata(value,scope,requestId,format,edition,now){
  if(!value||!nonce(value.receiptId)||value.clientRequestId!==requestId||value.sessionId!==scope.sessionId||value.tenantId!==scope.tenantId||value.format!==format||value.edition!==edition||value.mime!==FORMATS[format]?.mime||value.filename!==filename(scope.sessionId,edition,format)||!integer(value.bytes)||value.bytes>MAX_BYTES||!hash(value.payloadSha256)||!hash(value.resultVersion)||!integer(value.expiresAtMs)||value.expiresAtMs<=now||value.expiresAtMs>now+60000)throw invalid();
  // Copy only protocol metadata: no titles, paths, response bodies or other fields.
  return Object.freeze(Object.fromEntries(['receiptId','clientRequestId','sessionId','tenantId','format','edition','mime','filename','bytes','payloadSha256','resultVersion','expiresAtMs'].map(key=>[key,value[key]])));
}
function decodeChunk(value){
  if(typeof value!=='string'||value.length>4*Math.ceil(MAX_CHUNK/3)||value.length%4!==0||!/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(value))throw invalid();
  const raw=globalThis.atob(value);
  if(raw.length>MAX_CHUNK||globalThis.btoa(raw)!==value)throw invalid();
  return Uint8Array.from(raw,char=>char.charCodeAt(0));
}

export function createExportPanel({document,window,send,getScope,isBlocked=()=>false,onBusyChange=()=>{},clock=Date.now,crypto=globalThis.crypto,URL=window?.URL??globalThis.URL,Blob=window?.Blob??globalThis.Blob,saveFilePicker}={}){
  const ids=['export-format','export-edition','export-prepare','export-save','export-cancel','export-metadata','export-status','export-warning'];
  const nodes=Object.fromEntries(ids.map(id=>[id,document?.getElementById(id)]));
  if(ids.some(id=>!nodes[id]))return {prepare:async()=>false,save:async()=>false,cancel(){},reset(){},invalidate(){},update(){},destroy(){},get busy(){return false;}};
  const $=id=>nodes[id],listeners=[];
  const picker=saveFilePicker===undefined?(typeof window?.showSaveFilePicker==='function'?window.showSaveFilePicker.bind(window):null):saveFilePicker;
  let current=null,serial=0,busy=false,destroyed=false,objectURL=null;
  // Older strict DOM fixtures do not parse static select children. Only option nodes
  // are initialized; in production the HTML options are used without replacement.
  for(const [id,values] of [['export-format',Object.entries(FORMATS).map(([value,item])=>[value,item.label])],['export-edition',Object.entries(EDITIONS)]]){
    if(!$(id).children?.length)for(const [value,label] of values){const option=document.createElement('option');option.value=value;option.textContent=label;$(id).append(option);}
    if(!values.some(([value])=>value===$(id).value))$(id).value=values[0][0];
  }
  const status=text=>{$('export-status').textContent=text;};
  function selected(){return {format:$('export-format').value,edition:$('export-edition').value};}
  function setBusy(value){if(busy===value)return;busy=value;onBusyChange(value);}
  function revokeURL(){
    const previous=objectURL;objectURL=null;if(!previous)return;
    if(previous.timer!==null)(window?.clearTimeout??globalThis.clearTimeout).call(window,previous.timer);
    try{URL.revokeObjectURL(previous.value);}catch{}
  }
  function cancelWorker(owner,receiptId=owner.meta?.receiptId){
    if(!owner.requested)return;
    try{Promise.resolve(send('export.cancel',{clientRequestId:owner.requestId,...(nonce(receiptId)?{receiptId}:{})})).catch(()=>{});}catch{}
  }
  function wipe(owner){if(owner.bytes){owner.bytes.fill(0);owner.bytes=null;}}
  function abortWriter(owner){
    const writer=owner.writer;owner.writer=null;
    if(writer&&!owner.closed)try{Promise.resolve(writer.abort()).catch(()=>{});}catch{}
  }
  function discard(owner){
    owner.controller.abort();wipe(owner);abortWriter(owner);cancelWorker(owner);
    if(current===owner){current=null;serial++;setBusy(false);$('export-metadata').textContent='';paint();}
  }
  function invalidate(){if(current)discard(current);revokeURL();status('导出已清除；请重新准备。');paint();}
  function assertCurrent(owner){
    const scope=getScope(),choice=selected();
    if(destroyed||current!==owner||owner.serial!==serial||owner.controller.signal.aborted||scopeKey(scope)!==owner.key||!allowed(scope)||isBlocked()||choice.format!==owner.format||choice.edition!==owner.edition||owner.meta&&clock()>=owner.meta.expiresAtMs||owner.authorizedUntilMs!==null&&clock()>=owner.authorizedUntilMs)throw invalid();
  }
  function paint(){
    const can=allowed(getScope())&&!isBlocked()&&!destroyed;
    $('export-format').disabled=busy||!can;$('export-edition').disabled=busy||!can;
    $('export-prepare').disabled=busy||!can;
    $('export-save').disabled=busy||!can||!current?.meta;
    $('export-cancel').disabled=!current&&!objectURL;
    $('export-warning').textContent=picker?'保存前会打开浏览器文件选择对话框；覆盖仅由该对话框确认。文件提供程序可能接收数据，失去权限后无法召回已接收的字节。':'此浏览器不支持文件选择器。保存副本由浏览器选择文件夹或提示；可能不阻止覆盖。实际下载偏好行为尚未验证。';
  }
  function update(){
    if(current&&(scopeKey(getScope())!==current.key||!allowed(getScope())||current.meta&&clock()>=current.meta.expiresAtMs)){invalidate();return;}
    paint();
  }
  async function prepare(){
    const scope=getScope(),{format,edition}=selected();
    if(destroyed||busy||isBlocked()||!allowed(scope)||!Object.hasOwn(FORMATS,format)||!Object.hasOwn(EDITIONS,edition))return false;
    if(current)discard(current);revokeURL();
    let requestId;try{requestId=crypto.randomUUID();}catch{status('无法安全准备导出；请检查浏览器支持。');paint();return false;}
    if(!nonce(requestId)){status('无法安全准备导出；请检查浏览器支持。');paint();return false;}
    const owner={serial:++serial,key:scopeKey(scope),scope:{sessionId:scope.sessionId,tenantId:scope.tenantId},format,edition,requestId,meta:null,controller:new AbortController(),requested:false,bytes:null,writer:null,closed:false,authorizedUntilMs:null};
    current=owner;setBusy(true);paint();status('正在准备导出；不会显示或保存正文。');
    try{
      assertCurrent(owner);owner.requested=true;
      const value=await send('export.prepare',{clientRequestId:requestId,format,edition});
      try{assertCurrent(owner);}catch(error){cancelWorker(owner,value?.receiptId);throw error;}
      owner.meta=metadata(value,owner.scope,requestId,format,edition,clock());assertCurrent(owner);
      const meta=owner.meta;$('export-metadata').textContent='文件：'+meta.filename+' · '+FORMATS[format].label+' / '+EDITIONS[edition]+' · '+meta.bytes+' 字节\nSHA-256：'+meta.payloadSha256+'\n版本：'+meta.resultVersion;
      status('已准备；请在 60 秒内点击“保存副本”。');return true;
    }catch{if(current===owner){discard(owner);status('导出未准备好或权限已变化；请重新准备。');}return false;}
    finally{if(current===owner){setBusy(false);paint();}}
  }
  function committed(value,owner){
    const meta=owner.meta;
    if(!value||value.receiptId!==meta.receiptId||value.permitId!==owner.permitId)throw invalid();
    for(const key of ['sessionId','tenantId','format','edition','mime','filename','bytes','payloadSha256','resultVersion'])if(value[key]!==meta[key])throw invalid();
    if(!integer(value.authorizedUntilMs)||value.authorizedUntilMs<=clock()||value.authorizedUntilMs>clock()+5000||value.authorizedUntilMs>meta.expiresAtMs)throw invalid();
    owner.authorizedUntilMs=value.authorizedUntilMs;
  }
  async function assemble(owner){
    assertCurrent(owner);
    const permit=await send('export.authorize',{clientRequestId:owner.requestId,receiptId:owner.meta.receiptId});assertCurrent(owner);
    if(permit?.receiptId!==owner.meta.receiptId||!nonce(permit.permitId)||!integer(permit.authorizedUntilMs)||permit.authorizedUntilMs<=clock()||permit.authorizedUntilMs>clock()+5000||permit.authorizedUntilMs>owner.meta.expiresAtMs)throw invalid();
    owner.permitId=permit.permitId;owner.authorizedUntilMs=permit.authorizedUntilMs;
    owner.bytes=new Uint8Array(owner.meta.bytes);let offset=0;
    do{
      assertCurrent(owner);
      const part=await send('export.chunk',{clientRequestId:owner.requestId,receiptId:owner.meta.receiptId,permitId:owner.permitId,offset});assertCurrent(owner);
      if(part?.receiptId!==owner.meta.receiptId||part.permitId!==owner.permitId||part.offset!==offset||part.totalBytes!==owner.meta.bytes||!integer(part.nextOffset)||typeof part.done!=='boolean')throw invalid();
      const decoded=decodeChunk(part.base64);
      try{
        if(part.nextOffset!==offset+decoded.length||part.nextOffset>owner.meta.bytes||part.done!==(part.nextOffset===owner.meta.bytes)||decoded.length===0&&owner.meta.bytes!==0)throw invalid();
        owner.bytes.set(decoded,offset);offset=part.nextOffset;
      }finally{decoded.fill(0);}
      if(part.done)break;
    }while(offset<owner.meta.bytes);
    assertCurrent(owner);
    const digest=await crypto.subtle.digest('SHA-256',owner.bytes);assertCurrent(owner);
    const digestBytes=new Uint8Array(digest),actual=Array.from(digestBytes,byte=>byte.toString(16).padStart(2,'0')).join('');digestBytes.fill(0);
    if(actual!==owner.meta.payloadSha256)throw invalid();
    // resultVersion commits the HTTP result, not the local byte hash. Both are
    // independently checked: payload digest above and all prepare fields below.
    assertCurrent(owner);
    const final=await send('export.commit',{clientRequestId:owner.requestId,receiptId:owner.meta.receiptId,permitId:owner.permitId});assertCurrent(owner);
    committed(final,owner);assertCurrent(owner);
  }
  async function save(){
    const owner=current;if(!owner?.meta||busy||destroyed)return false;
    try{assertCurrent(owner);}catch{invalidate();return false;}
    setBusy(true);paint();status('请选择保存位置；正在核对导出权限。');
    let picked,downloadClicked=false;
    try{
      // This invocation stays in the explicit Save click's synchronous stack.
      // Never await worker authorization before asking for the browser dialog.
      if(picker){assertCurrent(owner);picked=picker({suggestedName:filename(owner.scope.sessionId,owner.edition,owner.format),excludeAcceptAllOption:true,types:[{description:FORMATS[owner.format].label,accept:{[owner.meta.mime]:['.'+owner.format]}}]});}
      const handle=picker?await picked:null;assertCurrent(owner);
      if(picker&&typeof handle?.createWritable!=='function')throw invalid();
      await assemble(owner);assertCurrent(owner);
      if(picker){
        assertCurrent(owner);owner.writer=await handle.createWritable();assertCurrent(owner);
        assertCurrent(owner);await owner.writer.write(owner.bytes);assertCurrent(owner);
        // No await between the final scope/nonce/deadline check and close().
        assertCurrent(owner);await owner.writer.close();owner.closed=true;assertCurrent(owner);
      }else{
        assertCurrent(owner);revokeURL();
        const blob=new Blob([owner.bytes],{type:owner.meta.mime});
        objectURL={value:URL.createObjectURL(blob),timer:null,owner};
        const link=document.createElement('a');link.href=objectURL.value;link.download=filename(owner.scope.sessionId,owner.edition,owner.format);link.rel='noopener';
        // A synthetic anchor is only the consequence of this explicit Save click.
        assertCurrent(owner);link.click();downloadClicked=true;
        const retained=objectURL;if(retained)retained.timer=(window?.setTimeout??globalThis.setTimeout).call(window,()=>{if(objectURL===retained)revokeURL();},1000);
      }
      if(current===owner)status(picker?'文件提供程序已完成保存请求；不会保留导出正文。':'已交给浏览器下载；保存位置和覆盖行为由浏览器设置决定。');
      return true;
    }catch{if(current===owner)status('保存未确认或已取消；请重新准备。已交给文件提供程序的数据无法远程召回。');return false;}
    finally{
      if(!downloadClicked&&objectURL?.owner===owner)revokeURL();
      wipe(owner);abortWriter(owner);cancelWorker(owner);
      if(current===owner){current=null;serial++;setBusy(false);$('export-metadata').textContent='';paint();}
    }
  }
  function cancel(){invalidate();}
  function destroy(){if(destroyed)return;invalidate();destroyed=true;for(const remove of listeners)remove();paint();}
  for(const [id,type,fn] of [['export-prepare','click',()=>void prepare()],['export-save','click',()=>void save()],['export-cancel','click',cancel],['export-format','change',invalidate],['export-edition','change',invalidate]]){
    $(id).addEventListener(type,fn);listeners.push(()=>$(id).removeEventListener(type,fn));
  }
  paint();
  return {prepare,save,cancel,reset:invalidate,invalidate,update,destroy,get busy(){return busy;}};
}
export default createExportPanel;
