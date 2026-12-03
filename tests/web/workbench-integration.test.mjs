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
import {SessionEventFeed,partialSegments} from '../../packages/session-state/src/event-feed.mjs';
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
  if(path.includes('/history?')){const sid=path.split('/')[3];return response({session_id:sid,segment_id:'seg-'+sid,machine:{...session(sid).segments[0]},history:[],human_edits:[],edit_version:0});}
  if(path==='/v1/auth/logout')return response({ok:true});
  throw new Error('Unexpected fixture URL '+path);
 };
 const fetchImpl=async(path,options)=>{assert.equal(closed,false);calls.push({path,options});return (await respond?.(path,options))??defaultResponse(path);};
 const boundApi=opts=>createApiClient({...opts,fetchImpl});
 const context=vm.createContext({...core,createApiClient:boundApi,ApiError,ManagementClient,mountManagementPanel,mountTranscriptManager,mountAccountSecurity,SessionEventFeed,partialSegments,CreationOperation,prepareMicrophoneStream:()=>{throw new Error('No audio allowed');},document,
  location:{pathname:viewer?'/view':'/',origin:'http://127.0.0.1:18930',hash:viewer?'#invite=fixture-secret':''},history:{replaceState(){}},
  window:{isSecureContext:true,addEventListener:(event,fn)=>windowEvents.set(event,fn),confirm:()=>true},navigator:{mediaDevices:{getUserMedia(){micCalls++;throw new Error('No microphone allowed');}}},crypto:{randomUUID:()=> 'fixture-instance'},URL,URLSearchParams,Blob,AbortController,TextEncoder,
  setTimeout:(fn,ms)=>{const id=++serial;timers.set(id,{fn,ms});return id;},clearTimeout:id=>timers.delete(id),queueMicrotask});
 const code=source.replace(/^import .*;\r?\n/gm,'');assert.doesNotMatch(code,/^import /m);
 vm.runInContext(code+'\nglobalThis.fixture={state,pollSnapshot,pollEvents,streamEvent,selectSession,expireIdentity,loadSessions,management};',context,{filename:'app.mjs',timeout:1000});
 await flush();
 const cleanup=()=>{windowEvents.get('pagehide')?.();timers.clear();closed=true;};
 return{document,calls,app:context.fixture,timers,micCalls:()=>micCalls,cleanup,evaluate:code=>vm.runInContext(code,context),byId:id=>document.getElementById(id),async clickAction(action){const n=document.body.querySelectorAll('button').find(x=>x.dataset.action===action);assert.ok(n,action);n.dispatch();await flush();return n;}};
}

