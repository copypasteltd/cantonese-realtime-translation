import test from 'node:test';
import assert from 'node:assert/strict';
import {randomUUID} from 'node:crypto';
import {readFile} from 'node:fs/promises';
import createContentPanel,{createContentPanel as namedFactory} from '../../apps/chrome-extension/src/content-panel.mjs';

const html=await readFile(new URL('../../apps/chrome-extension/src/sidepanel.html',import.meta.url),'utf8');
const source=await readFile(new URL('../../apps/chrome-extension/src/content-panel.mjs',import.meta.url),'utf8');
const clone=value=>structuredClone(value);
const deferred=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});return {promise,resolve,reject};};
const turn=()=>new Promise(resolve=>setImmediate(resolve));
const err=code=>Object.assign(new Error('<script>private raw error</script>'),{code});
class Node {
  constructor(tag,id=''){this.tagName=tag.toUpperCase();this.id=id;this.children=[];this.listeners=new Map();this._value='';this._text='';this.disabled=false;this.readOnly=false;this.replacements=0;}
  get value(){return this._value;}set value(value){assert.equal(typeof value,'string');this._value=this.tagName==='SELECT'&&!this.children.some(c=>c.value===value)?'':value;}
  get textContent(){return this._text+this.children.map(c=>c.textContent).join('');}set textContent(value){assert.equal(typeof value,'string');this._text=value;this.children=[];}
  get innerHTML(){throw Error('HTML forbidden');}set innerHTML(_){throw Error('HTML forbidden');}
  append(...nodes){this.children.push(...nodes);}replaceChildren(...nodes){this.children=[];this._text='';this.replacements++;this.append(...nodes);if(this.tagName==='SELECT')this._value=this.children[0]?.value??'';}
  addEventListener(type,fn){if(!this.listeners.has(type))this.listeners.set(type,new Set());this.listeners.get(type).add(fn);}
  removeEventListener(type,fn){this.listeners.get(type)?.delete(fn);}
  dispatch(type){for(const fn of this.listeners.get(type)||[])fn({type,target:this,preventDefault(){}});}
}
const machine=(sid='ses-A',seg='seg-A')=>({id:seg,segment_id:seg,session_id:sid,track_id:'track-A',start_ms:0,end_ms:1234,source_text:'机器原文',translated_text:'机器译文',revision:2,source_revision:1,is_final:true,model_profile_version:'fixture-unused',translation_state:'complete'});
const human=(version=1,sid='ses-A',seg='seg-A',patch={})=>({id:version+10,session_id:sid,segment_id:seg,edit_version:version,machine_revision:2,source_revision:1,source_text:'人工原文',translated_text:null,reason:null,...patch});
const history=(sid='ses-A',seg='seg-A')=>({session_id:sid,segment_id:seg,machine:machine(sid,seg),history:[{...machine(sid,seg),id:7,operation:'baseline'}],human_edits:[],edit_version:0});
const searchRow=(i=0,sid='ses-A')=>{const row=machine(sid,'seg-'+i);return {...row,human_edit:null,edit_version:0,human_edit_version:0,effective_source_text:row.source_text,effective_translated_text:row.translated_text,reviewed_source_text:row.source_text,reviewed_translated_text:row.translated_text};};
function harness({scope:initial={},hooks={},crypto={randomUUID},nullScope=false}={}){
  const nodes=new Map();for(const match of html.matchAll(/<([a-z][a-z0-9-]*)\b[^>]*\bid="(content-[^"]+)"[^>]*>/g))nodes.set(match[2],new Node(match[1],match[2]));
  const document={getElementById:id=>nodes.get(id)??null,createElement:tag=>{assert.equal(tag,'option');return new Node(tag);}};
  const timers=new Map(),listeners=new Map();let now=100000,blocked=false,nextTimer=0;
  const window={setTimeout(fn,ms){const id=++nextTimer;timers.set(id,{fn,at:now+ms});return id;},clearTimeout:id=>timers.delete(id),addEventListener(type,fn){if(!listeners.has(type))listeners.set(type,new Set());listeners.get(type).add(fn);},removeEventListener(type,fn){listeners.get(type)?.delete(fn);}};
  const scope=nullScope?{}:{authenticated:true,base:'https://fixture.invalid',authGeneration:'auth-A',uiGeneration:1,tenantId:'ten-A',sessionId:'ses-A',read:true,owner:true,edit:true,idle:true,...initial};
  const calls=[],busy=[];let loadedHistory=history(scope.sessionId, 'seg-A');
  const send=async(type,fields={})=>{
    calls.push({type,...clone(fields)});let value;
    if(type==='content.history'){loadedHistory=history(scope.sessionId,fields.segmentId);value={clientRequestId:fields.clientRequestId,loadToken:'load-'+fields.clientRequestId,sessionId:scope.sessionId,tenantId:scope.tenantId,expiresAtMs:now+100000,history:loadedHistory};}
    if(type==='content.search')value={clientRequestId:fields.clientRequestId,sessionId:scope.sessionId,tenantId:scope.tenantId,page:{session_id:scope.sessionId,q:fields.query,limit:50,offset:fields.offset,segments:[searchRow(fields.offset,scope.sessionId)]}};
    if(type==='content.save')value={clientRequestId:fields.clientRequestId,loadToken:fields.loadToken,sessionId:scope.sessionId,tenantId:scope.tenantId,result:{session_id:scope.sessionId,segment_id:fields.segmentId,edit_version:fields.expectedEditVersion+1,human_edit:human(fields.expectedEditVersion+1,scope.sessionId,fields.segmentId,{source_text:fields.sourceText??null,translated_text:fields.translatedText??null,reason:fields.reason??null})}};
    if(type==='content.cancel')value={cancelled:true};
    if(hooks[type])return hooks[type](clone(value),clone(fields));return clone(value);
  };
  const panel=createContentPanel({document,window,send,getScope:()=>scope,isBlocked:()=>blocked,onBusyChange:value=>busy.push(value),clock:()=>now,crypto});
  return {panel,scope,calls,busy,nodes,window,document,timers,listeners,$:name=>nodes.get('content-'+name),hooks,set blocked(value){blocked=value;panel.update();},advance(ms){now+=ms;for(const [id,timer] of [...timers])if(timer.at<=now){timers.delete(id);timer.fn();}},allText(){return [...nodes.values()].map(n=>n.value+n.textContent).join('\n');}};
}
const contentCalls=h=>h.calls.filter(c=>c.type!=='content.cancel');
const load=h=>h.panel.load('seg-A');

