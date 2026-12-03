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
const baseStatus=()=>({base:'https://captions.example.test',authenticated:true,authGeneration:'auth-A',authExpiresAt:200000,workspace:{id:'ten-A',name:'私人 A 空间',role:'member'},selectedSession:{id:'ses-A',title:'私人 A 会话',state:'idle',completed:false,permissions:{read:true,capture:true,control:false}},lastSessionId:null,run:null,selectedTabId:7,sources:[]});
const caption=text=>({id:'ses-A',tracks:[{id:'track-A',source_type:'mic'}],segments:[{track_id:'track-A',start_ms:1000,source_text:text,translated_text:'服务真实 fixture 译文'}]});
function harness({state=baseStatus(),snapshot=caption('私人字幕 A'),gum,FeedClass}={}){
  const dom=strictDOM(),calls=[],queues=new Map(),runtimeListeners=new Set(),permissions=[],media=[];let timer,cleared=false,tabQueries=0;
  const control={state:clone(state),snapshot:clone(snapshot),workspaces:[{id:'ten-A',name:'私人 A 空间',role:'member'},{id:'ten-B',name:'团队 B 空间',role:'org_admin'}],sessions:[clone(state.selectedSession),{id:'ses-B',title:'另一个会话',state:'idle',completed:false,permissions:{read:true,capture:true}}].filter(Boolean)};
  const chrome={runtime:{id:'ours',getURL:path=>'chrome-extension://ours/'+path,onMessage:{addListener:fn=>runtimeListeners.add(fn),removeListener:fn=>runtimeListeners.delete(fn)},async sendMessage(value){
    assert.equal(value.channel,'cantonese-captions/v1');assert.equal(value.target,'worker');
    const fields={status:[],snapshot:[],events:['after','limit'],'workspaces.list':[],'workspaces.select':['tenantId'],'sessions.list':[],'sessions.select':['sessionId'],'sessions.create':['title','scenario'],logout:[],login:['email','password'],configure:['base'],'start.tab':['tabId'],'start.mic':[],'stop.all':[]}[value.type];
    assert.ok(fields,'unexpected Chrome message: '+value.type);assert.deepEqual(Object.keys(value).sort(),['channel','target','type',...fields].sort());calls.push(clone(value));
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
    else data=control.state;return {ok:true,data:clone(data)};
  }},permissions:{request(value){permissions.push(clone(value));return Promise.resolve(true);}},tabs:{query:async value=>{assert.deepEqual(value,{active:true,lastFocusedWindow:true});tabQueries++;return [{id:7}];}}};
  const navigator={mediaDevices:{getUserMedia(value){media.push(clone(value));if(gum)return gum();return Promise.resolve({getTracks:()=>[{stop(){}}]});}}};
  const app=createSidepanel({...dom,chrome,navigator,FeedClass,now:()=>100000,setInterval(fn,ms){assert.equal(ms,1000);timer=fn;return 19;},clearInterval(id){assert.equal(id,19);cleared=true;}});
  return {...dom,app,calls,control,chrome,permissions,media,queue(type,fn){if(!queues.has(type))queues.set(type,[]);queues.get(type).push(fn);},poll:()=>timer(),get cleared(){return cleared;},get tabQueries(){return tabQueries;},runtimeListeners};
}