function fillSecurity(h,kind='password') {
 const base='account-security-'+kind;
 h.byId(base+'-current-password').value='fixture-current-password';
 if(kind==='password'){h.byId(base+'-new-password').value='fixture-new-password-123';h.byId(base+'-confirm-password').value='fixture-new-password-123';}
 h.byId(base+'-confirm').checked=true;
 return h.byId(base+'-submit').parentNode.parentNode;
}
test('account password success locks sibling actions then clears identity captions and all password controls',async()=>{
 const wait=defer();const h=await harness({respond:p=>p==='/v1/auth/password'?wait.promise:undefined});
 try{const current=h.byId('account-security-password-current-password'),next=h.byId('account-security-password-new-password');fillSecurity(h).dispatch('submit');await flush();assert.equal(h.app.state.securityBusy,true);assert.equal(h.byId('start-mic').disabled,true);assert.equal(h.byId('create-session').disabled,true);assert.equal(h.byId('logout').disabled,false);
 const posted=h.calls.find(c=>c.path==='/v1/auth/password');assert.equal(posted.options.headers['X-CSRF-Token'],'fixture-csrf');assert.deepEqual(JSON.parse(posted.options.body),{current_password:'fixture-current-password',new_password:'fixture-new-password-123'});
 wait.resolve(response({ok:true,requires_login:true,revoked_credentials:2,revoked_viewing_invites:1}));await flush();assert.equal(h.app.state.user,null);assert.equal(h.app.state.securityBusy,false);assert.equal(h.byId('segments').textContent,'');assert.equal(current.value,'');assert.equal(next.value,'');assert.equal(h.byId('account-security').hidden,true);assert.match(h.byId('notice').textContent,/全部登录/);}finally{h.cleanup();}
});
test('wrong current password is inline only and preserves account and machine captions',async()=>{
 const h=await harness({respond:p=>p==='/v1/auth/revoke-all'?response({error:{code:'invalid_current_password',message:'fixture ENGLISH should not leak'}},403):undefined});
 try{const field=h.byId('account-security-revokeall-current-password');fillSecurity(h,'revokeall').dispatch('submit');await flush();assert.equal(h.app.state.user.id,'owner');assert.match(h.byId('segments').textContent,/private s1/);assert.match(h.byId('account-security-revokeall-status').textContent,/当前密码不正确/);assert.equal(field.value,'');assert.equal(h.app.state.securityBusy,false);assert.equal(h.byId('start-mic').disabled,false);}finally{h.cleanup();}
});
test('old security completion and release cannot clear a later login or unlock its active action',async()=>{
 const wait=defer();const h=await harness({respond:p=>p==='/v1/auth/revoke-all'?wait.promise:undefined});
 try{const current=h.byId('account-security-revokeall-current-password');fillSecurity(h,'revokeall').dispatch('submit');await flush();h.byId('logout').dispatch();h.evaluate("state.user={id:'successor'};state.tenant={id:'successor-tenant'};state.securityBusy=true;state.securityTicket={};management.securityBusy=true;");wait.resolve(response({ok:true,requires_login:true,revoked_credentials:1,revoked_viewing_invites:0}));await flush();assert.equal(h.app.state.user.id,'successor');assert.equal(h.app.state.securityBusy,true);assert.equal(current.value,'');}finally{h.cleanup();}
});
test('uncertain session creation reuses fixed key and payload only until validated success',async()=>{
 const recorded=[];let attempts=0;const h=await harness({respond:(path,options)=>{
  if(path==='/v1/sessions'&&options.method==='POST'){recorded.push({key:options.headers['Idempotency-Key'],body:options.body});if(++attempts===1)throw new TypeError('fixture lost response');return response({session:session('s1')});}
 }});
 try{h.byId('session-title').value='unique fixture create';h.byId('session-scenario').value='conversation';h.byId('create-session-form').dispatch('submit');await flush();assert.equal(recorded.length,1);assert.equal(h.byId('session-title').value,'unique fixture create');
 h.byId('create-session-form').dispatch('submit');await flush();assert.equal(recorded.length,2);assert.equal(recorded[0].key,recorded[1].key);assert.equal(recorded[0].body,recorded[1].body);assert.equal(h.byId('session-title').value,'');
 h.byId('session-title').value='unique fixture create';h.byId('create-session-form').dispatch('submit');await flush();assert.equal(recorded.length,3);assert.notEqual(recorded[2].key,recorded[1].key);
 }finally{h.cleanup();}
});
test('scheduled event polling uses cursor pages rather than repeated full session reads',async()=>{
 let round=0;const h=await harness({respond:p=>p.includes('/events?')?response(round++===0?{cursor:'7',resync_required:false,events:[],snapshot:session('s1')}:{cursor:'8',resync_required:false,events:[{...session('s1').segments[0],session_id:'s1',type:'translation.final',cursor:'8',revision:3,source_revision:1,translated_text:'incremental fixture'}]}):undefined});
 try{const full=h.calls.filter(c=>c.path==='/v1/sessions/s1').length;await h.evaluate('pollEvents()');await h.evaluate('pollEvents()');assert.equal(h.calls.filter(c=>c.path==='/v1/sessions/s1').length,full);assert.ok(h.calls.some(c=>c.path.endsWith('/events?after=7&limit=100')));assert.match(h.byId('segments').textContent,/incremental fixture/);}finally{h.cleanup();}
});
test('event request revocation clears both viewer columns without another full snapshot',async()=>{
 const h=await harness({viewer:true,respond:p=>p.includes('/events?')?response({error:{code:'invite_invalid',message:'invite_invalid'}},401):undefined});
 try{await h.evaluate('pollEvents()');assert.equal(h.app.state.sessionId,'');assert.equal(h.app.state.viewerToken,'');assert.equal(h.byId('segments').textContent,'');}finally{h.cleanup();}
});
test('session creation title drafts are erased on logout and before workspace selection',async()=>{
 const wait=defer();const h=await harness({respond:p=>p==='/v1/workspaces/tenant-b/select'?wait.promise:undefined});
 try{h.byId('session-title').value='private title from prior workspace';await h.clickAction('workspace-refresh');h.byId('management-workspace').value='tenant-b';h.byId('management-workspace').dispatch('change');await h.clickAction('workspace-select');assert.equal(h.byId('session-title').value,'');h.byId('session-title').value='private title from prior account';h.byId('logout').dispatch();assert.equal(h.byId('session-title').value,'');wait.resolve(response({...identity,tenant:{id:'tenant-b',name:'Old response'}}));await flush();assert.equal(h.byId('session-title').value,'');}finally{h.cleanup();}
});
test('background owner loading does not override a user session choice or human draft',async()=>{
 const ready=defer();let hold=false;const h=await harness({respond:p=>hold&&p==='/v1/capabilities'?ready.promise:undefined});
 try{hold=true;const loading=h.evaluate('loadOwnerData()');await flush();await h.app.selectSession('s2');h.byId('transcript-reload').dispatch();await flush();h.byId('transcript-edit-source').value='private unsaved user choice';h.byId('transcript-edit-source').dispatch('input');ready.resolve(response({ready:true}));await loading;await flush();assert.equal(h.app.state.sessionId,'s2');assert.equal(h.byId('transcript-edit-source').value,'private unsaved user choice');}finally{h.cleanup();}
});
test('a timed-out switch reconciles the server selected workspace before requesting its sessions',async()=>{
 let committed=false,sessionReadAfterScope=false,h;
 h=await harness({respond:p=>{
  if(p==='/v1/workspaces/tenant-b/select'){committed=true;throw new TypeError('fixture lost response');}
  if(committed&&p==='/v1/workspaces')return response({active_tenant_id:'tenant-b',workspaces:[{id:'tenant-b',name:'Server B',role:'member'}]});
  if(committed&&p==='/v1/sessions'){sessionReadAfterScope=h.app.state.tenant.id==='tenant-b';return response({sessions:[]});}
 }});
 try{await h.clickAction('workspace-refresh');h.byId('management-workspace').value='tenant-b';h.byId('management-workspace').dispatch('change');await h.clickAction('workspace-select');await flush();assert.equal(h.app.state.tenant.id,'tenant-b');assert.equal(h.app.state.workspaceRole,'member');assert.equal(sessionReadAfterScope,true);assert.equal(h.byId('segments').textContent,'');}finally{h.cleanup();}
});
test('overlapping snapshots cannot restore an older permission set or session version',async()=>{
 const old=defer(),newer=defer();let hold=false,count=0;const h=await harness({respond:p=>hold&&p==='/v1/sessions/s1'?(++count===1?old.promise:newer.promise):undefined});
 try{hold=true;const p1=h.app.pollSnapshot(),p2=h.app.pollSnapshot();newer.resolve(response({...session('s1'),version:10,permissions:{owner:true,read:true,capture:false}}));await p2;assert.equal(h.byId('start-mic').disabled,true);old.resolve(response({...session('s1'),version:2}));await p1;assert.equal(h.app.state.session.version,10);assert.equal(h.byId('start-mic').disabled,true);}finally{h.cleanup();}
});
test('late legacy export cannot download private content after logout',async()=>{
 const wait=defer();const h=await harness({respond:p=>p==='/v1/sessions/s1/export?format=txt'?wait.promise:undefined});
 try{h.byId('export-format').value='txt';h.byId('export-session').dispatch();await flush();h.byId('logout').dispatch();wait.resolve(response({}));await flush();assert.deepEqual(h.document.downloads,[]);assert.equal(h.app.state.user,null);}finally{h.cleanup();}
});
test('old workspace release cannot unlock or populate a later account/switch',async()=>{
 const wait=defer();const h=await harness({respond:p=>p==='/v1/workspaces/tenant-b/select'?wait.promise:undefined});
 try{await h.clickAction('workspace-refresh');h.byId('management-workspace').value='tenant-b';h.byId('management-workspace').dispatch('change');await h.clickAction('workspace-select');h.byId('logout').dispatch();h.evaluate("state.user={id:'new-account'};state.tenant={id:'new-tenant'};state.workspaceSwitching=true;state.workspaceTicket={};management.switching=true;");wait.resolve(response({...identity,tenant:{id:'tenant-b',name:'Old scope'}}));await flush();assert.equal(h.app.state.user.id,'new-account');assert.equal(h.app.state.tenant.id,'new-tenant');assert.equal(h.app.state.workspaceSwitching,true);}finally{h.cleanup();}
});
test('history details are explicit and no normal poll overwrites a loaded human draft',async()=>{
 const h=await harness();try{assert.equal(h.calls.some(c=>c.path.includes('/history?')),false);h.byId('transcript-reload').dispatch();await flush();const field=h.byId('transcript-edit-source');assert.ok(field);field.value='unsaved human fixture';field.dispatch('input');await h.app.pollSnapshot();assert.equal(h.byId('transcript-edit-source').value,'unsaved human fixture');assert.equal(h.calls.filter(c=>c.path.includes('/history?')).length,1);}finally{h.cleanup();}
});
test('owner boot wires tenant roles and management panels but never requests microphone',async()=>{
 const h=await harness();try{assert.equal(h.app.state.tenant.id,'tenant-a');assert.equal(h.app.state.workspaceRole,'org_admin');assert.equal(h.app.state.sessionId,'s1');assert.equal(h.byId('management-panel').hidden,false);assert.equal(h.byId('transcript-manager').hidden,false);assert.equal(h.micCalls(),0);assert.match(h.byId('segments').textContent,/private s1/);}finally{h.cleanup();}
});
test('a scope switch through actual panel clears content before request then installs new identity',async()=>{
 const wait=defer();let switching=false;const h=await harness({respond:(p)=>p==='/v1/workspaces/tenant-b/select'?(switching=true,wait.promise):switching&&p==='/v1/workspaces'?response({active_tenant_id:'tenant-b',workspaces:[{id:'tenant-b',name:'Fixture B',role:'member'}]}):switching&&p==='/v1/sessions'?response({sessions:[]}):undefined});
 try{await h.clickAction('workspace-refresh');h.byId('management-workspace').value='tenant-b';h.byId('management-workspace').dispatch('change');await h.clickAction('workspace-select');assert.equal(h.app.state.workspaceSwitching,true);assert.equal(h.app.state.sessionId,'');assert.equal(h.byId('segments').textContent,'');assert.equal(h.byId('start-mic').disabled,true);wait.resolve(response({...identity,tenant:{id:'tenant-b',name:'Fixture B'}}));await flush();assert.equal(h.app.state.workspaceSwitching,false);assert.equal(h.app.state.tenant.id,'tenant-b');assert.equal(h.app.state.workspaceRole,'member');assert.equal(h.micCalls(),0);}finally{h.cleanup();}
});
test('late session list cannot repopulate private titles after logout',async()=>{
 const wait=defer();let hold=false;const h=await harness({respond:p=>hold&&p==='/v1/sessions'?wait.promise:undefined});
 try{hold=true;const pending=h.app.loadSessions();h.byId('logout').dispatch();assert.equal(h.app.state.user,null);assert.equal(h.byId('segments').textContent,'');wait.resolve(response({sessions:[session('s2')]}));await pending;await flush();assert.equal(h.app.state.sessions.length,0);assert.equal(h.byId('session-list').textContent,'');assert.equal(h.byId('management-panel').hidden,true);}finally{h.cleanup();}
});
test('revoked or expired content is wiped instead of retained by snapshot failure fallback',async()=>{
 let expired=false;const h=await harness({respond:p=>expired&&p==='/v1/sessions/s1'?response({error:{code:'content_unavailable',message:'content_unavailable'}},410):undefined});
 try{assert.match(h.byId('segments').textContent,/private s1/);expired=true;await h.app.pollSnapshot();assert.equal(h.app.state.sessionId,'');assert.equal(h.byId('segments').textContent,'');assert.equal(h.byId('transcript-manager').hidden,true);assert.match(h.byId('notice').textContent,/到期/);}finally{h.cleanup();}
});
test('viewer route removes all management controls and clears both caption columns on revoke',async()=>{
 let revoked=false;const h=await harness({viewer:true,respond:p=>revoked&&p==='/v1/sessions/s1'?response({error:{code:'invite_invalid',message:'invite_invalid'}},401):undefined});
 try{assert.equal(h.byId('management-panel'),null);assert.equal(h.byId('transcript-manager'),null);assert.equal(h.byId('owner-workspace'),null);assert.match(h.byId('segments').textContent,/translation s1/);assert.equal(h.calls.some(c=>c.path==='/v1/workspaces'),false);revoked=true;await h.app.pollSnapshot();assert.equal(h.byId('segments').textContent,'');assert.equal(h.app.state.viewerToken,'');assert.equal(h.micCalls(),0);}finally{h.cleanup();}
});

