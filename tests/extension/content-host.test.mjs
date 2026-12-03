/** Sidepanel host + actual content module with strict fake DOM/messages; no browser/service. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createSidepanel} from '../../apps/chrome-extension/src/sidepanel.mjs';
import {createCaptionState} from '../../apps/chrome-extension/src/caption-state.mjs';
import {SessionEventFeed} from '../../packages/session-state/src/event-feed.mjs';

const html=await readFile(new URL('../../apps/chrome-extension/src/sidepanel.html',import.meta.url),'utf8');
const css=await readFile(new URL('../../apps/chrome-extension/src/sidepanel.css',import.meta.url),'utf8');
const source=await readFile(new URL('../../apps/chrome-extension/src/sidepanel.mjs',import.meta.url),'utf8');
const clone=value=>structuredClone(value);
const deferred=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});return {promise,resolve,reject};};
const turn=()=>new Promise(resolve=>setImmediate(resolve));
async function settle(){await turn();await turn();}
class Node {
  constructor(tag,id=''){this.tagName=tag.toUpperCase();this.id=id;this.children=[];this.attributes=new Map();this.listeners=new Map();this.hidden=false;this.disabled=false;this.className='';this._value='';this._text='';this.replacements=0;}
  get innerHTML(){throw new Error('innerHTML is forbidden');}
  set innerHTML(_value){throw new Error('innerHTML is forbidden');}
  set textContent(value){assert.equal(typeof value,'string');this._text=value;this.children=[];}
  get textContent(){return this._text+this.children.map(child=>child.textContent).join('');}
  set value(value){assert.equal(typeof value,'string');this._value=this.tagName==='SELECT'&&!this.children.some(child=>child.value===value)?'':value;}
  get value(){return this._value;}
  append(...nodes){for(const node of nodes){assert.ok(node instanceof Node);if(node.tagName==='#FRAGMENT'){this.append(...node.children);node.children=[];}else this.children.push(node);}}
  replaceChildren(...nodes){this.replacements++;this.children=[];this._text='';this.append(...nodes);if(this.tagName==='SELECT')this._value=this.children[0]?.value||'';}
  setAttribute(name,value){assert.equal(typeof value,'string');this.attributes.set(name,value);}
  getAttribute(name){return this.attributes.get(name)??null;}
  removeAttribute(name){this.attributes.delete(name);}
  addEventListener(type,listener){if(!this.listeners.has(type))this.listeners.set(type,new Set());this.listeners.get(type).add(listener);}
  removeEventListener(type,listener){this.listeners.get(type)?.delete(listener);}
  dispatch(type){const event={type,target:this,preventDefault(){this.defaultPrevented=true;}};for(const listener of this.listeners.get(type)||[])listener(event);return event;}
}
function strictDOM(){
  const nodes=new Map();for(const match of html.matchAll(/<([a-z][a-z0-9-]*)\b[^>]*\bid="([^"]+)"[^>]*>/g)){assert.ok(!nodes.has(match[2]),'unique HTML ids');const node=new Node(match[1],match[2]);node.hidden=/\bhidden(?:\s|>)/.test(match[0]);nodes.set(node.id,node);}
  const document={activeElement:null,hidden:false,getElementById(id){assert.ok(nodes.has(id),'unknown DOM id: '+id);return nodes.get(id);},createElement(tag){assert.ok(['article','small','p','option'].includes(tag),'unexpected generated tag');return new Node(tag);},createDocumentFragment(){return new Node('#fragment');}};
  const scenario=document.getElementById('scenario');for(const value of ['conversation','meeting']){const option=new Node('option');option.value=value;scenario.append(option);}scenario.value='conversation';
  const window={listeners:new Map(),addEventListener(type,fn){assert.equal(type,'pagehide');this.listeners.set(type,fn);},removeEventListener(type){this.listeners.delete(type);}};
  return {document,window,nodes,$:id=>document.getElementById(id)};
}
const baseStatus=()=>({base:'https://captions.example.test',authenticated:true,authGeneration:'auth-A',authExpiresAt:200000,workspace:{id:'ten-A',name:'私人 A 空间',role:'member'},selectedSession:{id:'ses-A',title:'私人 A 会话',state:'idle',completed:false,permissions:{read:true,owner:true,edit:true,export:true,capture:false,control:false}},lastSessionId:null,run:null,selectedTabId:7,sources:[]});
const machine=text=>({id:'seg-A',segment_id:'seg-A',session_id:'ses-A',track_id:'track-A',start_ms:0,end_ms:1200,source_text:text,translated_text:'fixture translated',revision:2,source_revision:1,is_final:true,model_profile_version:'fixture-unused',translation_state:'complete'});
const caption=text=>({id:'ses-A',version:1,permissions:baseStatus().selectedSession.permissions,tracks:[{id:'track-A',source_type:'mic'}],segments:[machine(text)]});
const loaded=(request,expires=200000)=>({clientRequestId:request.clientRequestId,loadToken:'load-token-A-000000000000000',sessionId:'ses-A',tenantId:'ten-A',expiresAtMs:expires,history:{session_id:'ses-A',segment_id:'seg-A',machine:machine('private fixture source'),history:[{...machine('private fixture source'),id:7,operation:'insert',captured_at:'2026-01-01 00:00:00'}],human_edits:[],edit_version:0}});
function harness({state=baseStatus(),snapshot=caption('私人字幕 A'),gum,FeedClass}={}){
  const dom=strictDOM(),calls=[],queues=new Map(),runtimeListeners=new Set(),permissions=[],media=[];let timer,cleared=false,tabQueries=0;
  const control={state:clone(state),snapshot:clone(snapshot),workspaces:[{id:'ten-A',name:'私人 A 空间',role:'member'},{id:'ten-B',name:'团队 B 空间',role:'org_admin'}],sessions:[clone(state.selectedSession),{id:'ses-B',title:'另一个会话',state:'idle',completed:false,permissions:{read:true,capture:true}}].filter(Boolean)};
  const chrome={runtime:{id:'ours',getURL:path=>'chrome-extension://ours/'+path,onMessage:{addListener:fn=>runtimeListeners.add(fn),removeListener:fn=>runtimeListeners.delete(fn)},async sendMessage(value){
    assert.equal(value.channel,'cantonese-captions/v1');assert.equal(value.target,'worker');
    const fields={status:[],snapshot:[],events:['after','limit'],'workspaces.list':[],'workspaces.select':['tenantId'],'sessions.list':[],'sessions.select':['sessionId'],'sessions.create':['title','scenario'],logout:[],login:['email','password'],configure:['base'],'content.history':['clientRequestId','segmentId'],'content.search':['clientRequestId','query','offset'],'content.save':['clientRequestId','loadToken','segmentId','expectedEditVersion','sourceText','translatedText','reason'],'content.cancel':['clientRequestId','loadToken'],'start.tab':['tabId'],'start.mic':[],'stop.all':[]}[value.type];
    assert.ok(fields,'unexpected Chrome message: '+value.type);if(value.type.startsWith('content.'))assert.ok(Object.keys(value).every(key=>['channel','target','type',...fields].includes(key)));else assert.deepEqual(Object.keys(value).sort(),['channel','target','type',...fields].sort());calls.push(clone(value));
    const queued=queues.get(value.type)?.shift();if(queued){const result=await queued(value);return result?.mockReply??{ok:true,data:clone(result)};}
    let data;if(value.type==='status')data=control.state;else if(value.type==='snapshot')data=control.snapshot;
    else if(value.type==='events')data=value.after==='0'?{cursor:'1',resync_required:false,events:[],snapshot:control.snapshot}:{cursor:value.after,resync_required:false,events:[]};
    else if(value.type==='workspaces.list')data={workspaces:control.workspaces,active_tenant_id:control.state.workspace?.id??null};
    else if(value.type==='sessions.list')data={sessions:control.sessions};
    else if(value.type==='workspaces.select'){control.state={...control.state,workspace:control.workspaces.find(row=>row.id===value.tenantId),selectedSession:null,lastSessionId:null,run:null};data=control.state;}
    else if(value.type==='sessions.select'){control.state={...control.state,selectedSession:control.sessions.find(row=>row.id===value.sessionId),lastSessionId:null,run:null};data=control.state;}
    else if(value.type==='sessions.create'){const session={id:'ses-new',title:value.title,scenario:value.scenario,state:'idle',completed:false,permissions:{read:true,capture:true,owner:true}};control.sessions.push(session);control.state={...control.state,selectedSession:session,run:null,lastSessionId:null};data=control.state;}
    else if(value.type==='logout'){control.state={...control.state,authenticated:false,authGeneration:null,workspace:null,selectedSession:null,lastSessionId:null,run:null,sources:[]};data=control.state;}
    else if(value.type==='configure'){control.state={...control.state,base:value.base,authenticated:false,workspace:null,selectedSession:null,run:null};data=control.state;}
    else if(value.type==='login'){control.state={...baseStatus(),authGeneration:'auth-B'};data=control.state;}
    else if(value.type==='stop.all'){control.state={...control.state,run:null,sources:[]};data=control.state;}
    else if(value.type==='content.history')data=loaded(value);else if(value.type==='content.cancel')data={cancelled:true};else data=control.state;return {ok:true,data:clone(data)};
  }},permissions:{request(value){permissions.push(clone(value));return Promise.resolve(true);}},tabs:{query:async value=>{assert.deepEqual(value,{active:true,lastFocusedWindow:true});tabQueries++;return [{id:7}];}}};
  const navigator={mediaDevices:{getUserMedia(value){media.push(clone(value));if(gum)return gum();return Promise.resolve({getTracks:()=>[{stop(){}}]});}}};
  const app=createSidepanel({...dom,chrome,navigator,FeedClass,now:()=>100000,setInterval(fn,ms){assert.equal(ms,1000);timer=fn;return 19;},clearInterval(id){assert.equal(id,19);cleared=true;}});
  return {...dom,app,calls,control,chrome,permissions,media,queue(type,fn){if(!queues.has(type))queues.set(type,[]);queues.get(type).push(fn);},poll:()=>timer(),get cleared(){return cleared;},get tabQueries(){return tabQueries;},runtimeListeners};
}
async function loadContent(h){h.app.contentPanel.select('seg-A');await h.app.contentPanel.load();}

test('actual sidepanel starts no content HTTP and unchanged normal polls preserve human typing',async t=>{
 const h=harness();t.after(()=>h.app.destroy());await h.app.ready;
 assert.ok(h.app.contentPanel);assert.equal(h.calls.some(c=>c.type.startsWith('content.')),false);
 await loadContent(h);assert.match(h.$('content-machine').textContent+h.$('content-machine').value,/private fixture source/);
 h.$('content-source').value='用户未保存的草稿';h.$('content-source').dispatch('input');await h.app.refresh();
 assert.equal(h.$('content-source').value,'用户未保存的草稿');assert.equal(h.calls.filter(c=>c.type==='content.history').length,1);
 assert.equal(h.permissions.length,0);assert.equal(h.media.length,0);
});

test('logout wipes loaded machine/history/draft synchronously and late content cannot restore them',async t=>{
 const h=harness();t.after(()=>h.app.destroy());await h.app.ready;await loadContent(h);
 h.$('content-source').value='private unsaved';const gate=deferred();h.queue('content.history',request=>gate.promise.then(()=>loaded(request)));
 const pending=h.app.contentPanel.load();await turn();h.$('logout').dispatch('click');
 assert.equal(h.$('content-source').value,'');assert.doesNotMatch(h.$('content-machine').textContent+h.$('content-machine').value,/private fixture source/);
 gate.resolve();await pending;await settle();assert.equal(h.$('content-source').value,'');assert.equal(h.$('captions').textContent,'');
});

test('content current401 clears full private sidebar while old-identity rejection cannot clear a later scope',async t=>{
 const h=harness();t.after(()=>h.app.destroy());await h.app.ready;await loadContent(h);
 h.queue('content.save',()=>({mockReply:{ok:false,error:'content_login_required'}}));h.$('content-source').value='changed';h.$('content-source').dispatch('input');await h.app.contentPanel.save();
 assert.equal(h.$('content-source').value,'');assert.equal(h.$('captions').textContent,'');assert.equal(h.$('login-form').hidden,false);
 const next=harness();t.after(()=>next.app.destroy());await next.app.ready;const wait=deferred();next.queue('content.history',()=>wait.promise);
 next.app.contentPanel.select('seg-A');const pending=next.app.contentPanel.load();await turn();
 next.app.render({...baseStatus(),authGeneration:'auth-B'});wait.resolve({mockReply:{ok:false,error:'content_login_required'}});await pending;
 assert.equal(next.$('login-form').hidden,true);assert.equal(next.$('logout').hidden,false);
});

test('fresh caption permissions losing edit clear human draft, losing owner clears all loaded private content',async t=>{
 for(const field of ['edit','owner','read']){
  const h=harness();t.after(()=>h.app.destroy());await h.app.ready;await loadContent(h);h.$('content-source').value='must clear';
  h.control.state.selectedSession.permissions[field]=false;h.control.snapshot.permissions[field]=false;await h.app.refresh();
  assert.equal(h.$('content-source').value,'');assert.doesNotMatch(h.$('content-machine').textContent+h.$('content-machine').value,/private fixture source/);
 }
});

test('global Stop clears content immediately and stale release cannot enable controls for an in-progress successor',async t=>{
 const h=harness();t.after(()=>h.app.destroy());await h.app.ready;await loadContent(h);h.$('content-source').value='private draft';
 const stopped=deferred();h.queue('stop.all',()=>stopped.promise);h.$('stop').dispatch('click');
 assert.equal(h.$('content-source').value,'');assert.equal(h.$('content-load').disabled,true);assert.equal(h.$('logout').disabled,false);
 stopped.resolve({...baseStatus()});await settle();assert.equal(h.$('content-source').value,'');
});

test('same-scope resource denial received after Cancel still wipes retained copyable drafts and history',async t=>{
 const h=harness();t.after(()=>h.app.destroy());await h.app.ready;await loadContent(h);
 h.$('content-source').value='private copyable draft';h.$('content-source').dispatch('input');
 const gate=deferred();h.queue('content.save',()=>gate.promise);const pending=h.app.contentPanel.save();await turn();
 h.app.contentPanel.cancel();assert.equal(h.$('content-source').value,'private copyable draft');
 gate.resolve({mockReply:{ok:false,error:'content_forbidden'}});await pending;
 assert.equal(h.$('content-source').value,'');assert.doesNotMatch(h.$('content-machine').textContent+h.$('content-machine').value,/private fixture source/);assert.equal(h.$('captions').textContent,'');
});

test('late cancel acknowledgement error cannot clear a newly loaded same-scope draft',async t=>{
 const h=harness();t.after(()=>h.app.destroy());await h.app.ready;await loadContent(h);
 const gate=deferred();h.queue('content.cancel',()=>gate.promise);h.app.contentPanel.reset();await turn();
 await loadContent(h);h.$('content-source').value='successor private draft';h.$('content-source').dispatch('input');
 gate.resolve({mockReply:{ok:false,error:'content_expired'}});await settle();
 assert.equal(h.$('content-source').value,'successor private draft');
 assert.match(h.$('content-machine').textContent+h.$('content-machine').value,/private fixture source/);
 assert.equal(h.$('login-form').hidden,true);
});

test('pagehide destroys real content panel, cancels scoped work and removes host listeners without persistence',async()=>{
 const h=harness();await h.app.ready;await loadContent(h);h.$('content-source').value='draft';
 h.window.listeners.get('pagehide')();await settle();assert.equal(h.$('content-source').value,'');assert.equal(h.$('captions').textContent,'');assert.equal(h.runtimeListeners.size,0);assert.equal(h.window.listeners.size,0);
 const count=h.calls.length;await h.app.contentPanel.load();assert.equal(h.calls.length,count);
 const source=await readFile(new URL('../../apps/chrome-extension/src/content-panel.mjs',import.meta.url),'utf8');assert.doesNotMatch(source,/innerHTML|localStorage|sessionStorage|console\.log|chrome\.storage/);
});