test('production event adapter reads cursor pages and scopes late results after logout',async t=>{
 const snapshot={id:'ses-A',version:1,state:'idle',completed:false,tracks:[{id:'track-A',source_type:'mic'}],segments:[{id:'seg-A',segment_id:'seg-A',session_id:'ses-A',track_id:'track-A',revision:1,source_revision:1,start_ms:0,end_ms:200,source_text:'incremental original',translated_text:null}]};
 const h=harness({snapshot,FeedClass:SessionEventFeed});t.after(()=>h.app.destroy());await h.app.ready;
 assert.deepEqual(h.calls.map(c=>c.type),['status','workspaces.list','sessions.list','events']);assert.match(h.$('captions').textContent,/incremental original/);
 h.queue('events',()=>({cursor:'2',resync_required:false,events:[{...snapshot.segments[0],type:'translation.final',cursor:'2',revision:2,translated_text:'incremental translated'}]}));await h.app.refresh();
 assert.match(h.$('captions').textContent,/incremental translated/);assert.equal(h.calls.filter(c=>c.type==='snapshot').length,0);assert.ok(h.calls.some(c=>c.type==='events'&&c.after==='1'&&c.limit===100));
 const wait=deferred();h.queue('events',()=>wait.promise);const refresh=h.app.refresh();await turn();h.$('logout').dispatch('click');wait.resolve({cursor:'3',resync_required:false,events:[{...snapshot.segments[0],type:'translation.final',cursor:'3',revision:3,translated_text:'old private'}]});await refresh;await settle();assert.equal(h.$('captions').textContent,'');
});
test('event authorization errors immediately clear captions and capture controls',async t=>{
 const snapshot={id:'ses-A',version:1,state:'idle',completed:false,tracks:[],segments:[]};const h=harness({snapshot,FeedClass:SessionEventFeed});t.after(()=>h.app.destroy());await h.app.ready;
 h.queue('events',()=>({mockReply:{ok:false,error:'content_unavailable'}}));await h.app.refresh();assert.equal(h.$('captions').textContent,'');assert.equal(h.$('start-mic').disabled,true);
});
test('initial ready loads workspaces/sessions once and renders status roles without a second poll',async t=>{
  const h=harness();t.after(()=>h.app.destroy());await h.app.ready;
  assert.deepEqual(h.calls.map(call=>call.type),['status','workspaces.list','sessions.list','snapshot']);
  assert.equal(h.$('workspace').value,'ten-A');assert.equal(h.$('session').value,'ses-A');assert.match(h.$('workspace-state').textContent,/空间成员/);assert.match(h.$('session-permissions').textContent,/采集者/);assert.match(h.$('selected-session-state').textContent,/待采集/);assert.equal(h.$('start-mic').disabled,false);assert.match(h.$('captions').textContent,/私人字幕 A/);
});
test('workspace select synchronously clears private drafts/options then refreshes same action',async t=>{
  const h=harness();t.after(()=>h.app.destroy());await h.app.ready;h.$('session-title').value='未提交私密名称';h.$('scenario').value='meeting';h.$('workspace').value='ten-B';h.$('workspace').dispatch('change');
  h.$('workspace-form').dispatch('submit');assert.equal(h.$('session-title').value,'');assert.equal(h.$('scenario').value,'conversation');assert.equal(h.$('captions').textContent,'');assert.ok(!h.$('workspace').textContent.includes('私人 A'));assert.equal(h.$('stop').disabled,false);
  await settle();assert.ok(h.calls.some(call=>call.type==='workspaces.select'&&call.tenantId==='ten-B'));assert.equal(h.$('workspace').value,'ten-B');assert.match(h.$('workspace-state').textContent,/团队 B 空间/);assert.equal(h.$('status').textContent,'操作已完成。');assert.equal(h.$('start-mic').disabled,true);
});
test('session select and title/scenario create use exact worker contract and immediate feedback',async t=>{
  const h=harness();t.after(()=>h.app.destroy());await h.app.ready;h.$('session').value='ses-B';h.$('session').dispatch('change');h.$('session-form').dispatch('submit');await settle();
  assert.equal(h.$('session').value,'ses-B');assert.match(h.$('selected-session-state').textContent,/另一个会话/);assert.equal(h.$('status').textContent,'操作已完成。');
  h.$('session-title').value='  临时会议  ';h.$('scenario').value='meeting';h.$('create-session-form').dispatch('submit');assert.equal(h.$('session-title').value,'');await settle();
  assert.deepEqual(h.calls.find(call=>call.type==='sessions.create'),{channel:'cantonese-captions/v1',target:'worker',type:'sessions.create',title:'临时会议',scenario:'meeting'});assert.equal(h.$('session').value,'ses-new');assert.match(h.$('session-permissions').textContent,/所有者/);assert.equal(h.$('status').textContent,'操作已完成。');
});
test('ordinary polls and explicit refresh do not overwrite edited title or pending native workspace choice',async t=>{
  const h=harness();t.after(()=>h.app.destroy());await h.app.ready;const workspace=h.$('workspace'),replacement=workspace.replacements;h.document.activeElement=workspace;workspace.value='ten-B';h.$('session-title').value='正在编辑';h.$('scenario').value='meeting';
  await h.app.refresh();assert.equal(workspace.replacements,replacement);assert.equal(workspace.value,'ten-B');assert.equal(h.$('session-title').value,'正在编辑');
  workspace.dispatch('change');h.document.activeElement=h.$('session-title');workspace.dispatch('blur');h.$('refresh-workspaces').dispatch('click');await settle();
  assert.equal(workspace.value,'ten-B');assert.equal(h.$('session-title').value,'正在编辑');assert.equal(h.$('scenario').value,'meeting');assert.equal(h.calls.filter(call=>call.type==='workspaces.list').length,2);
});
test('read-only, capture false, completed, draining and expired states cannot request media or start',async t=>{
  const h=harness();t.after(()=>h.app.destroy());await h.app.ready;
  for(const patch of [{permissions:{read:true,capture:false}},{completed:true},{state:'completed'},{state:'draining'},{state:'expired'},{expiresAt:99999},{expires_at:99},{permissions:{read:true,control:true}}]){
    const state=baseStatus();state.selectedSession={...state.selectedSession,...patch};h.app.render(state);assert.equal(h.$('start-mic').disabled,true);assert.equal(h.$('start-tab').disabled,true);assert.equal(h.$('stop').disabled,false);h.$('start-mic').dispatch('click');h.$('start-tab').dispatch('click');
  }
  const expired=baseStatus();expired.authExpiresAt=1;h.app.render(expired);h.$('start-mic').dispatch('click');assert.equal(h.media.length,0);assert.equal(h.tabQueries,0);assert.ok(!h.calls.some(call=>call.type.startsWith('start.')));
});
test('read-only/completed session still reads snapshot without capture',async t=>{
  const state=baseStatus();state.selectedSession={...state.selectedSession,completed:true,permissions:{read:true,capture:false}};const h=harness({state});t.after(()=>h.app.destroy());await h.app.ready;assert.match(h.$('captions').textContent,/私人字幕 A/);assert.match(h.$('session-permissions').textContent,/只读查看者/);assert.equal(h.$('start-mic').disabled,true);
});
test('logout immediately empties captions/options and discards late pending snapshot',async t=>{
  const h=harness();t.after(()=>h.app.destroy());await h.app.ready;const pending=deferred(),logout=deferred();h.queue('snapshot',()=>pending.promise);const refresh=h.app.refresh();await turn();h.queue('logout',()=>logout.promise);h.$('session-title').value='私密 draft';h.$('logout').dispatch('click');
  assert.equal(h.$('captions').textContent,'');assert.equal(h.$('session-title').value,'');assert.ok(!h.$('workspace').textContent.includes('私人'));assert.equal(h.$('stop').disabled,false);
  pending.resolve(caption('迟到 private A'));await refresh;assert.equal(h.$('captions').textContent,'');logout.resolve({...baseStatus(),authenticated:false,workspace:null,selectedSession:null,run:null});await settle();assert.equal(h.$('captions').textContent,'');
});
test('scope actions discard old pending list and status replies',async t=>{
  const h=harness();t.after(()=>h.app.destroy());await h.app.ready;const stale=deferred();h.queue('status',()=>stale.promise);const refresh=h.app.refresh();h.$('session').value='ses-B';h.$('session-form').dispatch('submit');await settle();stale.resolve(baseStatus());await refresh;assert.match(h.$('selected-session-state').textContent,/另一个会话/);
  const pending=deferred();h.queue('workspaces.list',()=>pending.promise);h.$('refresh-workspaces').dispatch('click');await turn();h.$('logout').dispatch('click');pending.resolve({workspaces:[{id:'secret',name:'迟到私密空间'}],active_tenant_id:'ten-A'});await settle();assert.ok(!h.$('workspace').textContent.includes('迟到'));assert.equal(h.$('captions').textContent,'');
});
test('global stop stays enabled during microphone prompt and disposes late grant once',async t=>{
  const grant=deferred();let stops=0;const h=harness({gum:()=>grant.promise});t.after(()=>h.app.destroy());await h.app.ready;h.$('start-mic').dispatch('click');assert.equal(h.media.length,1);assert.equal(h.$('stop').disabled,false);h.$('stop').dispatch('click');await settle();grant.resolve({getTracks:()=>[{stop(){stops++;}}]});await settle();assert.equal(stops,1);assert.ok(h.calls.some(call=>call.type==='stop.all'));assert.ok(!h.calls.some(call=>call.type==='start.mic'));
});
test('logout interrupts microphone prompt and late grant cannot write/start in another scope',async t=>{
  const grant=deferred();let stops=0;const h=harness({gum:()=>grant.promise});t.after(()=>h.app.destroy());await h.app.ready;h.$('start-mic').dispatch('click');h.$('logout').dispatch('click');await settle();grant.resolve({getTracks:()=>[{stop(){stops++;}}]});await settle();assert.equal(stops,1);assert.ok(!h.calls.some(call=>call.type==='start.mic'));assert.equal(h.$('captions').textContent,'');assert.equal(h.$('start-mic').disabled,true);
});
test('microphone begins only on explicit gesture and stops temporary grant before worker start',async t=>{
  let stops=0;const h=harness({gum:()=>Promise.resolve({getTracks:()=>[{stop(){stops++;}}]})});t.after(()=>h.app.destroy());await h.app.ready;assert.equal(h.media.length,0);assert.equal(h.permissions.length,0);h.$('start-mic').dispatch('click');assert.equal(h.media.length,1);await settle();assert.equal(stops,1);assert.ok(h.calls.some(call=>call.type==='start.mic'));
});
test('external scope change cancels late microphone grant even without a scope action',async t=>{
  const grant=deferred();let stops=0;const h=harness({gum:()=>grant.promise});t.after(()=>h.app.destroy());await h.app.ready;h.$('start-mic').dispatch('click');h.app.render({...baseStatus(),workspace:{id:'ten-B',name:'B'}});grant.resolve({getTracks:()=>[{stop(){stops++;}}]});await settle();assert.equal(stops,1);assert.ok(!h.calls.some(call=>call.type==='start.mic'));
});
test('safe management link only normalizes saved backend plus slash with no token',async t=>{
  const h=harness();t.after(()=>h.app.destroy());await h.app.ready;assert.equal(h.$('web-management').getAttribute('href'),'https://captions.example.test/');assert.equal(h.$('web-management').getAttribute('rel'),'noopener noreferrer');
  for(const base of ['https://x:secret@captions.example.test','https://captions.example.test?token=private','javascript:alert(1)','http://remote.example.test','https://captions.example.test/admin']){h.app.render({...baseStatus(),base});assert.equal(h.$('web-management').getAttribute('href'),null);assert.equal(h.$('web-management').hidden,true);}
  h.app.render({...baseStatus(),base:'http://localhost:18930/'});assert.equal(h.$('web-management').getAttribute('href'),'http://localhost:18930/');
});
test('new title/scenario validation never submits empty, overlong or unsupported drafts',async t=>{
  const h=harness();t.after(()=>h.app.destroy());await h.app.ready;for(const title of ['   ','x'.repeat(201)]){h.$('session-title').value=title;h.$('create-session-form').dispatch('submit');}h.$('session-title').value='title';h.$('scenario').value='unsupported';h.$('create-session-form').dispatch('submit');await settle();assert.ok(!h.calls.some(call=>call.type==='sessions.create'));
});
test('all scope dimensions clear drafts/options/captions but same-scope polls preserve them',async t=>{
  const h=harness();t.after(()=>h.app.destroy());await h.app.ready;
  for(const patch of [{base:'https://other.example.test'},{authGeneration:'B'},{workspace:{id:'ten-B',name:'B'}},{run:{id:'run-B'}},{selectedSession:{...baseStatus().selectedSession,id:'ses-B'}},{selectedSession:null,lastSessionId:'last-B'}]){
    h.app.render(baseStatus());h.$('session-title').value='private';h.$('scenario').value='meeting';h.$('email').value='private@example.test';h.app.render({...baseStatus(),...patch});assert.equal(h.$('session-title').value,'');assert.equal(h.$('scenario').value,'conversation');assert.equal(h.$('email').value,'');assert.equal(h.$('captions').textContent,'');assert.ok(!h.$('workspace').textContent.includes('私人 A'));
  }
});
test('legacy caption fixtures stay valid and run/selected/LAST precedence scopes tickets',()=>{
  let clears=0;const gate=createCaptionState(()=>clears++),legacy={base:'https://api.test',authenticated:true,authGeneration:'A',run:{id:'run'}};gate.observe(legacy);const ticket=gate.ticket();assert.equal(gate.observe({...legacy}),false);assert.ok(gate.accepts(ticket));gate.observe({...legacy,workspace:{id:'ten-A'}});assert.equal(gate.accepts(ticket),false);
  const current=gate.ticket();gate.observe({...legacy,workspace:{id:'ten-A'},selectedSession:{id:'other'},lastSessionId:'last'});assert.ok(gate.accepts(current));gate.observe({...legacy,workspace:{id:'ten-A'},run:null,selectedSession:{id:'run'}});assert.ok(gate.accepts(current));gate.observe({...legacy,workspace:{id:'ten-A'},run:null,lastSessionId:'last'});assert.equal(gate.accepts(current),false);assert.ok(clears>=3);
});
test('revocation error clears current scope but delayed old rejection cannot clear successor',async t=>{
  const h=harness();t.after(()=>h.app.destroy());await h.app.ready;const pending=deferred();h.queue('snapshot',()=>pending.promise);const old=h.app.refresh();await turn();h.$('session').value='ses-B';h.$('session-form').dispatch('submit');await settle();h.control.snapshot=caption('后继 B 字幕');await h.app.refresh();assert.match(h.$('captions').textContent,/后继 B 字幕/);
  pending.resolve({mockReply:{ok:false,error:'content_unavailable'}});await old;assert.match(h.$('captions').textContent,/后继 B 字幕/);
  h.queue('snapshot',()=>({mockReply:{ok:false,error:'capture_not_allowed'}}));await h.app.refresh();assert.equal(h.$('captions').textContent,'');assert.equal(h.$('start-mic').disabled,true);assert.match(h.$('status').textContent,/没有采集权限/);
});
test('strict DOM renders untrusted captions and option titles as inert text',async t=>{
  const h=harness({snapshot:caption('<img src=x onerror=alert(1)>')});t.after(()=>h.app.destroy());h.control.workspaces[0].name='<script>private</script>';await h.app.ready;assert.match(h.$('captions').textContent,/<img src=x/);assert.match(h.$('workspace').textContent,/<script>private/);assert.ok(h.$('captions').children.every(node=>node.tagName==='ARTICLE'));
});
test('cleanup rejects late responses, removes listeners and clears private state without persistence',async()=>{
  const h=harness();await h.app.ready;const pending=deferred();h.queue('snapshot',()=>pending.promise);const refresh=h.app.refresh();await turn();h.app.destroy();pending.resolve(caption('late'));await refresh;assert.equal(h.cleared,true);assert.equal(h.runtimeListeners.size,0);assert.equal(h.$('captions').textContent,'');assert.ok(!h.window.listeners.has('pagehide'));
});
test('static safety: explicit labels, native selects, 44px focus controls, no HTML/persistence/tab launch',()=>{
  for(const id of ['base','email','password','workspace','session','session-title','scenario'])assert.match(html,new RegExp('<label for="'+id+'"'));
  assert.match(html,/id="web-management"[^>]*target="_blank"[^>]*rel="noopener noreferrer"/);assert.match(css,/input,select,button,\.management-link[^}]*min-height:44px/);assert.match(css,/:focus-visible\{outline:3px/);
  assert.doesNotMatch(source,/innerHTML|localStorage|sessionStorage|chrome\.storage|tabs\.create|window\.open|apps\/web/);assert.doesNotMatch(html,/<script[^>]*>[^<]+<\/script>/);
});
