/** Strict in-memory DOM + mocked fetch. No browser, server, devices or service workers. */
import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFile} from 'node:fs/promises';
import * as core from '../../apps/web/src/core.mjs';
import {createApiClient,ApiError} from '../../apps/web/src/api.mjs';
import {ManagementClient} from '../../apps/web/src/management-client.mjs';
import {mountManagementPanel} from '../../apps/web/src/management-panel.mjs';
import {mountTranscriptManager} from '../../apps/web/src/transcript-manager.mjs';
import {mountAccountSecurity} from '../../apps/web/src/account-security.mjs';
import {SessionEventFeed,partialSegments,translationDrafts} from '../../packages/session-state/src/event-feed.mjs';
import {CreationOperation as SharedCreationOperation} from '../../packages/protocol/src/creation-key.mjs';
class CreationOperation extends SharedCreationOperation { constructor(){let index=0;super({randomUUID:()=>String(++index).padStart(32,'x')});} }

class Node {
 constructor(document,tag){this.ownerDocument=document;this.tagName=tag.toUpperCase();this.children=[];this.parentNode=null;this.attributes=new Map();this.events=new Map();this.id='';this.dataset={};this.className='';this._text='';this._value='';this.hidden=false;this.disabled=false;this.checked=false;
 this.classList={add:(...names)=>{for(const name of names)this.classList.toggle(name,true);},contains:name=>this.className.split(' ').includes(name),toggle:(name,on)=>{const names=new Set(this.className.split(' ').filter(Boolean));const value=on??!names.has(name);if(value)names.add(name);else names.delete(name);this.className=[...names].join(' ');return value;}};}
 get textContent(){return this._text+this.children.map(n=>n.textContent).join('');}
 set textContent(value){this.replaceChildren();this._text=String(value);}
 get value(){return this._value;}
 set value(value){this._value=String(value);}
 get firstChild(){return this.children[0]??null;}
 append(...nodes){for(const n of nodes){if(n.tagName==='#FRAGMENT'){this.append(...[...n.children]);continue;}n.remove();n.parentNode=this;this.children.push(n);if(this.tagName==='SELECT'&&this.children.length===1&&!this._value)this._value=n.value;}}
 remove(){if(this.parentNode){const parent=this.parentNode;parent.children=parent.children.filter(n=>n!==this);this.parentNode=null;}}
 replaceChildren(...nodes){for(const n of this.children)n.parentNode=null;this.children=[];this._text='';this.append(...nodes);}
 insertBefore(node,before){if(!before){this.append(node);return;}node.remove();const index=this.children.indexOf(before);assert.ok(index>=0);node.parentNode=this;this.children.splice(index,0,node);}
 setAttribute(name,value){assert.doesNotMatch(name,/^on|^style$/i);this.attributes.set(name,String(value));}
 getAttribute(name){return this.attributes.get(name)??null;}
 removeAttribute(name){this.attributes.delete(name);}
 querySelectorAll(selector){return this.children.flatMap(n=>[n,...n.querySelectorAll('*')]).filter(n=>selector==='*'||(selector.startsWith('.')?n.classList.contains(selector.slice(1)):n.tagName===selector.toUpperCase()));}
 querySelector(selector){return this.querySelectorAll(selector)[0]??null;}
 addEventListener(event,handler){const set=this.events.get(event)??new Set();set.add(handler);this.events.set(event,set);}
 removeEventListener(event,handler){this.events.get(event)?.delete(handler);}
 dispatch(event='click'){if(this.disabled)return;for(const fn of [...this.events.get(event)??[]])fn({target:this,preventDefault(){}});}
 focus(){this.ownerDocument.activeElement=this;}
 click(){this.ownerDocument.downloads.push(this.download);this.dispatch('click');}
 select(){}
 set innerHTML(_){throw new Error('HTML injection forbidden');}
 set outerHTML(_){throw new Error('HTML injection forbidden');}
}
class Document {
 constructor(){this.body=new Node(this,'body');this.downloads=[];this.activeElement=null;}
 createElement(tag){return new Node(this,tag);}
 createDocumentFragment(){return new Node(this,'#fragment');}
 getElementById(id){return [this.body,...this.body.querySelectorAll('*')].find(n=>n.id===id)??null;}
}
const defer=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});return{promise,resolve,reject};};
const flush=async()=>{for(let i=0;i<8;i++)await new Promise(setImmediate);};
const identity={user:{id:'owner',display_name:'Fixture owner',email:'fixture@example.test'},tenant:{id:'tenant-a',name:'Fixture workspace'},csrf:'fixture-csrf'};
const session=id=>({id,owner_id:'owner',tenant_id:'tenant-a',title:'Fixture '+id,state:'idle',completed:false,version:1,tracks:[],segments:[{id:'seg-'+id,segment_id:'seg-'+id,track_id:'track-'+id,start_ms:0,end_ms:200,source_revision:1,revision:2,source_text:'private '+id,translated_text:'translation '+id}],capabilities:{ready:true},permissions:{owner:true,read:true,capture:true,control:true,edit:true,export:true}});
const response=(body,status=200)=>({ok:status<400,status,json:async()=>structuredClone(body),blob:async()=>new Blob(['fixture']),headers:{get:()=>null}});
async function harness({viewer=false,respond}={}){
 const source=await readFile(new URL('../../apps/web/src/app.mjs',import.meta.url),'utf8');
 const html=await readFile(new URL('../../apps/web/src/index.html',import.meta.url),'utf8');
 const document=new Document();
 for(const match of html.matchAll(/<([a-z0-9-]+)[^>]*\bid="([^"]+)"[^>]*>/gi)){const n=document.createElement(match[1]);n.id=match[2];n.hidden=/\bhidden\b/.test(match[0]);document.body.append(n);}
 const timers=new Map(),windowEvents=new Map(),calls=[];let serial=0,micCalls=0,closed=false;
 const defaultResponse=path=>{
  if(path==='/v1/auth/me')return response(identity);
  if(path==='/v1/capabilities')return response({ready:true});
  if(path==='/v1/workspaces')return response({active_tenant_id:'tenant-a',workspaces:[{id:'tenant-a',name:'Fixture workspace',role:'org_admin'},{id:'tenant-b',name:'Fixture B',role:'member'}]});
  if(path==='/v1/sessions')return response({sessions:[session('s1'),session('s2')]});
  if(path==='/v1/invites/redeem')return response({viewer_token:'fixture-viewer',session_id:'s1'});
  if(path==='/v1/sessions/s1'||path==='/v1/sessions/s2')return response(session(path.split('/').at(-1)));
  if(path.includes('/events?')){const id=path.split('/')[3];return response({cursor:'1',resync_required:false,events:[],snapshot:session(id)});}
  if(path.endsWith('/history')){const sid=path.split('/')[3];return response({session_id:sid,segment_id:'seg-'+sid,machine:{...session(sid).segments[0]},history:[],human_edits:[],edit_version:0});}
  if(path==='/v1/auth/logout')return response({ok:true});
  throw new Error('Unexpected fixture URL '+path);
 };
 const fetchImpl=async(path,options)=>{assert.equal(closed,false);calls.push({path,options});return (await respond?.(path,options))??defaultResponse(path);};
 const boundApi=opts=>createApiClient({...opts,fetchImpl});
 const context=vm.createContext({...core,createApiClient:boundApi,ApiError,ManagementClient,mountManagementPanel,mountTranscriptManager,mountAccountSecurity,SessionEventFeed,partialSegments,translationDrafts,CreationOperation,prepareMicrophoneStream:()=>{throw new Error('No audio allowed');},document,
  location:{pathname:viewer?'/view':'/',origin:'http://127.0.0.1:18930',hash:viewer?'#invite=fixture-secret':''},history:{replaceState(){}},
  window:{isSecureContext:true,addEventListener:(event,fn)=>windowEvents.set(event,fn),confirm:()=>true},navigator:{mediaDevices:{getUserMedia(){micCalls++;throw new Error('No microphone allowed');}}},crypto:{randomUUID:()=> 'fixture-instance'},URL,URLSearchParams,Blob,AbortController,TextEncoder,
  setTimeout:(fn,ms)=>{const id=++serial;timers.set(id,{fn,ms});return id;},clearTimeout:id=>timers.delete(id),queueMicrotask});
 const code=source.replace(/^import .*;\r?\n/gm,'');assert.doesNotMatch(code,/^import /m);
 vm.runInContext(code+'\nglobalThis.fixture={state,pollSnapshot,pollEvents,streamEvent,selectSession,expireIdentity,loadSessions,management,applySnapshot,clearSegments,renderSegments};',context,{filename:'app.mjs',timeout:1000});
 await flush();
 const cleanup=()=>{windowEvents.get('pagehide')?.();timers.clear();closed=true;};
 return{document,calls,app:context.fixture,timers,micCalls:()=>micCalls,cleanup,evaluate:code=>vm.runInContext(code,context),byId:id=>document.getElementById(id),async clickAction(action){const n=document.body.querySelectorAll('button').find(x=>x.dataset.action===action);assert.ok(n,action);n.dispatch();await flush();return n;}};
}

