/** Source + strict fake DOM/messages only: no browser, services, network, audio or SDK. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {randomUUID} from 'node:crypto';
import {readFile} from 'node:fs/promises';
import createLoginInventoryPanel,{createLoginInventoryPanel as namedFactory} from '../../apps/chrome-extension/src/login-panel.mjs';
import {validateLoginPage,validateLoginRevocation} from '../../apps/chrome-extension/src/login-inventory.mjs';
import {createSidepanel} from '../../apps/chrome-extension/src/sidepanel.mjs';
const html=await readFile(new URL('../../apps/chrome-extension/src/sidepanel.html',import.meta.url),'utf8');
const css=await readFile(new URL('../../apps/chrome-extension/src/sidepanel.css',import.meta.url),'utf8');
const source=await readFile(new URL('../../apps/chrome-extension/src/login-panel.mjs',import.meta.url),'utf8');
const hostSource=await readFile(new URL('../../apps/chrome-extension/src/sidepanel.mjs',import.meta.url),'utf8');
const clone=structuredClone,turn=()=>new Promise(resolve=>setImmediate(resolve));
const deferred=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});return {promise,resolve,reject};};
const problem=code=>Object.assign(new Error('private raw server body <script>'),{code});
class Node {
  constructor(tag,id=''){this.tagName=tag.toUpperCase();this.id=id;this.children=[];this.listeners=new Map();this.attributes=new Map();this._value='';this._text='';this.hidden=false;this.disabled=false;this.checked=false;this.readOnly=false;this.replacements=0;}
  get value(){return this._value;}set value(value){assert.equal(typeof value,'string');this._value=this.tagName==='SELECT'&&!this.children.some(node=>node.value===value)?'':value;}
  get textContent(){return this._text+this.children.map(node=>node.textContent).join('');}set textContent(value){assert.equal(typeof value,'string');this._text=value;this.children=[];}
  get innerHTML(){throw Error('HTML forbidden');}set innerHTML(_value){throw Error('HTML forbidden');}
  append(...nodes){for(const node of nodes){assert.ok(node instanceof Node);if(node.tagName==='#FRAGMENT')this.append(...node.children);else this.children.push(node);}}
  replaceChildren(...nodes){this.children=[];this._text='';this.replacements++;this.append(...nodes);if(this.tagName==='SELECT')this._value=this.children[0]?.value??'';}
  addEventListener(type,fn){if(!this.listeners.has(type))this.listeners.set(type,new Set());this.listeners.get(type).add(fn);}
  removeEventListener(type,fn){this.listeners.get(type)?.delete(fn);}
  dispatch(type){for(const fn of [...this.listeners.get(type)||[]])fn({type,target:this,preventDefault(){}});}
  setAttribute(key,value){this.attributes.set(key,value);}getAttribute(key){return this.attributes.get(key)??null;}removeAttribute(key){this.attributes.delete(key);}
}
function dom(){
  const nodes=new Map(),events=new Node('events'),windows=new Node('events'),timers=new Map();let serial=0,now=100000;
  for(const match of html.matchAll(/<([a-z][a-z0-9-]*)\b[^>]*\bid="([^"]+)"[^>]*>/g)){assert.ok(!nodes.has(match[2]),'unique IDs');const node=new Node(match[1],match[2]);node.hidden=/\bhidden(?:\s|>)/.test(match[0]);nodes.set(node.id,node);}
  const document={hidden:false,activeElement:null,getElementById:id=>nodes.get(id)??null,createElement:tag=>new Node(tag),createDocumentFragment:()=>new Node('#fragment'),addEventListener:events.addEventListener.bind(events),removeEventListener:events.removeEventListener.bind(events)};
  const window={addEventListener:windows.addEventListener.bind(windows),removeEventListener:windows.removeEventListener.bind(windows),setTimeout(fn,ms){const id=++serial;timers.set(id,{fn,at:now+ms});return id;},clearTimeout:id=>timers.delete(id)};
  const scenario=nodes.get('scenario');for(const value of ['conversation','meeting']){const node=new Node('option');node.value=value;scenario.append(node);}scenario.value='conversation';
  return {document,window,nodes,events,windows,timers,$:id=>nodes.get(id),now:()=>now,advance(ms){now+=ms;for(const [id,timer] of [...timers])if(timer.at<=now){timers.delete(id);timer.fn();}},allText:()=>[...nodes.values()].map(node=>node.value+node.textContent).join('\n')};
}
const row=(id='login-A',current=false)=>({login_id:id,kind:current?'bearer':'cookie',created_at:current?10:null,expires_at:500000,is_current:current});
const page=(rows=[row(),row('login-B',true)],next_after=null)=>({logins:rows,limit:50,next_after,scope:'account_credentials',device_identity:'not_attested'});
const result=(fields,current=false)=>({ok:true,revoked_login_id:fields.loginId,requires_login:current,revoked_tracks:0,scope:'selected_credential_only'});
function harness({patch={},hooks={},crypto={randomUUID}}={}){
  const d=dom(),scope={base:'https://fixture.invalid',authenticated:true,authGeneration:'auth-A',idle:true,...patch},calls=[],busy=[],invalidations=[];let blocked=false;
  const reply=(type,fields)=>type==='login.list'?{clientRequestId:fields.clientRequestId,loadToken:'load-'+fields.clientRequestId,expiresAtMs:d.now()+100000,page:page()}:type==='login.revoke'?{clientRequestId:fields.clientRequestId,loadToken:fields.loadToken,result:result(fields,fields.loginId==='login-B')}:{cancelled:true};
  const send=(type,fields)=>{calls.push({type,...clone(fields)});const value=reply(type,fields);return hooks[type]?hooks[type](clone(value),clone(fields)):Promise.resolve(clone(value));};
  const panel=createLoginInventoryPanel({document:d.document,window:d.window,send,getScope:()=>scope,isBlocked:()=>blocked,onBusyChange:value=>busy.push(value),onAccountInvalidated:key=>invalidations.push(key),clock:d.now,crypto});
  return {...d,scope,calls,busy,invalidations,panel,hooks,$:name=>d.$('login-inventory-'+name),set blocked(value){blocked=value;panel.update();},get blocked(){return blocked;}};
}
const requestCalls=h=>h.calls.filter(call=>call.type!=='login.cancel');
function confirm(h,index=0,password='fixture current password'){
  assert.equal(h.panel.select('row-'+index),true);h.$('current-password').value=password;h.$('current-password').dispatch('input');h.$('confirmed').checked=true;h.$('confirmed').dispatch('change');
}

test('01 stable named/default factory is inert and missing DOM is a complete no-op',async()=>{
  assert.equal(namedFactory,createLoginInventoryPanel);let sends=0;const panel=createLoginInventoryPanel({send:()=>sends++});
  for(const name of ['load','next','revoke'])assert.equal(await panel[name](),false);assert.equal(panel.select('row-0'),false);for(const name of ['cancel','reset','update','destroy'])panel[name]();assert.equal(panel.busy,false);assert.equal(sends,0);
  const h=harness();for(let n=0;n<3;n++)h.panel.update();assert.equal(h.calls.length,0);h.panel.destroy();
});
test('02 account-only load has no workspace SID provider read owner or session-expiry requirement',async()=>{
  const h=harness({patch:{tenantId:null,sessionId:null,read:false,owner:false,sessionExpired:true}});assert.equal(await h.panel.load(),true);assert.deepEqual(Object.keys(requestCalls(h)[0]).sort(),['clientRequestId','type']);h.panel.destroy();
  for(const patch of [{authenticated:false},{authGeneration:null},{base:''},{idle:false}]){const x=harness({patch});assert.equal(await x.panel.load(),false);assert.equal(requestCalls(x).length,0);x.panel.destroy();}
  const blocked=harness();blocked.blocked=true;assert.equal(await blocked.panel.load(),false);assert.equal(blocked.calls.length,0);blocked.panel.destroy();
});
test('03 validated public rows render inert cookie bearer unknown-created expiry and current labels',async()=>{
  const h=harness();await h.panel.load();assert.equal(h.$('rows').value,'');assert.equal(h.$('rows').children.length,3);assert.match(h.$('rows').textContent,/cookie.*未知.*到期/);assert.match(h.$('rows').textContent,/bearer.*当前登录/);assert.match(h.$('status').textContent,/不是物理设备/);assert.equal(h.$('revoke').disabled,true);assert.equal(h.$('current-password').disabled,true);h.panel.destroy();
});
test('04 explicit Next uses keyset and replaces page while Refresh restarts without accumulated rows',async()=>{
  const h=harness({hooks:{'login.list':(value,fields)=>({...value,page:fields.after?page([row('login-C')]):page(Array.from({length:50},(_,i)=>row('login-'+String(i).padStart(3,'0'),i===49)),'login-049')})}});
  assert.equal(await h.panel.next(),false);await h.panel.load();confirm(h);await h.panel.next();assert.deepEqual(requestCalls(h).map(c=>c.after),[undefined,'login-049']);assert.equal(h.$('rows').children.length,2);assert.ok(!h.$('rows').textContent.includes('login-A'));assert.equal(h.$('current-password').value,'');assert.equal(h.$('confirmed').checked,false);assert.equal(h.$('next').disabled,true);await h.panel.load();assert.equal(requestCalls(h).at(-1).after,undefined);h.panel.destroy();
});
test('05 malformed coercions unknown fields duplicate IDs and oversized page publish no rows',async()=>{
  const bad=[p=>p.limit='50',p=>p.scope='content',p=>p.device_identity='attested',p=>p.secret='raw',p=>p.logins[0].created_at=undefined,p=>p.logins[0].expires_at='1',p=>p.logins[0].is_current=1,p=>p.logins[0].kind='device',p=>p.logins[0].login_id='<img>',p=>p.logins[1].login_id=p.logins[0].login_id,p=>p.logins[0].is_current=true,p=>p.next_after='not-last',p=>p.logins=Array.from({length:51},(_,i)=>row('id-'+String(i).padStart(3,'0')))];
  for(const mutate of bad){const h=harness({hooks:{'login.list':value=>{mutate(value.page);return value;}}});assert.equal(await h.panel.load(),false);assert.equal(h.$('rows').children.length,1);assert.ok(!h.allText().includes('<img>'));h.panel.destroy();}
  assert.deepEqual(validateLoginPage(validateLoginPage(page())),page());
});
test('06 envelope exact nonce and finite five-minute load deadline are checked before display',async()=>{
  for(const mutate of [v=>v.clientRequestId='other',v=>v.loadToken='bad',v=>v.loadToken+='\n',v=>v.expiresAtMs=100000,v=>v.expiresAtMs=400001,v=>v.expiresAtMs='200000',v=>v.expiresAtMs=NaN,v=>v.extra='hidden']){const h=harness({hooks:{'login.list':v=>{mutate(v);return v;}}});assert.equal(await h.panel.load(),false);assert.equal(h.$('rows').children.length,1);h.panel.destroy();}
  const h=harness({crypto:{randomUUID(){throw Error('unavailable');}}});assert.equal(await h.panel.load(),false);assert.equal(h.calls.length,0);h.panel.destroy();
});
test('07 only a loaded row selector may target and every row change clears password and confirmation',async()=>{
  const h=harness();await h.panel.load();for(const selection of ['login-A','row-50','row-00','row-0\n','<script>'])assert.equal(h.panel.select(selection),false);confirm(h);assert.equal(h.$('revoke').disabled,false);assert.equal(h.panel.select('row-1'),true);assert.equal(h.$('current-password').value,'');assert.equal(h.$('confirmed').checked,false);assert.equal(h.$('revoke').disabled,true);assert.match(h.$('selection').textContent,/login-B.*当前登录/);assert.equal(requestCalls(h).length,1);h.panel.destroy();
});
test('08 ordinary polling preserves native choice secret and confirmation without autoload',async()=>{
  const h=harness();await h.panel.load();confirm(h);h.document.activeElement=h.$('rows');const count=h.$('rows').replacements;
  Object.assign(h.scope,{tenantId:'other',sessionId:'expired',owner:false,read:false,uiGeneration:77});for(let i=0;i<5;i++)h.panel.update();assert.equal(h.$('rows').replacements,count);assert.equal(h.$('rows').value,'row-0');assert.equal(h.$('current-password').value,'fixture current password');assert.equal(h.$('confirmed').checked,true);assert.equal(requestCalls(h).length,1);h.panel.destroy();
});
test('09 explicit confirmation is bound to exact selected row and invalid submits still erase input',async()=>{
  const h=harness();await h.panel.load();h.panel.select('row-0');h.$('current-password').value='fixture';h.$('confirmed').checked=true;assert.equal(await h.panel.revoke(),false);assert.equal(h.$('current-password').value,'');assert.equal(h.$('confirmed').checked,false);
  confirm(h);h.panel.select('row-1');h.$('current-password').value='fixture';assert.equal(await h.panel.revoke(),false);assert.equal(requestCalls(h).length,1);h.panel.destroy();
});
test('10 literal Unicode password and confirmed true sent once with secure input cleared before send',async()=>{
  const h=harness(),gate=deferred();let fields;h.hooks['login.revoke']=(value,wire)=>{assert.equal(h.$('current-password').value,'');assert.equal(h.$('confirmed').checked,false);fields=wire;return gate.promise.then(()=>value);};await h.panel.load();const literal='  粵語e\u0301😀 password  ';confirm(h,0,literal);const pending=h.panel.revoke();assert.equal(h.$('current-password').value,'');assert.equal(fields.currentPassword,literal);assert.equal(fields.confirmed,true);assert.deepEqual(Object.keys(fields).sort(),['clientRequestId','confirmed','currentPassword','loadToken','loginId']);assert.equal(h.panel.busy,true);assert.equal(h.$('rows').disabled,true);gate.resolve();assert.equal(await pending,true);assert.equal(h.$('rows').children.length,1);assert.equal(h.invalidations.length,0);h.panel.destroy();
});
test('11 blank controls surrogates and scalar limits reject locally without trimming or codeunit truncation',async()=>{
  for(const password of ['', '   ','\nabc','abc\u0000','\uD800','a'.repeat(1025),'😀'.repeat(1025)]){const h=harness();await h.panel.load();confirm(h,0,password);assert.equal(await h.panel.revoke(),false);assert.equal(h.$('current-password').value,'');assert.equal(requestCalls(h).length,1);h.panel.destroy();}
  const h=harness();await h.panel.load();confirm(h,0,'😀'.repeat(1024));assert.equal(await h.panel.revoke(),true);assert.equal(requestCalls(h).at(-1).currentPassword.length,2048);h.panel.destroy();
});
test('12 cancelled late list cannot replace successor and former completion cannot unlock busy ownership',async()=>{
  const gate=deferred(),h=harness({hooks:{'login.list':()=>gate.promise}});const old=h.panel.load();assert.equal(h.panel.busy,true);assert.equal(await h.panel.load(),false);h.panel.cancel();delete h.hooks['login.list'];await h.panel.load();confirm(h);const count=h.$('rows').replacements;gate.resolve({clientRequestId:requestCalls(h)[0].clientRequestId,loadToken:'old-token-000000000000000',expiresAtMs:200000,page:page([row('old-private')])});assert.equal(await old,false);assert.equal(h.$('rows').replacements,count);assert.equal(h.$('current-password').value,'fixture current password');assert.equal(h.panel.busy,false);h.panel.destroy();
});
test('13 same credential valid self receipt beats Cancel and a later local list before nonce filtering',async()=>{
  const h=harness(),gate=deferred();h.hooks['login.revoke']=value=>gate.promise.then(()=>value);await h.panel.load();confirm(h,1);const pending=h.panel.revoke();h.panel.cancel();await h.panel.load();confirm(h);gate.resolve();assert.equal(await pending,true);assert.equal(h.invalidations.length,1);assert.equal(h.$('current-password').value,'');assert.equal(h.$('rows').children.length,1);assert.equal(h.calls.some(c=>c.type==='logout'||c.type==='stop.all'),false);h.panel.destroy();
});
test('14 full account fence protects successor login from old self receipt and old current401',async()=>{
  for(const change of [h=>h.scope.authGeneration='auth-B',h=>h.scope.base='https://successor.invalid'])for(const code of [null,'login_required']){const h=harness(),gate=deferred();h.hooks['login.revoke']=value=>gate.promise.then(()=>{if(code)throw problem(code);return value;});await h.panel.load();confirm(h,1);const pending=h.panel.revoke();h.panel.cancel();change(h);h.panel.update();await h.panel.load();confirm(h);gate.resolve();assert.equal(await pending,false);assert.equal(h.invalidations.length,0);assert.equal(h.$('current-password').value,'fixture current password');h.panel.destroy();}
});
test('15 current401 from non-cancel operation clears same account even after Cancel and another request',async()=>{
  const h=harness(),gate=deferred();h.hooks['login.list']=()=>gate.promise;const old=h.panel.load();h.panel.cancel();delete h.hooks['login.list'];await h.panel.load();confirm(h);gate.reject(problem('login_required'));assert.equal(await old,false);assert.equal(h.invalidations.length,1);assert.equal(h.$('current-password').value,'');assert.equal(h.$('rows').children.length,1);h.panel.destroy();
});
test('16 password404 conflict timeout unknown POST failures preserve account freeze revoke and never retry',async()=>{
  for(const code of ['login_wrong_password','login_not_found','login_conflict','login_timeout','untrusted-body']){const h=harness({hooks:{'login.revoke':()=>Promise.reject(problem(code))}});await h.panel.load();confirm(h);assert.equal(await h.panel.revoke(),false);assert.equal(h.invalidations.length,0);assert.equal(h.scope.authenticated,true);assert.equal(h.$('current-password').value,'');assert.equal(h.$('rows').disabled,true);assert.equal(await h.panel.revoke(),false);assert.equal(requestCalls(h).filter(c=>c.type==='login.list').length,1);assert.equal(requestCalls(h).filter(c=>c.type==='login.revoke').length,1);assert.ok(!h.$('status').textContent.includes('private raw'));assert.match(h.$('status').textContent,/刷新/);delete h.hooks['login.revoke'];assert.equal(await h.panel.load(),true);h.panel.destroy();}
});
test('17 malformed self target flag receipt scope and wire identity never trigger global teardown',async()=>{
  for(const mutate of [v=>v.clientRequestId='wrong',v=>v.loadToken='wrong',v=>v.result.requires_login=false,v=>v.result.requires_login='true',v=>v.result.revoked_login_id='other',v=>v.result.revoked_tracks=-1,v=>v.result.revoked_tracks=1.5,v=>v.result.scope='all_devices',v=>v.result.secret='raw',v=>v.secret='raw']){const h=harness({hooks:{'login.revoke':value=>{mutate(value);return value;}}});await h.panel.load();confirm(h,1);assert.equal(await h.panel.revoke(),false);assert.equal(h.invalidations.length,0);assert.equal(h.$('revoke').disabled,true);h.panel.destroy();}
  assert.deepEqual(validateLoginRevocation(validateLoginRevocation(result({loginId:'login-B'},true),'login-B',true),'login-B',true),result({loginId:'login-B'},true));
});
test('18 other-target success invalidates only list and cancelled old success preserves successor selection',async()=>{
  const h=harness();await h.panel.load();confirm(h);assert.equal(await h.panel.revoke(),true);assert.equal(h.invalidations.length,0);assert.equal(h.scope.authenticated,true);assert.equal(h.$('rows').children.length,1);assert.equal(requestCalls(h).length,2);h.panel.destroy();
  const x=harness(),gate=deferred();x.hooks['login.revoke']=value=>gate.promise.then(()=>value);await x.panel.load();confirm(x);const pending=x.panel.revoke();x.panel.cancel();await x.panel.load();confirm(x,1);gate.resolve();assert.equal(await pending,false);assert.equal(x.$('rows').value,'row-1');assert.equal(x.$('confirmed').checked,true);assert.equal(x.invalidations.length,0);x.panel.destroy();
});
test('19 reset background idle loss and destroy synchronously erase private controls with no resume autoload',async()=>{
  for(const act of [h=>h.panel.reset(),h=>h.panel.cancel(),h=>{h.document.hidden=true;h.events.dispatch('visibilitychange');},h=>{h.scope.idle=false;h.panel.update();},h=>h.panel.destroy()]){const h=harness();await h.panel.load();confirm(h);h.hooks['login.cancel']=()=>{assert.equal(h.$('current-password').value,'');assert.equal(h.$('rows').children.length,1);return Promise.reject(problem('login_required'));};act(h);assert.equal(h.$('current-password').value,'');assert.equal(h.$('confirmed').checked,false);assert.equal(h.$('rows').children.length,1);h.document.hidden=false;h.scope.idle=true;h.panel.update();await turn();assert.equal(requestCalls(h).length,1);assert.equal(h.invalidations.length,0);h.panel.destroy();}
});
test('20 expiry timer clears list selection confirmation and secret without polling or new request',async()=>{
  const h=harness();await h.panel.load();confirm(h);assert.equal(h.timers.size,1);h.advance(100000);assert.equal(h.$('current-password').value,'');assert.equal(h.$('rows').children.length,1);assert.equal(h.$('confirmed').checked,false);assert.equal(h.timers.size,0);assert.equal(requestCalls(h).length,1);h.panel.destroy();
});
test('21 source and HTML expose labelled secure native controls exact limits and no storage logging or autoload',()=>{
  assert.match(html,/id="login-inventory-current-password" type="password" autocomplete="current-password"/);assert.match(html,/for="login-inventory-rows"/);assert.match(html,/for="login-inventory-confirmed"/);assert.match(html,/id="login-inventory-status"[^>]*role="status"[^>]*aria-live="polite"/);assert.match(html,/不是经过认证的物理设备/);assert.match(css,/login-inventory-confirm input\{[^}]*min-height:44px/);assert.match(css,/@media\(max-width:300px\).*login-inventory-actions/);
  assert.ok(source.includes("from './login-inventory.mjs'"));assert.match(source,/byteLength>65536/);assert.doesNotMatch(source,/localStorage|sessionStorage|chrome\.storage|console\.|innerHTML|fetch\(|setInterval|clipboard/);assert.match(source,/currentPassword='';\s*const value=await pending/);assert.doesNotMatch(source,/(?:owner|loaded)\.currentPassword|(?:owner|loaded)\s*=\s*\{[^}]*currentPassword/);assert.ok(hostSource.includes("!type.startsWith('login.')"));
});

const baseStatus=()=>({base:'https://fixture.invalid',authenticated:true,authGeneration:'auth-A',authExpiresAt:900000,workspace:{id:'ten-A',name:'private workspace',role:'org_admin'},selectedSession:{id:'ses-A',title:'private session',state:'idle',completed:false,permissions:{read:true,owner:true,edit:true,export:true,capture:true}},run:null,lastSessionId:null,sources:[],selectedTabId:7});
const snapshot=()=>({id:'ses-A',state:'idle',completed:false,expires_at:500000,permissions:baseStatus().selectedSession.permissions,tracks:[],segments:[{id:'seg-A',segment_id:'seg-A',session_id:'ses-A',track_id:'track-A',is_final:true,revision:1,start_ms:0,source_text:'private caption',translated_text:'private translation'}]});
function host({state=baseStatus(),hooks={}}={}){
  const d=dom(),calls=[],control={state:clone(state)},runtimeListeners=new Set();let poll;
  const chrome={runtime:{id:'ours',getURL:path=>'chrome-extension://ours/'+path,onMessage:{addListener:fn=>runtimeListeners.add(fn),removeListener:fn=>runtimeListeners.delete(fn)},async sendMessage(value){calls.push(clone(value));if(hooks[value.type])return hooks[value.type](clone(value));let data;
    if(value.type==='status')data=control.state;else if(value.type==='workspaces.list')data={workspaces:control.state.workspace?[control.state.workspace]:[],active_tenant_id:control.state.workspace?.id};else if(value.type==='sessions.list')data={sessions:control.state.selectedSession?[control.state.selectedSession]:[]};else if(value.type==='snapshot')data=snapshot();else if(value.type==='login.list')data={clientRequestId:value.clientRequestId,loadToken:'load-'+value.clientRequestId,expiresAtMs:200000,page:page()};else if(value.type==='login.revoke')data={clientRequestId:value.clientRequestId,loadToken:value.loadToken,result:result(value,value.loginId==='login-B')};else if(value.type==='login.cancel')data={cancelled:true};else if(value.type==='logout'){control.state={...control.state,authenticated:false,authGeneration:null,workspace:null,selectedSession:null,run:null,sources:[]};data=control.state;}else if(value.type==='stop.all'){control.state={...control.state,run:null,sources:[]};data=control.state;}else data=control.state;return {ok:true,data:clone(data)};
  }},permissions:{request(){throw Error('real permission forbidden');}},tabs:{query:async()=>[{id:7}]}};
  const app=createSidepanel({...d,chrome,navigator:{mediaDevices:{getUserMedia(){throw Error('real audio forbidden');}}},now:d.now,setInterval:fn=>{poll=fn;return 1;},clearInterval(){}});
  return {...d,app,calls,hooks,control,poll:()=>poll(),lp:{$:name=>d.$('login-inventory-'+name),panel:app.loginPanel}};
}
test('22 actual host account-only entry works with no SID and login busy interlocks all controls but Stop Logout',async()=>{
  const state=baseStatus();state.workspace=null;state.selectedSession=null;const x=host({state});await x.app.ready;assert.equal(await x.app.loginPanel.load(),true);assert.equal(x.calls.filter(c=>c.type==='snapshot').length,0);x.app.destroy();
  for(const escape of ['stop','logout']){const gate=deferred(),h=host({hooks:{'login.list':()=>gate.promise}});await h.app.ready;const pending=h.app.loginPanel.load();for(const id of ['authorize','login','refresh-workspaces','refresh-sessions','start-tab','start-mic','export-prepare','content-load','manage-roles-load'])assert.equal(h.$(id).disabled,true,id);assert.equal(h.$('stop').disabled,false);assert.equal(h.$('logout').disabled,false);h.$('login-inventory-current-password').value='erase';h.$(escape).dispatch('click');assert.equal(h.$('login-inventory-current-password').value,'');gate.resolve({ok:false,error:'login_cancelled'});assert.equal(await pending,false);await turn();h.app.destroy();}
});
test('23 actual host wrong-password and malicious cancel ack never invoke generic content permission cleanup',async()=>{
  for(const code of ['login_wrong_password','content_expired','resource_not_found','login_required']){const gate=deferred(),h=host({hooks:{'login.cancel':()=>gate.promise}});await h.app.ready;await h.app.loginPanel.load();h.app.loginPanel.cancel();await h.app.loginPanel.load();confirm(h.lp);gate.resolve({ok:false,error:code});await turn();assert.equal(h.$('login-inventory-current-password').value,'fixture current password');assert.match(h.$('captions').textContent,/private caption/);assert.equal(h.$('logout').hidden,false);h.app.destroy();}
  const h=host({hooks:{'login.revoke':()=>({ok:false,error:'login_wrong_password'})}});await h.app.ready;await h.app.loginPanel.load();confirm(h.lp);assert.equal(await h.app.loginPanel.revoke(),false);assert.match(h.$('login-inventory-status').textContent,/当前密码不正确/);assert.match(h.$('captions').textContent,/private caption/);assert.equal(h.$('logout').hidden,false);assert.equal(h.$('start-tab').disabled,false);h.app.destroy();
});
test('24 actual host validated self after Cancel clears all account private views with no second logout request',async()=>{
  const gate=deferred(),h=host({hooks:{'login.revoke':value=>gate.promise.then(()=>({ok:true,data:{clientRequestId:value.clientRequestId,loadToken:value.loadToken,result:result(value,true)}}))}});await h.app.ready;await h.app.loginPanel.load();confirm(h.lp,1);const pending=h.app.loginPanel.revoke();h.app.loginPanel.cancel();await h.app.loginPanel.load();confirm(h.lp);h.$('content-source').value='old private draft';h.$('manage-glossary-terms').value='old private management';h.$('export-metadata').textContent='old private export';gate.resolve();assert.equal(await pending,true);
  assert.equal(h.$('captions').textContent,'');assert.equal(h.$('content-source').value,'');assert.equal(h.$('manage-glossary-terms').value,'');assert.equal(h.$('export-metadata').textContent,'');assert.equal(h.$('login-inventory-current-password').value,'');assert.equal(h.$('logout').hidden,true);assert.equal(h.$('start-tab').disabled,true);assert.equal(h.$('workspace').children.length,1);assert.equal(h.calls.some(c=>c.type==='logout'||c.type==='stop.all'),false);h.app.destroy();
});
