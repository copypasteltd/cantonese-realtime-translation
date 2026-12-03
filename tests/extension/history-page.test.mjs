/** Synthetic Node-only keyset fixtures; no browser, service, audio, SDK or models. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {randomUUID} from 'node:crypto';
import {readFile} from 'node:fs/promises';
import {validateHistory,createEditPatch,createTranscriptContent} from '../../apps/chrome-extension/src/transcript-content.mjs';
import {message,validMessage,safeError} from '../../apps/chrome-extension/src/messages.mjs';
import createContentPanel from '../../apps/chrome-extension/src/content-panel.mjs';
const sid='session-A',seg='segment-A',pin='a'.repeat(64),otherPin='b'.repeat(64),token='opaque-load-token-0001';
const request=(machineAfter='0',humanAfter='0',historyVersion=pin)=>({pageSize:20,machineAfter,humanAfter,...(historyVersion===undefined?{}:{historyVersion})});
const machine=(patch={})=>({id:seg,session_id:sid,segment_id:seg,track_id:'track-A',start_ms:0,end_ms:1200,source_text:'機器原文',translated_text:'机器译文',revision:300,source_revision:1,is_final:true,model_profile_version:'fixture:1',translation_state:'complete',...patch});
const human=(i,patch={})=>({id:i,session_id:sid,segment_id:seg,edit_version:i,machine_revision:300,source_revision:1,source_text:'人工原文 '+i,translated_text:null,reason:null,...patch});
const machines=Array.from({length:245},(_,i)=>machine({id:i+1,revision:i+1})),humans=Array.from({length:245},(_,i)=>human(i+1));
function paged(m='0',h='0',version=pin){
 const pick=(rows,after)=>structuredClone(rows.filter(row=>row.id>Number(after)).slice(0,20)),history=pick(machines,m),human_edits=pick(humans,h);
 const edges=(rows,after)=>({next:rows.at(-1)?.id<245?String(rows.at(-1).id):null,previous:after==='0'?null:String(Math.max(0,Number(after)-20))});
 const me=edges(history,m),he=edges(human_edits,h);
 return {session_id:sid,segment_id:seg,machine:machine(),history,human_edits,edit_version:245,latest_human_edit:human(245),history_page:{version,page_size:20,machine_after:m,human_after:h,machine_next:me.next,human_next:he.next,machine_previous:me.previous,human_previous:he.previous}};
}
const legacy=()=>({session_id:sid,segment_id:seg,machine:machine(),history:[machines[0]],human_edits:[],edit_version:0});
const invalid=fn=>assert.throws(fn,{code:'content_invalid_response'}),failure=code=>Object.assign(new Error('private raw error'),{code});
const deferred=()=>{let resolve;const promise=new Promise(yes=>resolve=yes);return {promise,resolve};};
function response(value,status=200){let read=0,cancel=0;const bytes=new TextEncoder().encode(JSON.stringify(value)),reader={async read(){return ++read===1?{done:false,value:bytes}:{done:true};},async cancel(){cancel++;},releaseLock(){}};return {status,ok:status>=200&&status<300,headers:{get:key=>key.toLowerCase()==='content-type'?'application/json':null},body:{getReader:()=>reader,async cancel(){cancel++;}},get reads(){return read;},get cancels(){return cancel;}};}
function worker(){
 const context={base:'https://fixture.invalid',ticket:1,sessionId:sid,tenantId:'tenant-A',auth:{token:'fixture-only',generation:'auth-A',expiresAt:Date.now()+600000,userId:'user-A'}},log=[];
 const h={context,log,hook:null,revoked:0};
 const content=createTranscriptContent({capture:async()=>structuredClone(context),guard:async captured=>{if(JSON.stringify(captured)!==JSON.stringify(context))throw failure('content_scope_changed');},syncWorkspace:async()=>{},unauthorized:async()=>{h.revoked++;return true;},denied:async()=>true,fetcher:async(url,options)=>{
  const u=new URL(url);log.push({u,options});if(h.hook){const result=await h.hook(u,options);if(result!==undefined)return result;}
  if(u.pathname.endsWith('/history'))return response(paged(u.searchParams.get('machine_after'),u.searchParams.get('human_after')));
  if(u.pathname.endsWith('/edits'))return response({session_id:sid,segment_id:seg,edit_version:246,human_edit:human(246)},201);
  return response({id:sid,tenant_id:'tenant-A',expires_at:null,state:'completed',permissions:{read:true,owner:true,edit:true}});
 }});
 h.content=content;h.load=()=>content.handle({type:'content.history',clientRequestId:randomUUID(),segmentId:seg});
 h.page=(meta,m='20',h='0',extra={})=>content.handle({type:'content.history',clientRequestId:randomUUID(),segmentId:seg,loadToken:meta.loadToken,...request(m,h),...extra});
 h.save=meta=>content.handle({type:'content.save',clientRequestId:randomUUID(),segmentId:seg,loadToken:meta.loadToken,expectedEditVersion:245,sourceText:'新的人工稿'});
 h.close=()=>content.invalidate();return h;
}
const html=await readFile(new URL('../../apps/chrome-extension/src/sidepanel.html',import.meta.url),'utf8');
class Node {
 constructor(){this.value='';this.textContent='';this.disabled=false;this.readOnly=false;this.hidden=false;this.children=[];this.listeners=new Map();}
 addEventListener(kind,fn){this.listeners.set(kind,fn);}removeEventListener(kind){this.listeners.delete(kind);}replaceChildren(...children){this.children=children;}
}
function panel({legacyDOM=false}={}){
 const nodes=new Map([...html.matchAll(/id="(content-[^"]+)"/g)].map(match=>[match[1],new Node()]));
 if(legacyDOM)for(const id of ['machine-prev','machine-next','human-prev','human-next','history-page'])nodes.delete('content-'+id);
 const scope={authenticated:true,base:'https://fixture.invalid',authGeneration:'auth-A',uiGeneration:1,tenantId:'tenant-A',sessionId:sid,read:true,owner:true,edit:true,idle:true},calls=[],timers=new Map();
 const h={scope,calls,nodes,hook:null};const send=async(type,fields)=>{calls.push({type,...fields});if(h.hook){const result=await h.hook(type,fields);if(result!==undefined)return result;}
  if(type==='content.history')return {clientRequestId:fields.clientRequestId,loadToken:randomUUID(),sessionId:sid,tenantId:scope.tenantId,expiresAtMs:Date.now()+100000,history:paged(fields.machineAfter??'0',fields.humanAfter??'0')};
  if(type==='content.save')return {clientRequestId:fields.clientRequestId,loadToken:fields.loadToken,sessionId:sid,tenantId:scope.tenantId,result:{session_id:sid,segment_id:seg,edit_version:246,human_edit:human(246)}};
  return {cancelled:true};};
 h.panel=createContentPanel({document:{getElementById:id=>nodes.get(id)??null,createElement:()=>new Node()},window:{setTimeout(fn){const id=randomUUID();timers.set(id,fn);return id;},clearTimeout:id=>timers.delete(id),addEventListener(){},removeEventListener(){}},send,getScope:()=>scope,crypto:{randomUUID}});
 h.$=name=>nodes.get('content-'+name);h.load=()=>h.panel.load(seg);h.close=()=>h.panel.destroy();return h;
}

test('01 exact history message fields use canonical safe decimal and fixed actual page size',()=>{
 const make=fields=>validMessage(message('worker','content.history',{clientRequestId:randomUUID(),segmentId:seg,...fields}),'worker');
 assert.equal(make({}),true);assert.equal(make({pageSize:20,machineAfter:'0',humanAfter:'0'}),true);assert.equal(make({...request('9007199254740991','0'),loadToken:token}),true);
 for(const cursor of [0,true,'01','+1','-1','1 ','1\n','9007199254740992','1e2'])assert.equal(make({...request(cursor),loadToken:token}),false);
 for(const fields of [{pageSize:'20'},{pageSize:21},{pageSize:1},{historyVersion:pin},{machineAfter:'1'},{...request(),loadToken:token,url:'https://evil.invalid'},{...request(),loadToken:token,historyVersion:'A'.repeat(64)}])assert.equal(make(fields),false);
 assert.equal(safeError(failure('content_history_changed')),'content_history_changed');
});
test('02 >200 total rows remain independently replaceable bounded20 pages',()=>{
 let seen=0;for(let after='0';;){const raw=paged(after),value=validateHistory(raw,sid,seg,request(after));assert.equal(value.human_edits.length,20);assert.ok(value.history.length<=20);seen+=value.history.length;if(value.history_page.machine_next===null)break;after=value.history_page.machine_next;}
 assert.equal(seen,245);
});
test('03 middle human pages need not start1 but remain locally contiguous and latest remains245',()=>{
 const value=validateHistory(paged('0','200'),sid,seg,request('0','200'));assert.equal(value.human_edits[0].edit_version,201);assert.equal(value.edit_version,245);assert.equal(value.latest_human_edit.edit_version,245);
 const broken=paged('0','200');broken.human_edits[1].edit_version=203;invalid(()=>validateHistory(broken,sid,seg,request('0','200')));
});
test('04 offpage latest nullable override is the edit baseline rather than page last',()=>{
 const value=paged();value.latest_human_edit.translated_text='最新译文';
 assert.deepEqual(createEditPatch(value,'人工原文 245','最新译文改'),{expected_edit_version:245,translated_text:'最新译文改'});
 assert.throws(()=>createEditPatch(value,'人工原文 245','最新译文'),{code:'content_unchanged'});
});
test('05 exact requested pin cursors and page size reject mismatches',()=>{
 for(const patch of [{version:otherPin},{machine_after:'20'},{human_after:'20'},{page_size:'20'},{page_size:19},{extra:true}]){const value=paged();Object.assign(value.history_page,patch);invalid(()=>validateHistory(value,sid,seg,request()));}
 invalid(()=>validateHistory(paged('20'),sid,seg,{pageSize:20,machineAfter:'20',humanAfter:'0'}));
});
test('06 metadata cursor ordering canonicality and next row coherence fail closed',()=>{
 for(const patch of [{machine_next:'19'},{machine_next:'01'},{machine_next:'9007199254740992'},{machine_previous:'0'},{human_next:null}]){const value=paged();Object.assign(value.history_page,patch);invalid(()=>validateHistory(value,sid,seg,request()));}
 for(const previous of [null,'20','21']){const value=paged('20');value.history_page.machine_previous=previous;invalid(()=>validateHistory(value,sid,seg,request('20')));}
});
test('07 sparse duplicate over20 crossscope and unsafe page rows are rejected',()=>{
 const changes=[v=>v.history=new Array(2),v=>v.history.push(machine({id:21})),v=>v.history[1]=v.history[0],v=>v.human_edits[0]={...v.human_edits[0],session_id:'other'},v=>v.latest_human_edit={...v.latest_human_edit,id:2**53},v=>v.history[0]={...v.history[0],id:0},v=>v.human_edits[0]={...v.human_edits[0],source_text:'x\ud800'}];
 for(const change of changes){const value=structuredClone(paged());change(value);invalid(()=>validateHistory(value,sid,seg,request()));}
});
test('08 latest and last-page versions rows and fields must cohere',()=>{
 for(const change of [v=>v.edit_version=244,v=>v.latest_human_edit=null,v=>v.latest_human_edit.source_text='forged',v=>v.human_edits.at(-1).edit_version=244]){const value=structuredClone(paged('240','240'));change(value);invalid(()=>validateHistory(value,sid,seg,request('240','240')));}
 const empty={...legacy(),latest_human_edit:null,history_page:{...paged().history_page,machine_next:null,human_next:null}};assert.equal(validateHistory(empty,sid,seg,request()).edit_version,0);
});
test('09 legacy initial <=200 remains accepted but pinned continuation cannot downgrade',()=>{
 assert.equal(validateHistory(legacy(),sid,seg,{pageSize:20,machineAfter:'0',humanAfter:'0'}).edit_version,0);
 invalid(()=>validateHistory(legacy(),sid,seg,request()));const oversized=legacy();oversized.history=machines;invalid(()=>validateHistory(oversized,sid,seg));
});
test('10 raw8MiB and max edit version caps remain while editcount245 is saveable',()=>{
 const value=paged();assert.equal(createEditPatch(value,'修改').expected_edit_version,245);value.secret='x'.repeat(8*1024*1024);assert.throws(()=>validateHistory(value,sid,seg,request()),{code:'content_too_large'});
 const last=paged('240','240');last.latest_human_edit.edit_version=2147483647;last.human_edits=last.human_edits.map((v,i)=>({...v,edit_version:2147483643+i}));last.edit_version=2147483647;assert.throws(()=>createEditPatch(last,'修改'),{code:'content_invalid_request'});
});
test('11 worker initial Load adds only whitelisted page20 zero cursors, no version',async()=>{
 const h=worker();try{await h.load();const call=h.log.find(call=>call.u.pathname.endsWith('/history'));assert.equal(call.u.search,'?page_size=20&machine_after=0&human_after=0');assert.equal(call.options.method,'GET');assert.equal(call.options.credentials,'omit');assert.equal(call.options.redirect,'error');}finally{h.close();}
});
test('12 worker independent pages rotate token, old cancel cannot erase new baseline',async()=>{
 const h=worker();try{const first=await h.load(),second=await h.page(first),third=await h.page(second,'20','20');assert.notEqual(first.loadToken,second.loadToken);assert.equal(third.history.history_page.machine_after,'20');assert.equal(third.history.history_page.human_after,'20');assert.equal(h.content.handle instanceof Function,true);assert.deepEqual(await h.content.handle({type:'content.cancel',clientRequestId:first.clientRequestId,loadToken:first.loadToken}),{cancelled:false});assert.equal((await h.save(third)).result.edit_version,246);}finally{h.close();}
});
test('13 worker disallows arbitrary or dual cursors and wrong pins before GET',async()=>{
 const h=worker();try{const first=await h.load(),count=h.log.length;for(const [m,n,extra] of [['21','0',{}],['20','20',{}],['20','0',{historyVersion:otherPin}],['20','0',{loadToken:token}]])await assert.rejects(h.page(first,m,n,extra),{code:'content_reload_required'});assert.equal(h.log.length,count);}finally{h.close();}
});
test('14 worker page409 reads no error bytes, blocks pages/save and never retries GET',async()=>{
 const h=worker();try{const first=await h.load(),raw=response('private error',409);h.hook=u=>u.pathname.endsWith('/history')?raw:undefined;await assert.rejects(h.page(first),{code:'content_history_changed'});const count=h.log.length;assert.equal(raw.reads,0);await assert.rejects(h.page(first),{code:'content_reload_required'});await assert.rejects(h.save(first),{code:'content_reload_required'});assert.equal(h.log.length,count);assert.equal(h.log.filter(v=>v.u.pathname.endsWith('/history')).length,2);}finally{h.close();}
});
test('15 malformed or samepin changed current page never authorizes save',async()=>{
 for(const change of [v=>v.history_page.version=otherPin,v=>v.history_page.machine_after='0',v=>v.machine.source_text='changed']){const h=worker();try{const first=await h.load();h.hook=u=>{if(u.pathname.endsWith('/history')){const v=structuredClone(paged('20'));change(v);return response(v);}};await assert.rejects(h.page(first),{code:'content_invalid_response'});await assert.rejects(h.save(first),{code:'content_reload_required'});}finally{h.close();}}
});
test('16 page request owns nonce while building; uncertain transport requires Reload',async()=>{
 const h=worker(),entered=deferred(),gate=deferred();try{const first=await h.load();h.hook=async u=>{if(u.pathname.endsWith('/history')){entered.resolve();await gate.promise;throw new Error('network uncertain');}};const pending=h.page(first);await entered.promise;await assert.rejects(h.save(first),{code:'content_busy'});gate.resolve();await assert.rejects(pending,{code:'content_failed'});await assert.rejects(h.save(first),{code:'content_reload_required'});}finally{gate.resolve();h.close();}
});
test('17 full credential changes reject page baseline even with same visible identity',async()=>{
 for(const patch of [{token:'changed'},{generation:'changed'},{userId:'other'},{expiresAt:Date.now()+500000}]){const h=worker();try{const first=await h.load();Object.assign(h.context.auth,patch);const count=h.log.length;await assert.rejects(h.page(first),{code:'content_reload_required'});assert.equal(h.log.length,count);}finally{h.close();}}
});
test('18 current401 after cancelled page is header-authoritative and body-free',async()=>{
 const h=worker(),entered=deferred(),gate=deferred();try{const first=await h.load(),raw=response('private malformed',401);h.hook=async u=>{if(u.pathname.endsWith('/history')){entered.resolve();return gate.promise;}};const id=randomUUID(),pending=h.page(first,'20','0',{clientRequestId:id});await entered.promise;await h.content.handle({type:'content.cancel',clientRequestId:id,loadToken:first.loadToken});gate.resolve(raw);await assert.rejects(pending,{code:'content_login_required'});assert.equal(h.revoked,1);assert.equal(raw.reads,0);}finally{h.close();}
});
test('19 UI shows latest offpage baseline and preserves every draft byte through independent navigation',async()=>{
 const h=panel();try{assert.equal(await h.load(),true);assert.equal(h.$('source').value,'人工原文 245');const source=' e\u0301\t\r\n𠮷 ',translation=' 译文\r\n',reason='理由\t';h.$('source').value=source;h.$('translation').value=translation;h.$('reason').value=reason;
 assert.equal(await h.panel.navigateHistory('machine','next'),true);assert.match(h.$('history').value,/记录 21/);assert.doesNotMatch(h.$('history').value,/记录 1\n/);assert.equal(await h.panel.navigateHistory('human','next'),true);assert.match(h.$('human').value,/版本 21/);
 for(const [name,want] of [['source',source],['translation',translation],['reason',reason]])assert.equal(h.$(name).value,want);
 const requests=h.calls.filter(v=>v.type==='content.history');assert.notEqual(requests[1].loadToken,requests[2].loadToken);assert.equal(requests[2].machineAfter,'20');assert.equal(requests[2].humanAfter,'20');assert.equal(await h.panel.save(),true);assert.equal(h.calls.find(v=>v.type==='content.save').expectedEditVersion,245);
 }finally{h.close();}
});
test('20 UI409 preserves exact old page baseline draft and disables save/pages without autoGET',async()=>{
 const h=panel();try{await h.load();h.$('source').value='草稿';const old=h.$('history').value;h.hook=type=>{if(type==='content.history')throw failure('content_history_changed');};assert.equal(await h.panel.navigateHistory('machine','next'),false);assert.equal(h.$('history').value,old);assert.equal(h.$('source').value,'草稿');assert.equal(h.$('save').disabled,true);assert.equal(h.$('machine-next').disabled,true);assert.equal(await h.panel.save(),false);assert.equal(await h.panel.navigateHistory('human','next'),false);assert.equal(h.calls.filter(v=>v.type==='content.history').length,2);assert.match(h.$('status').textContent,/不会自动重试/);}finally{h.close();}
});
test('21 UI malformed requested page metadata preserves drafts but requires explicit Reload',async()=>{
 const h=panel();try{await h.load();h.$('translation').value='草稿';h.hook=(type,fields)=>{if(type==='content.history')return {clientRequestId:fields.clientRequestId,loadToken:randomUUID(),sessionId:sid,tenantId:'tenant-A',expiresAtMs:Date.now()+100000,history:paged('0')};};assert.equal(await h.panel.navigateHistory('machine','next'),false);assert.equal(h.$('translation').value,'草稿');assert.equal(h.$('save').disabled,true);}finally{h.close();}
});
test('22 stale page cannot overwrite new identity or release successor busy controls',async()=>{
 const h=panel(),entered=deferred(),gate=deferred();try{await h.load();let pageFields;h.hook=async(type,fields)=>{if(type==='content.history'&&fields.loadToken){pageFields=fields;entered.resolve();return gate.promise;}};const pending=h.panel.navigateHistory('machine','next');await entered.promise;h.scope.authGeneration='auth-B';h.panel.update();h.hook=null;assert.equal(await h.load(),true);h.$('source').value='new identity';gate.resolve({clientRequestId:pageFields.clientRequestId,loadToken:randomUUID(),sessionId:sid,tenantId:'tenant-A',expiresAtMs:Date.now()+100000,history:paged('20')});assert.equal(await pending,false);assert.equal(h.$('source').value,'new identity');assert.match(h.$('history-page').textContent,/机器游标 0/);assert.equal(h.$('save').disabled,false);}finally{h.close();}
});
test('23 legacy DOM missing pager controls is safe; legacy initial response has no navigation',async()=>{
 const h=panel({legacyDOM:true});try{assert.equal(await h.load(),true);assert.equal(await h.panel.navigateHistory('machine','next'),true);}finally{h.close();}
 const l=panel();try{l.hook=(type,fields)=>type==='content.history'?{clientRequestId:fields.clientRequestId,loadToken:randomUUID(),sessionId:sid,tenantId:'tenant-A',expiresAtMs:Date.now()+100000,history:legacy()}:undefined;await l.load();assert.equal(l.$('machine-next').hidden,true);assert.equal(await l.panel.navigateHistory('machine','next'),false);}finally{l.close();}
});
test('24 explicit reload clears old draft before await and resets both cursors without pin',async()=>{
 const h=panel(),entered=deferred(),gate=deferred();try{await h.load();await h.panel.navigateHistory('human','next');h.$('source').value='old draft';h.hook=async(type,fields)=>{if(type==='content.history'){entered.resolve(fields);return gate.promise;}};const pending=h.panel.load(),fields=await entered.promise;assert.equal(h.$('source').value,'');assert.equal(fields.historyVersion,undefined);assert.equal(fields.loadToken,undefined);gate.resolve({clientRequestId:fields.clientRequestId,loadToken:randomUUID(),sessionId:sid,tenantId:'tenant-A',expiresAtMs:Date.now()+100000,history:paged()});assert.equal(await pending,true);assert.equal(h.$('source').value,'人工原文 245');}finally{h.close();}
});
