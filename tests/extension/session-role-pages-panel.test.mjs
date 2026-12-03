/** Strict synthetic DOM + extension message execution only: no browser, listener, audio or network. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import createPanel,{createSessionManagementPanel} from '../../apps/chrome-extension/src/management-panel.mjs';
import {message,validMessage} from '../../apps/chrome-extension/src/messages.mjs';

const html=await readFile(new URL('../../apps/chrome-extension/src/sidepanel.html',import.meta.url),'utf8');
const clone=structuredClone,pin='a'.repeat(64),otherPin='b'.repeat(64);
const deferred=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});return {promise,resolve,reject};};
const turn=()=>new Promise(resolve=>setImmediate(resolve));
const problem=code=>Object.assign(new Error('untrusted private diagnostic <script>'),{code});
class Node {
  constructor(tag,id=''){this.tagName=tag.toUpperCase();this.id=id;this.children=[];this.events=new Map();this.attributes=new Map();this._value='';this._text='';this.disabled=false;this.readOnly=false;this.checked=false;this.hidden=false;this.replacements=0;}
  get value(){return this._value;}set value(value){assert.equal(typeof value,'string');this._value=this.tagName==='SELECT'&&!this.children.some(n=>n.value===value)?'':value;}
  get textContent(){return this._text+this.children.map(n=>n.textContent).join('');}set textContent(value){assert.equal(typeof value,'string');this._text=value;this.children=[];}
  get innerHTML(){throw Error('HTML forbidden');}set innerHTML(_){throw Error('HTML forbidden');}
  append(...nodes){for(const node of nodes){assert.ok(node instanceof Node);this.children.push(node);}}
  replaceChildren(...nodes){this.children=[];this._text='';this.replacements++;this.append(...nodes);if(this.tagName==='SELECT')this._value=this.children[0]?.value??'';}
  addEventListener(type,fn){if(!this.events.has(type))this.events.set(type,new Set());this.events.get(type).add(fn);}
  removeEventListener(type,fn){this.events.get(type)?.delete(fn);}
  dispatch(type){for(const fn of [...this.events.get(type)||[]])fn({type,target:this,preventDefault(){}});}
  click(){if(!this.disabled)this.dispatch('click');}
  setAttribute(name,value){this.attributes.set(name,value);}getAttribute(name){return this.attributes.get(name)??null;}removeAttribute(name){this.attributes.delete(name);}
}
function dom(){
  const nodes=new Map(),events=new Node('events'),windows=new Node('events'),timers=new Map(),retired=new Map();let now=100000,serial=0;
  for(const match of html.matchAll(/<([a-z][a-z0-9-]*)\b[^>]*\bid="([^"]+)"[^>]*>/g)){assert.equal(nodes.has(match[2]),false);const node=new Node(match[1],match[2]);node.disabled=/\bdisabled(?:\s|>)/.test(match[0]);nodes.set(node.id,node);}
  const document={hidden:false,getElementById:id=>nodes.get(id)??null,createElement:tag=>new Node(tag),addEventListener:events.addEventListener.bind(events),removeEventListener:events.removeEventListener.bind(events)};
  const window={setTimeout(fn,ms){const id=++serial;timers.set(id,{fn,at:now+ms});return id;},clearTimeout(id){if(timers.has(id))retired.set(id,timers.get(id));timers.delete(id);},addEventListener:windows.addEventListener.bind(windows),removeEventListener:windows.removeEventListener.bind(windows)};
  return {nodes,events,windows,timers,retired,document,window,now:()=>now,jump(ms){now+=ms;},advance(ms){now+=ms;for(const [id,timer] of [...timers])if(timer.at<=now){timers.delete(id);timer.fn();}}};
}
const roleNames=['viewer','collector','controller'];
const row=index=>({user_id:'user-'+index,role:roleNames[(index-1)%3],revoked:index%2,version:100+index});
function pageDoc(after='0',scope={tenantId:'tenant-A',sessionId:'session-A'}){
  const start=Number(after)/10,rows=Array.from({length:Math.min(20,63-start)},(_,i)=>row(start+i+1));
  return {roles:rows,directory_page:{kind:'roles',tenant_id:scope.tenantId,session_id:scope.sessionId,version:pin,page_size:20,after,next:start+rows.length<63?String((start+20)*10):null,previous:start===0?null:String(Math.max(0,start-20)*10),row_cursors:rows.map((_,i)=>String((start+i+1)*10))}};
}
const glossary=(version=3,entries=null)=>({version,entries,override:entries!==null,content_hash:pin,effective:{version:'tenant2/session'+version,entries:entries??[{source:'source',target:'target'}],content_hash:pin},applies_to:'future_segments'});
const retention=(sid='session-A',version=5,days=30)=>({session_id:sid,retention_days:days,expires_at:null,version,completed:false,exists:true,expired:false,blocked:false,accessible:true,original_audio_stored:false,deletion_scope:'local_sqlite_content',needs_contract:['database_backups','exported_files','object_storage','physical_sqlite_erasure']});
function harness({hooks={},scope:patch={},uuid}={}){
  const d=dom(),scope={authenticated:true,base:'https://fixture.invalid',authGeneration:'auth-A',uiGeneration:1,tenantId:'tenant-A',sessionId:'session-A',owner:true,read:true,idle:true,sessionState:'idle',allTracksEnded:true,sessionExpired:false,sessionExpiryKnown:true,snapshotFresh:true,completed:false,...patch},calls=[],busy=[];let count=0,blocked=false,originalExpiry=null;
  const reply=(type,fields)=>{
    if(type==='manage.cancel')return {cancelled:true};
    const [,card,kind]=type.split('.');let document=card==='roles'?pageDoc(fields.after,scope):card==='glossary'?glossary():retention(scope.sessionId);
    if(kind==='save')document=card==='roles'?{role:{user_id:fields.userId,role:fields.role,revoked:fields.revoked,version:fields.expectedVersion+1}}:card==='glossary'?glossary(fields.expectedVersion+1,fields.entries):retention(scope.sessionId,fields.expectedVersion+1,fields.retentionDays);
    if(kind==='load'&&!Object.hasOwn(fields,'loadToken'))originalExpiry=d.now()+100000;
    return {clientRequestId:fields.clientRequestId,loadToken:kind==='load'?'load-'+fields.clientRequestId:fields.loadToken,sessionId:scope.sessionId,tenantId:scope.tenantId,...(kind==='load'?{expiresAtMs:originalExpiry}:{}),document};
  };
  // This is a fake runtime bridge; the real allowlisted extension message parser still executes.
  const chrome={runtime:{async sendMessage(request){assert.equal(validMessage(request,'worker'),true,JSON.stringify(request));calls.push(clone(request));const {type,channel,target,...fields}=request;const value=reply(type,fields);return {ok:true,data:hooks[type]?await hooks[type](clone(value),clone(fields)):clone(value)};}}};
  const send=async(type,fields)=>{const result=await chrome.runtime.sendMessage(message('worker',type,fields));return result.data;};
  const panel=createPanel({document:d.document,window:d.window,send,getScope:()=>scope,isBlocked:()=>blocked,onBusyChange:value=>busy.push(value),clock:d.now,crypto:{randomUUID:()=>uuid?uuid():'request-'+String(++count).padStart(20,'0')}});
  const $=name=>d.nodes.get(name==='status'||name==='cancel'?'management-'+name:'manage-'+name);
  return {...d,panel,scope,calls,busy,hooks,$,reply,setBlocked(value){blocked=value;panel.update();},requests:()=>calls.filter(c=>c.type!=='manage.cancel'),roleLoads:()=>calls.filter(c=>c.type==='manage.roles.load')};
}
function inputs(h){return [h.$('roles-user').value,h.$('roles-role').value,h.$('roles-revoked').value,h.$('roles-confirm').checked];}
function draft(h,{choice='',userId='typed-target',role='controller',mode='grant',confirmed=true}={}){h.$('roles-rows').value=choice;h.$('roles-rows').dispatch('change');if(choice===''){h.$('roles-user').value=userId;h.$('roles-role').value=role;}h.$('roles-revoked').value=mode;h.$('roles-confirm').checked=confirmed;h.$('roles-confirm').dispatch('change');}
function frozen(h){assert.equal(h.$('roles-next').disabled,true);assert.equal(h.$('roles-previous').disabled,true);assert.equal(h.$('roles-save').disabled,true);assert.equal(h.$('roles-user').disabled,false);assert.equal(h.$('roles-user').readOnly,true);}

// Exactly 20 executable synthetic panel tests, never real Chrome/platform/performance evidence.
test('factory remains stable and both mandatory plain paging buttons start inert without implicit reads',async()=>{
  assert.equal(createPanel,createSessionManagementPanel);
  for(const missing of ['manage-roles-next','manage-roles-previous']){const d=dom();d.nodes.delete(missing);const p=createPanel({document:d.document});assert.equal(await p.page('next'),false);assert.equal(await p.load('roles'),false);p.destroy();}
  for(const name of ['previous','next'])assert.match(html,new RegExp('<button id="manage-roles-'+name+'" type="button" class="quiet" aria-describedby="manage-roles-version manage-roles-status" disabled>'+ (name==='next'?'Next':'Previous')+'</button>'));
  const h=harness();assert.equal(await h.panel.page('next'),false);h.panel.update();for(const name of ['roles-next','roles-previous','roles-save'])assert.equal(h.$(name).disabled,true);assert.equal(h.requests().length,0);h.panel.destroy();
});

test('actual Load and Reload handlers always send exact initial20 after0 without continuation fields',async()=>{
  const h=harness();h.$('roles-load').click();await turn();assert.equal(h.roleLoads().length,1);const first=h.roleLoads()[0];assert.deepEqual(Object.keys(first).sort(),['after','channel','clientRequestId','pageSize','target','type']);assert.equal(first.pageSize,20);assert.equal(first.after,'0');assert.equal(h.$('roles-rows').children.length,21);
  draft(h);h.$('roles-reload').click();await turn();assert.equal(h.roleLoads().length,2);assert.equal(h.roleLoads()[1].after,'0');assert.equal(Object.hasOwn(h.roleLoads()[1],'loadToken'),false);assert.equal(Object.hasOwn(h.roleLoads()[1],'directoryVersion'),false);assert.equal(h.$('roles-user').value,'');h.panel.destroy();
});

test('legacy or noncanonical first-page metadata never falls back or publishes any role',async()=>{
  const changes=[v=>{delete v.document.directory_page;},v=>{v.document.directory_page.after='00';},v=>{v.document.directory_page.previous='0';},v=>{v.document.directory_page.page_size='20';},v=>{v.document.directory_page.extra='private';},v=>{v.document.directory_page.row_cursors[0]='01';},v=>{v.document.directory_page.tenant_id='foreign';},v=>{v.document.roles.push(row(21));}];
  for(const change of changes){const h=harness({hooks:{'manage.roles.load':v=>{change(v);return v;}}});assert.equal(await h.panel.load('roles'),false);assert.equal(h.$('roles-rows').children.length,1);assert.equal(h.$('roles-user').value,'');frozen(h);assert.equal(h.roleLoads().length,1);h.panel.destroy();}
});

test('Next and Previous handlers rotate request and token while pinning actual sparse cursor including Previous0',async()=>{
  const h=harness();assert.equal(await h.panel.load('roles'),true);const initial=h.roleLoads()[0];h.$('roles-next').click();await turn();const next=h.roleLoads()[1];assert.deepEqual(Object.keys(next).sort(),['after','channel','clientRequestId','directoryVersion','loadToken','pageSize','target','type']);assert.equal(next.after,'200');assert.equal(next.directoryVersion,pin);assert.equal(next.loadToken,'load-'+initial.clientRequestId);assert.notEqual(next.clientRequestId,initial.clientRequestId);assert.equal(h.$('roles-rows').children.length,21);assert.doesNotMatch(h.$('roles-rows').textContent,/user-1 ·/);
  h.$('roles-previous').click();await turn();const previous=h.roleLoads()[2];assert.equal(previous.after,'0');assert.equal(previous.directoryVersion,pin);assert.equal(previous.loadToken,'load-'+next.clientRequestId);assert.notEqual(previous.clientRequestId,next.clientRequestId);assert.match(h.$('roles-version').textContent,/after 0/);assert.equal(h.$('roles-previous').disabled,true);h.panel.destroy();
});

test('accepted page preserves off-page user role and grant-revoke plus unrelated card text but resets confirmation',async()=>{
  const h=harness();await h.panel.load('roles');draft(h,{choice:'row-4',mode:'revoke'});const before=inputs(h),replaced=h.$('roles-rows').replacements;h.$('glossary-terms').value='literal other draft';h.$('retention-days').value='17';assert.equal(await h.panel.page('previous'),false);assert.equal(h.$('roles-confirm').checked,true);assert.equal(await h.panel.page('next'),true);assert.deepEqual(inputs(h),[...before.slice(0,3),false]);assert.equal(h.$('roles-rows').value,'');assert.equal(h.$('roles-user').readOnly,false);assert.equal(h.$('roles-rows').replacements,replaced+1);assert.equal(h.$('glossary-terms').value,'literal other draft');assert.equal(h.$('retention-days').value,'17');assert.match(h.$('roles-version').textContent,/版本 0，可能冲突/);assert.equal(h.requests().length,2);h.panel.destroy();
});

test('typed target arriving on the next page reconciles compound key and uses the new current row CAS',async()=>{
  const h=harness();await h.panel.load('roles');draft(h,{userId:'user-24',role:'controller',mode:'revoke'});assert.equal(await h.panel.page('next'),true);assert.equal(h.$('roles-rows').value,'row-3');assert.deepEqual(inputs(h),['user-24','controller','revoke',false]);h.$('roles-confirm').checked=true;h.$('roles-confirm').dispatch('change');assert.equal(await h.panel.save('roles'),true);const save=h.requests().at(-1);assert.equal(save.expectedVersion,124);assert.equal(save.userId,'user-24');assert.equal(save.role,'controller');assert.equal(save.revoked,true);h.panel.destroy();
});

test('off-page former selection sends expectedVersion0 rather than the old row version and conflict freezes',async()=>{
  const h=harness({hooks:{'manage.roles.save':()=>{throw problem('manage_conflict');}}});await h.panel.load('roles');draft(h,{choice:'row-0',mode:'grant'});await h.panel.page('next');h.$('roles-confirm').checked=true;h.$('roles-confirm').dispatch('change');assert.equal(await h.panel.save('roles'),false);const save=h.requests().at(-1);assert.equal(save.expectedVersion,0);assert.equal(save.userId,'user-1');assert.equal(save.role,'viewer');assert.equal(save.revoked,false);frozen(h);assert.deepEqual(inputs(h).slice(0,3),['user-1','viewer','grant']);assert.equal(h.requests().length,3);h.panel.destroy();
});

test('accepted in-flight page never blanks or resets confirmation and locks navigation Save and cross-card Load',async()=>{
  const wait=deferred();const h=harness();await h.panel.load('roles');draft(h);const before=inputs(h),rows=h.$('roles-rows').textContent,replaced=h.$('roles-rows').replacements;h.hooks['manage.roles.load']=v=>{wait.value=v;return wait.promise;};const pending=h.panel.page('next');assert.equal(h.panel.busy,true);assert.deepEqual(inputs(h),before);assert.equal(h.$('roles-rows').textContent,rows);assert.equal(h.$('roles-rows').replacements,replaced);frozen(h);assert.equal(await h.panel.page('previous'),false);assert.equal(await h.panel.page('next'),false);assert.equal(await h.panel.save('roles'),false);assert.equal(await h.panel.load('glossary'),false);assert.equal(h.requests().length,2);wait.resolve(wait.value);assert.equal(await pending,true);assert.equal(h.$('roles-confirm').checked,false);assert.equal(h.panel.busy,false);h.panel.destroy();
});

test('409 cancellation timeout and generic page failure retain validated rows and input but block until explicit Load',async()=>{
  for(const code of ['manage_conflict','manage_cancelled','manage_timeout','manage_failed','manage_reload_required']){const h=harness();await h.panel.load('roles');draft(h);const before=inputs(h),rows=h.$('roles-rows').textContent,version=h.$('roles-version').textContent;h.hooks['manage.roles.load']=()=>{throw problem(code);};assert.equal(await h.panel.page('next'),false);assert.deepEqual(inputs(h),before);assert.equal(h.$('roles-rows').textContent,rows);assert.equal(h.$('roles-version').textContent,version);frozen(h);assert.equal(await h.panel.page('next'),false);assert.equal(await h.panel.save('roles'),false);assert.equal(h.roleLoads().length,2);assert.doesNotMatch(h.$('status').textContent,/untrusted|script/);delete h.hooks['manage.roles.load'];assert.equal(await h.panel.load('roles'),true);assert.equal(h.roleLoads().at(-1).after,'0');assert.equal(h.$('roles-user').value,'');h.panel.destroy();}
});

test('continuation validates envelope new token exact scope pinned metadata and original expiry before publishing',async()=>{
  const changes=[(v,f)=>{v.clientRequestId='wrong-request-000000000';},v=>{v.sessionId='foreign';},v=>{v.tenantId='foreign';},(v,f)=>{v.loadToken=f.loadToken;},v=>{v.loadToken='short';},v=>{v.expiresAtMs+=1;},v=>{v.expiresAtMs=100000;},v=>{v.document.directory_page.version=otherPin;},v=>{v.document.directory_page.after='0';},v=>{v.document.directory_page.session_id='foreign';}];
  for(const change of changes){const h=harness();await h.panel.load('roles');draft(h);const rows=h.$('roles-rows').textContent,before=inputs(h);h.hooks['manage.roles.load']=(v,f)=>{change(v,f);return v;};assert.equal(await h.panel.page('next'),false);assert.equal(h.$('roles-rows').textContent,rows);assert.deepEqual(inputs(h),before);frozen(h);assert.equal(h.roleLoads().length,2);h.panel.destroy();}
});

test('bad final row duplicates sparse holes and cursor mismatches cannot partially replace a prior page',async()=>{
  const changes=[v=>{v.document.roles[19].revoked=true;},v=>{v.document.roles[19].version='120';},v=>{v.document.roles[19].role='owner';},v=>{v.document.roles[19]={...v.document.roles[0]};},v=>{delete v.document.roles[19];},v=>{delete v.document.directory_page.row_cursors[19];},v=>{v.document.directory_page.row_cursors[19]='9007199254740992';},v=>{v.document.directory_page.row_cursors[19]='0200';},v=>{v.document.directory_page.row_cursors[19]=v.document.directory_page.row_cursors[18];},v=>{v.document.directory_page.next='999';}];
  for(const change of changes){const h=harness();await h.panel.load('roles');draft(h);const old=h.$('roles-rows').children,replaced=h.$('roles-rows').replacements;h.hooks['manage.roles.load']=v=>{change(v);return v;};assert.equal(await h.panel.page('next'),false);assert.equal(h.$('roles-rows').children,old);assert.equal(h.$('roles-rows').replacements,replaced);assert.equal(h.$('roles-confirm').checked,true);frozen(h);h.panel.destroy();}
});

test('stable updates and typing never read while every explicit flip replaces one bounded20 page and one timer',async()=>{
  const h=harness();await h.panel.load('roles');draft(h);for(let i=0;i<8;i++){h.$('roles-user').dispatch('input');h.panel.update();}assert.equal(h.roleLoads().length,1);
  for(const direction of ['next','next','next','previous','previous','previous','next','previous']){const before=h.roleLoads().length;assert.equal(await h.panel.page(direction),true);assert.equal(h.roleLoads().length,before+1);assert.ok(h.$('roles-rows').children.length<=21);assert.equal(h.timers.size,1);}assert.equal(h.roleLoads().length,9);h.panel.destroy();assert.equal(h.timers.size,0);
});

test('page flips cannot renew original deadline and shortened expiry cannot later expand back to original cap',async()=>{
  const h=harness();await h.panel.load('roles');h.advance(10000);assert.equal(await h.panel.page('next'),true);assert.equal([...h.timers.values()][0].at,200000);h.hooks['manage.roles.load']=v=>({...v,expiresAtMs:180000});assert.equal(await h.panel.page('next'),true);assert.equal([...h.timers.values()][0].at,180000);h.hooks['manage.roles.load']=v=>({...v,expiresAtMs:190000});const rows=h.$('roles-rows').textContent;assert.equal(await h.panel.page('previous'),false);assert.equal(h.$('roles-rows').textContent,rows);frozen(h);h.advance(70000);assert.equal(h.$('roles-user').value,'');assert.equal(h.$('roles-rows').children.length,1);h.panel.destroy();
});

test('retired timer callbacks cannot drop rotated page timer or a later explicit Load capability',async()=>{
  const h=harness();await h.panel.load('roles');const first=[...h.timers.values()][0];await h.panel.page('next');const rotated=[...h.timers.values()][0];first.fn();assert.equal(h.timers.size,1);assert.equal([...h.timers.values()][0],rotated);assert.equal(h.$('roles-previous').disabled,false);h.advance(10000);await h.panel.load('roles');draft(h);const newest=[...h.timers.values()][0];h.jump(90000);first.fn();rotated.fn();assert.equal(h.timers.size,1);assert.equal([...h.timers.values()][0],newest);assert.equal(h.$('roles-user').value,'typed-target');assert.equal(await h.panel.page('next'),true);h.panel.destroy();
});

test('current authority loss clears private successor before ordinary nonce but old-account authority failures do not',async()=>{
  for(const oldAccount of [false,true])for(const code of ['manage_login_required','manage_forbidden','manage_expired','manage_permission_required','manage_scope_changed']){
    const wait=deferred(),h=harness(),snapshots=[];await h.panel.load('roles');h.hooks['manage.roles.load']=()=>wait.promise;const pending=h.panel.page('next');h.panel.cancel();delete h.hooks['manage.roles.load'];
    if(oldAccount){h.scope.authGeneration='auth-B';h.panel.update();}await h.panel.load('roles');draft(h);
    h.hooks['manage.cancel']=()=>{snapshots.push([h.$('roles-user').value,h.$('roles-rows').children.length]);return {cancelled:true};};
    wait.reject(problem(code));assert.equal(await pending,false);assert.deepEqual(snapshots,oldAccount?[]:[['',1]]);assert.equal(h.$('roles-user').value,oldAccount?'typed-target':'');assert.equal(h.$('roles-rows').children.length,oldAccount?21:1);delete h.hooks['manage.cancel'];h.panel.destroy();
  }
});

test('scope background pagehide cancel and Stop-style reset erase private page before async cancellation',async()=>{
  for(const kind of ['scope','owner','read','background','pagehide','cancel','stop']){
    const h=harness(),snapshots=[];await h.panel.load('roles');draft(h);h.hooks['manage.cancel']=()=>{snapshots.push([h.$('roles-user').value,h.$('roles-confirm').checked,h.$('roles-rows').children.length]);return deferred().promise;};
    if(kind==='scope'){h.scope.sessionId='session-B';h.panel.update();}if(kind==='owner'){h.scope.owner=false;h.panel.update();}if(kind==='read'){h.scope.read=false;h.panel.update();}if(kind==='background'){h.document.hidden=true;h.events.dispatch('visibilitychange');}if(kind==='pagehide')h.windows.dispatch('pagehide');if(kind==='cancel')h.panel.cancel();if(kind==='stop')h.panel.reset('Stop');
    assert.deepEqual(snapshots,[['',false,1]]);frozen(h);assert.equal(h.timers.size,0);h.panel.destroy();
  }
});

test('old page result and finally cannot publish replace unlock or cancel a newer pending operation',async()=>{
  for(const newScope of [false,true]){
    const old=deferred(),next=deferred(),h=harness();await h.panel.load('roles');h.hooks['manage.roles.load']=v=>{old.value=v;return old.promise;};const pending=h.panel.page('next'),oldRequest=h.roleLoads().at(-1);h.panel.cancel();
    if(newScope){h.scope.uiGeneration++;h.panel.update();}h.hooks['manage.roles.load']=v=>{next.value=v;return next.promise;};const successor=h.panel.load('roles'),newRequest=h.roleLoads().at(-1);old.resolve(old.value);assert.equal(await pending,false);assert.equal(h.panel.busy,true);assert.equal(h.$('roles-rows').children.length,1);
    const cancels=h.calls.filter(c=>c.type==='manage.cancel');assert.ok(cancels.some(c=>c.clientRequestId===oldRequest.clientRequestId&&c.loadToken===oldRequest.loadToken));assert.ok(cancels.some(c=>c.clientRequestId===oldRequest.clientRequestId&&c.loadToken===old.value.loadToken));assert.equal(cancels.some(c=>c.clientRequestId===newRequest.clientRequestId),false);next.resolve(next.value);assert.equal(await successor,true);draft(h);assert.equal(h.$('roles-user').value,'typed-target');h.panel.destroy();
  }
});

test('late response cannot outlive original cap and no writable fresh visible authority means no page attempt',async()=>{
  for(const patch of [{snapshotFresh:false},{sessionExpiryKnown:false},{sessionState:'active'},{allTracksEnded:false},{owner:false},{read:false},{idle:false},{sessionExpired:true}]){const h=harness();await h.panel.load('roles');Object.assign(h.scope,patch);h.panel.update();assert.equal(await h.panel.page('next'),false);assert.equal(h.roleLoads().length,1);h.panel.destroy();}
  const wait=deferred();const h=harness();await h.panel.load('roles');draft(h);h.hooks['manage.roles.load']=v=>{wait.value=v;return wait.promise;};const pending=h.panel.page('next');h.jump(100000);wait.resolve(wait.value);assert.equal(await pending,false);assert.equal(h.$('roles-user').value,'');assert.equal(h.$('roles-rows').children.length,1);frozen(h);h.panel.destroy();
  const reused=harness({uuid:()=> 'request-same-000000000000000'});await reused.panel.load('roles');draft(reused);assert.equal(await reused.panel.page('next'),false);assert.equal(reused.roleLoads().length,1);assert.equal(reused.$('roles-confirm').checked,true);assert.equal(reused.$('roles-next').disabled,false);reused.panel.destroy();
});

test('verified Save and uncertain POST retain read-only display but disable page navigation without hidden GET',async()=>{
  for(const malformed of [false,true]){const h=harness();await h.panel.load('roles');draft(h,{choice:'row-2',mode:'revoke'});const rows=h.$('roles-rows').textContent;if(malformed)h.hooks['manage.roles.save']=v=>{v.document.role.revoked=1;return v;};assert.equal(await h.panel.save('roles'),!malformed);const save=h.requests().at(-1);assert.equal(save.expectedVersion,103);assert.equal(save.revoked,true);assert.deepEqual(Object.keys(save).sort(),['channel','clientRequestId','confirmed','expectedVersion','loadToken','revoked','role','target','type','userId']);assert.equal(h.$('roles-rows').textContent,rows);frozen(h);assert.equal(await h.panel.page('next'),false);assert.equal(await h.panel.save('roles'),false);assert.equal(h.roleLoads().length,1);assert.equal(h.requests().length,2);h.panel.destroy();}
});

test('other cards keep original explicit load and save shapes while cross-card Load removes role navigation',async()=>{
  for(const card of ['glossary','retention']){const h=harness();await h.panel.load('roles');draft(h);assert.equal(await h.panel.load(card),true);assert.equal(h.$('roles-user').value,'');assert.equal(h.$('roles-rows').children.length,1);assert.equal(await h.panel.page('next'),false);const load=h.requests().at(-1);assert.deepEqual(Object.keys(load).sort(),['channel','clientRequestId','target','type']);if(card==='glossary'){h.$('glossary-mode').value='override';h.$('glossary-mode').dispatch('change');h.$('glossary-terms').value='';}else h.$('retention-days').value='14';assert.equal(await h.panel.save(card),true);const save=h.requests().at(-1);for(const field of ['pageSize','after','directoryVersion'])assert.equal(Object.hasOwn(save,field),false);assert.equal(h.requests().length,3);assert.equal(h.$('roles-next').disabled,true);h.panel.destroy();}
});