test('standalone named/default factory mounts null scope and missing legacy controls without activity',async()=>{
  assert.equal(namedFactory,createContentPanel);const h=harness({nullScope:true});assert.equal(contentCalls(h).length,0);h.panel.update();assert.equal(h.$('load').disabled,true);h.panel.destroy();
  const absent=createContentPanel({document:{getElementById:()=>null}});assert.equal(await absent.load(),false);assert.equal(await absent.save(),false);assert.equal(absent.busy,false);absent.reset();absent.destroy();
});
test('known-false owner/read and non-idle block all reads; edit false is read-only and no capture/provider gate',async()=>{
  for(const patch of [{authenticated:false},{read:false},{owner:false},{owner:'true'},{idle:false}]){const h=harness({scope:patch});assert.equal(await load(h),false);assert.equal(await h.panel.search('甲'),false);assert.equal(contentCalls(h).length,0);h.panel.destroy();}
  const h=harness({scope:{edit:false,capture:false,control:false,completed:true}});assert.equal(await load(h),true);assert.equal(h.$('source').readOnly,true);assert.equal(await h.panel.save(),false);h.panel.destroy();
});
test('selection requires exact safe ASCII and explicit load; unavailable nonce sends nothing',async()=>{
  const h=harness();for(const seg of ['','seg\n','段','a'.repeat(129),'<img>'])assert.equal(h.panel.select(seg),false);assert.equal(h.panel.select('seg-A'),true);h.panel.update();assert.equal(h.calls.length,0);assert.equal(await h.panel.load(),true);assert.deepEqual(Object.keys(contentCalls(h)[0]).sort(),['clientRequestId','segmentId','type']);h.panel.destroy();
  for(const nonce of ['short','a'.repeat(16)+'\n']){const bad=harness({crypto:{randomUUID:()=>nonce}});assert.equal(await load(bad),false);assert.equal(bad.calls.length,0);bad.panel.destroy();}
});
test('history atomically publishes three inert read-only collections and discards unknown metadata',async()=>{
  const xss='<img src=x onerror=alert(1)>';const h=harness({hooks:{'content.history':value=>({...value,raw_token:'NEVER_SHOW',history:{...value.history,unknown:'NEVER_SHOW',machine:{...value.history.machine,source_text:xss,path:'NEVER_SHOW'},human_edits:[human()],edit_version:1}})}});
  assert.equal(await load(h),true);assert.match(h.$('machine').value,/<img/);assert.equal(h.$('source').value,'人工原文');assert.equal(h.$('translation').value,'机器译文');assert.match(h.$('history').value,/记录 7/);assert.match(h.$('human').value,/人工记录 · 版本 1/);assert.doesNotMatch(h.allText(),/NEVER_SHOW/);for(const name of ['machine','history','human'])assert.equal(h.$(name).readOnly,true);h.panel.destroy();
});
test('every malformed envelope/expiry rejects before any private text is published',async()=>{
  for(const patch of [{clientRequestId:'wrong'},{sessionId:'other'},{tenantId:'other'},{loadToken:'short'},{loadToken:'a'.repeat(16)+'\n'},{expiresAtMs:100000},{expiresAtMs:400001},{expiresAtMs:Infinity}]){const h=harness({hooks:{'content.history':value=>({...value,...patch})}});assert.equal(await load(h),false);assert.equal(h.$('machine').value,'');assert.equal(h.$('source').value,'');h.panel.destroy();}
});
test('oversized collections or numeric current/string historical IDs fail closed, not silently truncate',async()=>{
  for(const change of [v=>({...v,history:Array.from({length:201},(_,i)=>({...v.history[0],id:i+1}))}),v=>({...v,human_edits:Array.from({length:201},(_,i)=>human(i+1)),edit_version:201}),v=>({...v,machine:{...v.machine,id:7}}),v=>({...v,history:[{...v.history[0],id:'seg-A'}]})]){const h=harness({hooks:{'content.history':value=>({...value,history:change(value.history)})}});assert.equal(await load(h),false);assert.equal(h.$('machine').value,'');assert.equal(h.$('human').value,'');h.panel.destroy();}
});
test('latest cumulative human row null falls back to machine without resurrecting earlier overrides',async()=>{
  const h=harness({hooks:{'content.history':value=>({...value,history:{...value.history,human_edits:[human(1),human(2,'ses-A','seg-A',{source_text:null,translated_text:'人工译文'})],edit_version:2}})}});assert.equal(await load(h),true);assert.equal(h.$('source').value,'机器原文');assert.equal(h.$('translation').value,'人工译文');assert.equal(await h.panel.save(),false);assert.equal(h.calls.filter(c=>c.type==='content.save').length,0);h.panel.destroy();
});
test('unchanged metadata polls preserve draft, baseline, receipt and open native choice',async()=>{
  const h=harness();await load(h);h.$('source').value='正在输入';const before=h.$('choice').replacements;for(let i=0;i<3;i++)h.panel.update();assert.equal(h.$('source').value,'正在输入');assert.equal(h.$('choice').replacements,before);assert.equal(h.$('save').disabled,false);assert.equal(contentCalls(h).length,1);h.panel.destroy();
});
test('each identity dimension and owner/read/edit loss synchronously wipes all private bytes',async()=>{
  for(const patch of [{base:'https://other.invalid'},{authenticated:false},{authGeneration:'auth-B'},{uiGeneration:2},{tenantId:'ten-B'},{sessionId:'ses-B'},{read:false},{owner:false},{edit:false},{idle:false}]){const h=harness();await load(h);h.$('source').value='private';Object.assign(h.scope,patch);h.panel.update();for(const name of ['source','translation','machine','history','human','results'])assert.equal(h.$(name).value,'',JSON.stringify(patch));assert.equal(h.$('save').disabled,true);h.panel.destroy();}
});
test('load TTL uses local finite deadline and timer clears receipt and drafts without polling',async()=>{
  const h=harness();await load(h);h.$('source').value='private';h.advance(99999);assert.equal(h.$('source').value,'private');h.advance(1);assert.equal(h.$('source').value,'');assert.equal(h.$('machine').value,'');assert.equal(await h.panel.save(),false);h.panel.destroy();assert.equal(h.timers.size,0);
});
test('durable choices exclude ephemeral drafts, unsafe IDs and wrong-session records, with no hidden fetch',async()=>{
  const h=harness();h.panel.update({id:'ses-A',segments:[machine(),{...machine('ses-A','partial'),is_final:false},{...machine('ses-A','translation-draft'),is_final:false},{...machine('ses-B','wrong')},{...machine('ses-A','bad\n')}]});assert.deepEqual(h.$('choice').children.map(n=>n.value),['','seg-A']);h.$('choice').value='seg-A';h.$('choice').dispatch('change');assert.equal(h.$('segment').value,'seg-A');assert.equal(h.calls.length,0);assert.equal(h.panel.select(),true);assert.equal(await h.panel.load(),true);h.panel.destroy();
});
test('literal Unicode search replaces 50-row pages and page selection never implicitly fetches',async()=>{
  const query='甲%_.*😀';const h=harness({hooks:{'content.search':value=>({...value,page:{...value.page,segments:Array.from({length:value.page.offset?1:50},(_,i)=>searchRow(i+value.page.offset))}})}});
  assert.equal(await h.panel.search(query),true);assert.equal(h.$('choice').children.length,51);assert.equal(h.$('next').disabled,false);h.$('choice').value='seg-0';h.$('choice').dispatch('change');assert.equal(h.calls.length,1);assert.equal(await h.panel.search(query,50),true);assert.equal(h.$('choice').children.length,2);assert.doesNotMatch(h.$('results').value,/段 seg-0 /);assert.match(h.$('status').textContent,/不表示完整总数/);assert.equal(h.$('next').disabled,true);assert.equal(h.$('prev').disabled,false);assert.equal(contentCalls(h)[0].query,query);h.panel.destroy();
});
test('Unicode query limits reject lone surrogates and invalid offsets before sending; no code-unit truncation',async()=>{
  const h=harness();for(const [q,o] of [['',0],['😀'.repeat(501),0],['\uD800',0],['甲',-1],['甲',1.2],['甲',1000001]])assert.equal(await h.panel.search(q,o),false);assert.equal(h.calls.length,0);assert.equal(await h.panel.search('😀'.repeat(500),1000000),true);assert.equal(Array.from(contentCalls(h)[0].query).length,500);h.panel.destroy();
});
test('malformed or 51-row search page publishes neither text nor choices',async()=>{
  for(const change of [page=>({...page,segments:Array.from({length:51},(_,i)=>searchRow(i))}),page=>({...page,q:'other'}),page=>({...page,offset:50}),page=>({...page,segments:[{...searchRow(),effective_source_text:'unexpected'}]})]){const h=harness({hooks:{'content.search':value=>({...value,page:change(value.page)})}});assert.equal(await h.panel.search('甲'),false);assert.equal(h.$('results').value,'');assert.equal(h.$('choice').children.length,1);h.panel.destroy();}
});
test('changing query/selection clears receipt and draft without implicit HTTP or auto-save',async()=>{
  const h=harness();await load(h);h.$('source').value='typing';h.$('query').value='另一个字面词';h.$('query').dispatch('input');assert.equal(h.$('source').value,'');assert.equal(h.$('machine').value,'');assert.equal(contentCalls(h).length,1);assert.equal(await h.panel.save(),false);await load(h);h.$('segment').value='seg-B';h.$('segment').dispatch('input');assert.equal(h.$('source').value,'');assert.equal(h.$('segment').value,'seg-B');assert.equal(contentCalls(h).length,2);h.panel.destroy();
});
test('save emits changed-only camel fields and CAS integer; verified success keeps machine immutable and needs reload',async()=>{
  const h=harness();await load(h);const before=h.$('machine').value;h.$('translation').value='人工新译';assert.equal(await h.panel.save(),true);const sent=h.calls.find(c=>c.type==='content.save');assert.deepEqual(Object.keys(sent).sort(),['clientRequestId','expectedEditVersion','loadToken','segmentId','translatedText','type']);assert.equal(sent.expectedEditVersion,0);assert.equal(sent.translatedText,'人工新译');assert.equal(h.$('machine').value,before);assert.equal(h.$('translation').value,'人工新译');assert.match(h.$('version').textContent,/已确认人工版本 1/);assert.equal(h.$('source').readOnly,true);assert.equal(await h.panel.save(),false);assert.equal(h.calls.filter(c=>c.type==='content.save').length,1);h.panel.destroy();
});
test('unchanged/whitespace/control/oversize drafts and whitespace reason cause no POST and retain editable receipt',async()=>{
  for(const [draft,reason] of [['机器原文',''],['  \n\t',''],['\u200b\u2060',''],['bad\u0000',''],['😀'.repeat(20001),''],['changed','   '],['changed','r'.repeat(1001)]]){const h=harness();await load(h);h.$('source').value=draft;h.$('reason').value=reason;assert.equal(await h.panel.save(),false);assert.equal(h.calls.filter(c=>c.type==='content.save').length,0);assert.equal(h.$('source').value,draft);assert.equal(h.$('source').readOnly,false);h.panel.destroy();}
});
test('actual UTF-8 JSON wire budget rejects valid scalar drafts locally without requiring reload',async()=>{
  const h=harness();await load(h);h.$('source').value='😀'.repeat(17000);assert.equal(await h.panel.save(),false);assert.equal(h.calls.filter(c=>c.type==='content.save').length,0);assert.equal(h.$('source').readOnly,false);h.$('source').value='合法的小改动';assert.equal(await h.panel.save(),true);assert.equal(h.calls.filter(c=>c.type==='content.save').length,1);h.panel.destroy();
});
test('409 preserves copyable draft and exact baseline, forbids auto-GET/retry until explicit reload',async()=>{
  const h=harness({hooks:{'content.save':()=>{throw err('content_conflict');}}});await load(h);const baseline=h.$('machine').value;h.$('source').value='保留我的草稿';assert.equal(await h.panel.save(),false);assert.equal(h.$('source').value,'保留我的草稿');assert.equal(h.$('source').disabled,false);assert.equal(h.$('machine').value,baseline);assert.match(h.$('status').textContent,/冲突/);assert.equal(await h.panel.save(),false);assert.equal(contentCalls(h).length,2);assert.equal(await h.panel.load(),true);assert.equal(h.$('source').value,'机器原文');h.panel.destroy();
});
test('ambiguous network/malformed/scope result save blocks resubmit and does not leak raw error',async()=>{
  for(const hook of [()=>{throw Error('private-network-body');},v=>({...v,result:{...v.result,edit_version:7}}),v=>({...v,loadToken:'wrong'}),v=>({...v,result:{...v.result,human_edit:{...v.result.human_edit,segment_id:'other'}}})]){const h=harness({hooks:{'content.save':hook}});await load(h);h.$('source').value='copy me';assert.equal(await h.panel.save(),false);assert.equal(h.$('source').value,'copy me');assert.equal(h.$('save').disabled,true);assert.equal(await h.panel.save(),false);assert.equal(contentCalls(h).length,2);assert.doesNotMatch(h.allText(),/private-network-body|private raw error/);h.panel.destroy();}
});
test('cancel/late token or failures cannot publish stale content or release successor busy owner',async()=>{
  const a=deferred(),b=deferred();let count=0;const h=harness({hooks:{'content.history':(value)=>{count++;return count===1?a.promise.then(()=>value):b.promise.then(()=>value);}}});
  const old=load(h);assert.equal(h.panel.busy,true);h.panel.cancel();const next=load(h);assert.equal(h.panel.busy,true);a.resolve();assert.equal(await old,false);assert.equal(h.panel.busy,true);assert.equal(h.$('machine').value,'');const first=contentCalls(h)[0],second=contentCalls(h)[1];assert.ok(h.calls.some(c=>c.type==='content.cancel'&&c.clientRequestId===first.clientRequestId&&c.loadToken==='load-'+first.clientRequestId));assert.ok(!h.calls.some(c=>c.type==='content.cancel'&&c.clientRequestId===second.clientRequestId));b.resolve();assert.equal(await next,true);assert.deepEqual(h.busy,[true,false,true,false]);h.panel.destroy();
});
test('pending save locks drafts; auth denial clears bytes, pagehide destroys, HTML uses labelled native controls only',async()=>{
  const gate=deferred(),h=harness({hooks:{'content.save':()=>gate.promise}});await load(h);h.$('source').value='pending';const saving=h.panel.save();assert.equal(h.$('source').readOnly,true);assert.equal(h.$('clear').disabled,false);assert.equal(h.$('cancel').disabled,false);gate.reject(err('content_forbidden'));assert.equal(await saving,false);assert.equal(h.$('source').value,'');for(const fn of [...h.listeners.get('pagehide')])fn();assert.equal(h.listeners.get('pagehide').size,0);assert.equal(h.timers.size,0);assert.equal(await load(h),false);
  const section=html.slice(html.indexOf('<section id="content-panel"'),html.indexOf('<section aria-labelledby="source-title"'));for(const name of ['machine','history','human','source','translation','reason','query','segment','choice','results'])assert.match(section,new RegExp('for="content-'+name+'"'));assert.doesNotMatch(section,/maxlength=|innerHTML|contenteditable/);assert.match(section,/重新加载（丢弃草稿）/);assert.match(section,/autocomplete="off" autocorrect="off"/);assert.doesNotMatch(source,/innerHTML|fetch\(|localStorage|sessionStorage|clipboard|console\.|chrome\./);
});