const partial=(patch={})=>({session_id:'s1',track_id:'track-s1',segment_id:'live',source_revision:2,revision:2,start_ms:400,end_ms:900,source_text:'粵語原文仲繼續',translated_text:null,is_final:false,...patch});
const draft=(patch={})=>({session_id:'s1',track_id:'track-s1',segment_id:'live',source_revision:2,revision:1,start_ms:400,end_ms:900,source_text:'粵語原文',translated_text:'普通话候选',is_final:false,kind:'translation-draft',source_basis:'observed-prefix',model_profile_version:'online-profile-v1',...patch});
const liveSession=(patch={})=>({...session('s1'),tracks:[{id:'track-s1',source_type:'mic',state:'active'}],partial_segments:[partial()],translation_drafts:[draft()],...patch});

test('Web draft is separate fixed-labeled inert text; current source remains intact and absent server fields remove the candidate',async()=>{
 const input=liveSession({translation_drafts:[draft({translated_text:'<img src=x onerror=fixture>候选'})]});const h=await harness({respond:path=>path==='/v1/sessions/s1'?response(input):undefined});
 try{const live=h.byId('segments').children.find(node=>node.dataset.segmentId==='live');assert.equal(live.querySelector('.segment-source').textContent,'粵語原文仲繼續');assert.equal(live.querySelector('.segment-translation').textContent,'识别中…');
  assert.match(live.querySelector('.segment-translation-draft').textContent,/机器快译草稿·可修订 · 候选依据：观察前缀；非定稿 · <img src=x onerror=fixture>/);assert.equal(live.querySelector('.segment-translation-draft').children.length,0);
  assert.equal(h.app.state.partialSegments[0].translated_text,null);assert.equal(h.app.state.segments.length,1);assert.doesNotMatch(JSON.stringify(h.app.state.segments),/候选|translation-draft/);
  input.translation_drafts[0].translated_text='mutated';assert.doesNotMatch(h.byId('segments').textContent,/mutated/);
  h.app.applySnapshot(liveSession({translation_drafts:[draft({source_basis:'max-wait'})]}));assert.match(h.byId('segments').textContent,/候选依据：最长等待/);
  const oldServer=liveSession();delete oldServer.translation_drafts;h.app.applySnapshot(oldServer);assert.equal(h.app.state.translationDrafts.length,0);assert.doesNotMatch(h.byId('segments').textContent,/候选|机器快译/);assert.match(h.byId('segments').textContent,/粵語原文仲繼續/);
 }finally{h.cleanup();}
});
test('source WSS event order attaches only to current revision, clears before new source, ignores stale candidate and suppresses after final',async()=>{
 const h=await harness({respond:path=>path==='/v1/sessions/s1'?response(liveSession({partial_segments:[],translation_drafts:[]})):undefined});
 try{const candidate=patch=>h.app.streamEvent(draft({type:'translation.partial',...patch})),source=patch=>h.app.streamEvent(partial({type:'asr.partial',...patch}));
  candidate();assert.equal(h.app.state.translationDrafts.length,0);source();candidate();assert.match(h.byId('segments').textContent,/普通话候选/);
  candidate({revision:3,translated_text:'较新候选'});candidate({revision:2,translated_text:'迟到候选'});assert.match(h.byId('segments').textContent,/较新候选/);assert.doesNotMatch(h.byId('segments').textContent,/迟到/);
  source({source_revision:3,revision:3,source_text:'全新原文'});assert.equal(h.app.state.translationDrafts.length,0);assert.doesNotMatch(h.byId('segments').textContent,/候选/);candidate();assert.equal(h.app.state.translationDrafts.length,0);
  candidate({source_revision:3,revision:4,source_text:'全新',translated_text:'新源候选'});assert.match(h.byId('segments').textContent,/新源候选/);
  h.app.streamEvent({...partial({source_revision:3,revision:5,source_text:'全新定稿',translated_text:'最终译文'}),type:'asr.final',is_final:true});assert.equal(h.app.state.partialSegments.length,0);assert.equal(h.app.state.translationDrafts.length,0);assert.doesNotMatch(h.byId('segments').textContent,/机器快译|新源候选/);
  candidate({source_revision:3,revision:99,source_text:'全新'});assert.equal(h.app.state.translationDrafts.length,0);assert.equal(h.app.state.segments.length,2);
 }finally{h.cleanup();}
});
test('snapshot candidate is validated before mutation and a durable final beats the parsed candidate even when mixed in one snapshot',async()=>{
 const h=await harness({respond:path=>path==='/v1/sessions/s1'?response(liveSession()):undefined});
 try{const before=JSON.stringify(h.app.state.segments),session=h.app.state.session;assert.throws(()=>h.app.applySnapshot(liveSession({segments:[],translation_drafts:[draft({cursor:'9'})]})));assert.equal(JSON.stringify(h.app.state.segments),before);assert.equal(h.app.state.session,session);
  h.app.applySnapshot(liveSession({segments:[...session.segments,{...partial({source_text:'原文定稿',translated_text:'完成译文'}),is_final:true}]}));assert.equal(h.app.state.translationDrafts.length,0);assert.equal(h.app.state.partialSegments.length,0);assert.doesNotMatch(h.byId('segments').textContent,/机器快译/);
 }finally{h.cleanup();}
});
test('malformed over-limit and authorization snapshot responses wipe old private Web text instead of retaining a draft',async()=>{
 for(const failure of [()=>response(liveSession({translation_drafts:[draft({translated_text:0})]})),()=>response(liveSession({translation_drafts:Array.from({length:65},()=>draft())})),()=>response({error:{code:'content_unavailable',message:'raw private fixture'}},403)]){
  let bad=false;const h=await harness({respond:path=>path==='/v1/sessions/s1'?(bad?failure():response(liveSession())):undefined});
  try{assert.match(h.byId('segments').textContent,/普通话候选/);bad=true;await h.app.pollSnapshot();assert.equal(h.byId('segments').textContent,'');assert.equal(h.app.state.translationDrafts.length,0);assert.equal(h.app.state.session,null);assert.doesNotMatch(h.byId('notice').textContent,/raw private fixture/);}finally{h.cleanup();}
 }
});
test('clear reset logout and late old-scope metadata cannot restore candidate DOM or drafts',async()=>{
 const wait=defer();let delayed=false;const h=await harness({respond:path=>path==='/v1/sessions/s1'?(delayed?wait.promise:response(liveSession())):undefined});
 try{assert.equal(h.app.state.translationDrafts.length,1);h.app.clearSegments();assert.equal(h.app.state.translationDrafts.length,0);assert.equal(h.byId('segments').textContent,'');h.app.applySnapshot(liveSession());delayed=true;const pending=h.app.pollSnapshot();await flush();h.byId('logout').dispatch();assert.equal(h.app.state.translationDrafts.length,0);assert.equal(h.byId('segments').textContent,'');wait.resolve(response(liveSession()));await pending;assert.equal(h.app.state.translationDrafts.length,0);assert.equal(h.byId('segments').textContent,'');
 }finally{h.cleanup();}
});
test('metadata and initial poll begun before a newer socket source cannot revive older source-bound drafts, but explicit clears still win',async()=>{
 for(const kind of ['metadata','initial-poll']){
  const wait=defer();let delayed=false;
  const h=await harness({respond:path=>path==='/v1/sessions/s1'?(delayed?wait.promise:response(liveSession())):path.includes('/events?')&&delayed?wait.promise:undefined});
  try{
   delayed=true;const pending=kind==='metadata'?h.app.pollSnapshot():h.app.pollEvents();await flush();
   h.app.streamEvent(partial({type:'asr.partial',source_revision:3,revision:3,source_text:'全新原文'}));
   assert.equal(h.app.state.translationDrafts.length,0);assert.doesNotMatch(h.byId('segments').textContent,/普通话候选/);
   wait.resolve(response(kind==='metadata'?liveSession():{cursor:'1',resync_required:false,events:[],snapshot:liveSession()}));await pending;
   assert.equal(h.app.state.partialSegments[0].source_revision,3);assert.match(h.byId('segments').textContent,/全新原文/);assert.equal(h.app.state.translationDrafts.length,0);assert.doesNotMatch(h.byId('segments').textContent,/粵語原文仲繼續|普通话候选/);
   h.app.streamEvent(draft({type:'translation.partial',source_revision:3,revision:4,source_text:'全新',translated_text:'新源候选'}));assert.match(h.byId('segments').textContent,/新源候选/);
   const clear=liveSession();delete clear.translation_drafts;h.app.applySnapshot(clear);assert.equal(h.app.state.translationDrafts.length,0);
   h.app.applySnapshot(liveSession({partial_segments:[],translation_drafts:[]}));assert.equal(h.app.state.partialSegments.length,0);assert.equal(h.app.state.translationDrafts.length,0);
  }finally{h.cleanup();}
 }
});
test('same-source socket draft revisions survive older in-flight metadata candidates only with exact attachment and empty or omitted response clears',async()=>{
 let delayed=null;const h=await harness({respond:path=>path==='/v1/sessions/s1'?(delayed?delayed.promise:response(liveSession())):undefined});
 try{
  delayed=defer();const pending=h.app.pollSnapshot();await flush();
  h.app.streamEvent(draft({type:'translation.partial',revision:4,translated_text:'较新四版候选'}));assert.match(h.byId('segments').textContent,/较新四版候选/);
  delayed.resolve(response(liveSession()));await pending;
  assert.equal(h.app.state.translationDrafts[0].revision,4);assert.match(h.byId('segments').textContent,/较新四版候选/);assert.doesNotMatch(h.byId('segments').textContent,/普通话候选/);
  for(const omitted of [false,true]){
   delayed=defer();const clearing=h.app.pollSnapshot();await flush();
   h.app.streamEvent(draft({type:'translation.partial',revision:5,translated_text:'清除前候选'}));
   const empty=liveSession({translation_drafts:[]});if(omitted)delete empty.translation_drafts;
   delayed.resolve(response(empty));await clearing;assert.equal(h.app.state.translationDrafts.length,0);assert.doesNotMatch(h.byId('segments').textContent,/机器快译|清除前候选/);
  }
  h.app.streamEvent(draft({type:'translation.partial',revision:9,translated_text:'旧时间绑定候选'}));
  h.app.applySnapshot(liveSession({partial_segments:[partial({end_ms:1000})],translation_drafts:[draft({end_ms:1000,translated_text:'正确时间候选'})]}));
  assert.equal(h.app.state.translationDrafts[0].revision,1);assert.equal(h.app.state.translationDrafts[0].end_ms,1000);assert.match(h.byId('segments').textContent,/正确时间候选/);assert.doesNotMatch(h.byId('segments').textContent,/旧时间绑定候选/);
 }finally{h.cleanup();}
});
test('draft display never enters durable human history choices save/export payloads or adds source dependencies',async()=>{
 const h=await harness({respond:path=>path==='/v1/sessions/s1'?response(liveSession()):path.includes('/export?')?response({fixture:'durable only'}):undefined});
 try{assert.match(h.byId('segments').textContent,/普通话候选/);assert.equal(h.app.state.session.segments.length,1);assert.doesNotMatch(h.byId('transcript-segment').textContent,/live|普通话候选/);
  h.byId('transcript-reload').dispatch();await flush();assert.doesNotMatch(h.byId('transcript-machine-history').textContent,/live|普通话候选/);assert.doesNotMatch(h.byId('transcript-human-history').textContent,/live|普通话候选/);
  h.byId('export-format').value='json';h.byId('export-session').dispatch();await flush();const call=h.calls.find(row=>row.path==='/v1/sessions/s1/export?format=json');assert.ok(call);assert.equal(call.options.body,undefined);assert.doesNotMatch(JSON.stringify(h.calls),/translation_drafts|普通话候选/);assert.equal(h.micCalls(),0);
  const source=await readFile(new URL('../../apps/web/src/app.mjs',import.meta.url),'utf8');assert.equal(source.split('\n').filter(line=>line.startsWith('import ')).length,9);assert.doesNotMatch(source,/innerHTML|outerHTML|localStorage|sessionStorage|console\.log/);assert.match(source,/translationDrafts\(\[event\], state\.sessionId, state\.partialSegments, state\.segments/);
 }finally{h.cleanup();}
});