const livePartial=(id='s1',patch={})=>({type:'asr.partial',session_id:id,track_id:'track-'+id,segment_id:'live-'+id,revision:1,source_revision:1,start_ms:300,end_ms:500,source_text:'private live '+id,translated_text:null,is_final:false,...patch});
test('strict DOM renders replace-only polled partials and clears empty or old-server projection without durable growth',async()=>{
 let polls=0;const h=await harness({respond:path=>{
  if(path==='/v1/sessions/s1')return response({...session('s1'),partial_segments:[livePartial()]});
  if(path.includes('/events?')){polls++;return response({cursor:'1',resync_required:false,events:[],...(polls===1?{snapshot:session('s1')}:{}),...(polls===4?{}:{partial_segments:polls===3?[]:[livePartial('s1',{segment_id:'live-'+polls,revision:polls,source_text:'latest fixture '+polls})]})});}
 }});
 try{
  assert.match(h.byId('segments').textContent,/private live s1/);assert.equal(h.byId('segments').children.length,2);const durable=h.app.state.segments[0];
  await h.app.pollEvents();assert.match(h.byId('segments').textContent,/latest fixture 1/);assert.doesNotMatch(h.byId('segments').textContent,/private live s1/);
  await h.app.pollEvents();assert.match(h.byId('segments').textContent,/latest fixture 2/);assert.doesNotMatch(h.byId('segments').textContent,/latest fixture 1/);assert.equal(h.byId('segments').children.length,2);
  assert.equal(h.app.state.segments.length,1);assert.deepEqual(h.app.state.segments[0],durable);assert.equal(h.app.state.session.segments.length,1);assert.equal(h.app.state.partialSegments.length,1);
  assert.doesNotMatch(h.byId('transcript-segment').textContent,/latest fixture|live-/);assert.equal(h.calls.some(call=>call.path.includes('/history?')),false);
  await h.app.pollEvents();assert.equal(h.byId('segments').children.length,1);assert.equal(h.app.state.partialSegments.length,0);assert.doesNotMatch(h.byId('segments').textContent,/latest fixture/);
  h.app.streamEvent(livePartial('s1',{source_text:'direct owner fixture'}));assert.equal(h.byId('segments').children.length,2);await h.app.pollEvents();assert.equal(h.byId('segments').children.length,1);assert.equal(h.app.state.partialSegments.length,0);
  assert.equal(h.calls.filter(call=>call.path==='/v1/sessions/s1').length,1);assert.equal([...h.timers.values()].filter(timer=>timer.ms===1000).length,1);assert.equal(h.micCalls(),0);
 }finally{h.cleanup();}
});
test('owner socket partial replaces its track monotonically then final removes it and cannot resurrect',async()=>{
 const h=await harness();try{
  const emit=patch=>h.app.streamEvent(livePartial('s1',patch));emit({source_text:'first fixture'});emit({revision:2,source_revision:2,source_text:'newer fixture'});const stable=h.byId('segments').children[1];
  emit({source_text:'late fixture'});emit({revision:2,source_revision:2,source_text:'same-revision fixture'});assert.match(h.byId('segments').textContent,/newer fixture/);assert.doesNotMatch(h.byId('segments').textContent,/late fixture|same-revision fixture/);assert.equal(h.byId('segments').children[1],stable);
  emit({segment_id:'next-live',source_text:'next partial fixture'});assert.equal(h.app.state.partialSegments.length,1);assert.equal(h.byId('segments').children.length,2);assert.doesNotMatch(h.byId('segments').textContent,/newer fixture/);
  h.app.streamEvent({...livePartial('s1',{segment_id:'next-live',source_text:'durable final fixture',revision:2}),type:'asr.final',is_final:true});assert.equal(h.app.state.partialSegments.length,0);assert.equal(h.app.state.segments.length,2);assert.match(h.byId('segments').textContent,/durable final fixture/);assert.doesNotMatch(h.byId('segments').textContent,/next partial fixture/);
  emit({segment_id:'next-live',revision:999,source_text:'resurrected fixture'});assert.equal(h.app.state.partialSegments.length,0);assert.doesNotMatch(h.byId('segments').textContent,/resurrected fixture/);
  h.app.streamEvent(livePartial('s2',{source_text:'foreign fixture'}));assert.doesNotMatch(h.byId('segments').textContent,/foreign fixture/);assert.equal(h.micCalls(),0);
 }finally{h.cleanup();}
});
test('strict DOM selection and logout wipe partial rows immediately and suppress late old-scope poll',async()=>{
 const wait=defer(),selected=defer();let delay=false;const h=await harness({respond:path=>path==='/v1/sessions/s1'?response({...session('s1'),partial_segments:[livePartial()]}):path==='/v1/sessions/s2'?selected.promise:delay&&path.includes('/events?')?wait.promise:undefined});
 try{
  assert.match(h.byId('segments').textContent,/private live s1/);delay=true;const old=h.app.pollEvents();await flush();const select=h.app.selectSession('s2');assert.equal(h.byId('segments').textContent,'');assert.equal(h.app.state.partialSegments.length,0);
  wait.resolve(response({cursor:'1',resync_required:false,events:[],snapshot:session('s1'),partial_segments:[livePartial('s1',{source_text:'late private fixture'})]}));await old;assert.equal(h.byId('segments').textContent,'');
  selected.resolve(response({...session('s2'),partial_segments:[livePartial('s2')]}));await select;assert.match(h.byId('segments').textContent,/private live s2/);h.byId('logout').dispatch();assert.equal(h.byId('segments').textContent,'');assert.equal(h.app.state.partialSegments.length,0);
 }finally{h.cleanup();}
});
test('strict DOM metadata race keeps newer same-cursor partial projection and later clear',async()=>{
 for(const next of [[livePartial('s1',{source_text:'new event fixture'})],[]]){
  const wait=defer();let hold=false;const h=await harness({respond:path=>path==='/v1/sessions/s1'?(hold?wait.promise:response({...session('s1'),partial_segments:[livePartial()]})):path.includes('/events?')?response({cursor:'1',resync_required:false,events:[],snapshot:session('s1'),partial_segments:next}):undefined});
  try{hold=true;const metadata=h.app.pollSnapshot();await h.app.pollEvents();wait.resolve(response({...session('s1'),partial_segments:[livePartial('s1',{source_text:'stale metadata fixture'})]}));await metadata;
   assert.doesNotMatch(h.byId('segments').textContent,/stale metadata fixture|private live s1/);assert.equal(h.app.state.partialSegments.length,next.length);if(next.length)assert.match(h.byId('segments').textContent,/new event fixture/);assert.equal(h.app.state.segments.length,1);
  }finally{h.cleanup();}
 }
});
test('viewer partials arrive through existing poll only and revocation wipes all partial DOM text',async()=>{
 let revoked=false;const h=await harness({viewer:true,respond:path=>path==='/v1/sessions/s1'?response({...session('s1'),partial_segments:[livePartial()]}):path.includes('/events?')?revoked?response({error:{code:'invite_invalid',message:'invite_invalid'}},401):response({cursor:'1',resync_required:false,events:[],snapshot:session('s1'),partial_segments:[livePartial('s1',{source_text:'viewer polled fixture'})]}):undefined});
 try{assert.match(h.byId('segments').textContent,/private live s1/);h.app.streamEvent(livePartial('s1',{source_text:'forbidden direct fixture'}));assert.doesNotMatch(h.byId('segments').textContent,/forbidden direct fixture/);await h.app.pollEvents();assert.match(h.byId('segments').textContent,/viewer polled fixture/);revoked=true;await h.app.pollEvents();assert.equal(h.byId('segments').textContent,'');assert.equal(h.app.state.partialSegments.length,0);assert.equal(h.app.state.viewerToken,'');assert.equal(h.micCalls(),0);}finally{h.cleanup();}
});
test('partial display never enters human history choices saved draft or export requests',async()=>{
 const h=await harness({respond:path=>path==='/v1/sessions/s1'?response({...session('s1'),partial_segments:[livePartial('s1',{human_edit_version:99,reviewed_source_text:'fake human fixture',history:['private fixture']})]}):path.includes('/export?')?response({fixture:'durable download'}):undefined});
 try{assert.match(h.byId('segments').textContent,/private live s1/);assert.doesNotMatch(h.byId('segments').textContent,/fake human fixture/);assert.equal(h.app.state.session.segments.length,1);assert.equal(h.app.state.segments.length,1);assert.doesNotMatch(h.byId('transcript-segment').textContent,/live-s1|private live/);
  h.byId('transcript-reload').dispatch();await flush();const draft=h.byId('transcript-edit-source');draft.value='unsaved human fixture';draft.dispatch('input');h.app.streamEvent(livePartial('s1',{revision:2,source_text:'newest live fixture'}));await h.app.pollSnapshot();assert.equal(draft.value,'unsaved human fixture');assert.doesNotMatch(h.byId('transcript-machine-history').textContent,/live fixture/);assert.doesNotMatch(h.byId('transcript-human-history').textContent,/live fixture/);
  h.byId('export-format').value='txt';h.byId('export-session').dispatch();await flush();const call=h.calls.find(row=>row.path==='/v1/sessions/s1/export?format=txt');assert.ok(call);assert.equal(call.options.body,undefined);assert.doesNotMatch(JSON.stringify(h.calls.filter(row=>row.path.includes('/history?'))),/live-s1|live fixture/);assert.equal(h.micCalls(),0);
 }finally{h.cleanup();}
});
test('online capability status names configuration and explicitly disclaims actual Cantonese validation',async()=>{
 const h=await harness({respond:path=>path==='/v1/sessions/s1'?response({...session('s1'),capabilities:{ready:true,streaming_asr:true}}):undefined});
 try{assert.match(h.byId('model-status').textContent,/在线配置/);assert.match(h.byId('model-status').textContent,/实际粤语未验证/);assert.doesNotMatch(h.byId('model-status').textContent,/Nano|分句识别|质量已验证|质量测试通过/);assert.equal(h.micCalls(),0);}finally{h.cleanup();}
});
