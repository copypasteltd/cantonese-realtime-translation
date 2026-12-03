import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash,webcrypto,randomUUID} from 'node:crypto';
import {readFile} from 'node:fs/promises';
import {createExportPanel} from '../../apps/chrome-extension/src/export-panel.mjs';

const deferred=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});return {promise,resolve,reject};};
const turn=()=>new Promise(resolve=>setImmediate(resolve));
const sha=bytes=>createHash('sha256').update(bytes).digest('hex');
const mime={txt:'text/plain',json:'application/json',srt:'application/x-subrip',vtt:'text/vtt'};
const baseScope=()=>({authenticated:true,base:'https://captions.example.test',authGeneration:'account-A',uiGeneration:0,tenantId:'tenant-A',sessionId:'session-A',read:true,export:true,idle:true});
class Node {
  constructor(tag){this.tagName=tag.toUpperCase();this.children=[];this.listeners=new Map();this.disabled=false;this._value='';this._text='';}
  set innerHTML(_value){throw Error('innerHTML forbidden');}get innerHTML(){throw Error('innerHTML forbidden');}
  set textContent(value){assert.equal(typeof value,'string');this._text=value;}get textContent(){return this._text;}
  set value(value){this._value=this.tagName==='SELECT'&&!this.children.some(child=>child.value===value)?'':value;}get value(){return this._value;}
  append(node){this.children.push(node);}
  addEventListener(type,fn){if(!this.listeners.has(type))this.listeners.set(type,new Set());this.listeners.get(type).add(fn);}
  removeEventListener(type,fn){this.listeners.get(type)?.delete(fn);}
  dispatch(type){for(const fn of this.listeners.get(type)||[])fn({preventDefault(){}});}
}
function harness({bytes=new TextEncoder().encode('私人授权定稿 <script>never preview</script>'),chunkSize=32768,fsa=true,crypto:cryptoOverride,scope=baseScope(),hooks={}}={}){
  let now=100000,blocked=false,id=0;
  const nodes=new Map(['export-format','export-edition','export-prepare','export-save','export-cancel','export-metadata','export-status','export-warning'].map(name=>[name,new Node(name.endsWith('format')||name.endsWith('edition')?'select':'p')]));
  const calls=[],events=[],busy=[],pickers=[],writes=[],references=[],anchors=[],blobs=[],created=[],revoked=[],timers=new Map(),records=new Map();
  let closes=0,aborts=0,createWritables=0;
  const document={getElementById:name=>nodes.get(name),createElement(tag){assert.ok(['option','a'].includes(tag));const node=new Node(tag);if(tag==='a'){anchors.push(node);node.click=()=>{events.push('anchor');hooks.anchor?.(node);};}return node;}};
  const window={setTimeout(fn,delay){assert.equal(delay,1000);timers.set(++id,fn);return id;},clearTimeout(key){timers.delete(key);}};
  const URL={createObjectURL(blob){assert.equal(created.length-revoked.length,0,'at most one live object URL');created.push(blob);return 'blob:fixture-'+created.length;},revokeObjectURL(value){revoked.push(value);}};
  const Blob=class {constructor(parts,options){this.bytes=Uint8Array.from(parts[0]);this.type=options.type;blobs.push(this);}};
  const writer={async write(value){events.push('write');references.push(value);writes.push(Uint8Array.from(value));if(hooks.write)await hooks.write(value);},async close(){events.push('close');closes++;if(hooks.close)await hooks.close();},async abort(){events.push('abort');aborts++;}};
  const handle={async createWritable(){events.push('createWritable');createWritables++;return hooks.createWritable?await hooks.createWritable(writer):writer;}};
  const picker=options=>{events.push('picker');pickers.push(options);return hooks.picker?hooks.picker(handle):Promise.resolve(handle);};
  const crypto=cryptoOverride??{randomUUID,subtle:{async digest(name,value){events.push('digest');references.push(value);return hooks.digest?hooks.digest(name,value):webcrypto.subtle.digest(name,value);}}};
  function meta(fields){return {receiptId:randomUUID(),clientRequestId:fields.clientRequestId,sessionId:scope.sessionId,tenantId:scope.tenantId,format:fields.format,edition:fields.edition,mime:mime[fields.format],filename:'transcript-'+scope.sessionId+'-'+fields.edition+'.'+fields.format,bytes:bytes.length,payloadSha256:sha(bytes),resultVersion:'b'.repeat(64),expiresAtMs:now+60000};}
  function result(type,fields){
    if(type==='export.prepare'){const value=meta(fields);records.set(fields.clientRequestId,value);return value;}
    const value=records.get(fields.clientRequestId);
    if(type==='export.cancel')return {cancelled:true};
    assert.ok(value,'active worker receipt');assert.equal(fields.receiptId,value.receiptId);
    const permitId='permit_0123456789abcdef';
    if(type==='export.authorize')return {receiptId:value.receiptId,permitId,authorizedUntilMs:now+5000};
    assert.equal(fields.permitId,permitId);
    if(type==='export.chunk'){const chunk=bytes.subarray(fields.offset,fields.offset+chunkSize),nextOffset=fields.offset+chunk.length;return {receiptId:value.receiptId,permitId,offset:fields.offset,nextOffset,totalBytes:bytes.length,base64:Buffer.from(chunk).toString('base64'),done:nextOffset===bytes.length};}
    if(type==='export.commit'){const {clientRequestId,expiresAtMs,...final}=value;return {...final,permitId,authorizedUntilMs:now+5000};}
    throw Error('unexpected message');
  }
  async function send(type,fields){
    const names={'export.prepare':['clientRequestId','format','edition'],'export.authorize':['clientRequestId','receiptId'],'export.chunk':['clientRequestId','receiptId','permitId','offset'],'export.commit':['clientRequestId','receiptId','permitId'],'export.cancel':['clientRequestId',...(Object.hasOwn(fields,'receiptId')?['receiptId']:[])]}[type];
    assert.deepEqual(Object.keys(fields).sort(),names.sort());assert.match(fields.clientRequestId,/^[A-Za-z0-9_-]{16,128}$/);
    calls.push({type,...structuredClone(fields)});events.push(type);
    const value=result(type,fields);return hooks[type]?await hooks[type](value,fields):value;
  }
  const panel=createExportPanel({document,window,send,getScope:()=>scope,isBlocked:()=>blocked,onBusyChange:value=>busy.push(value),clock:()=>now,crypto,URL,Blob,saveFilePicker:fsa?picker:null});
  return {panel,nodes,document,window,calls,events,busy,pickers,writes,references,anchors,blobs,created,revoked,timers,records,hooks,$:name=>nodes.get('export-'+name),setScope(patch){Object.assign(scope,patch);},setNow(value){now=value;},setBlocked(value){blocked=value;},get closes(){return closes;},get aborts(){return aborts;},get createWritables(){return createWritables;}};
}
const noDownload=h=>{assert.equal(h.createWritables,0);assert.equal(h.writes.length,0);assert.equal(h.anchors.length,0);assert.equal(h.created.length,0);};

test('mount is metadata-only, supports legacy DOM options and no-op missing controls',async()=>{
  const h=harness();assert.deepEqual(h.$('format').children.map(n=>n.value),['txt','json','srt','vtt']);assert.deepEqual(h.$('edition').children.map(n=>n.value),['machine','reviewed']);assert.equal(h.$('prepare').disabled,false);assert.equal(h.$('save').disabled,true);assert.equal(h.calls.length,0);noDownload(h);
  const absent=createExportPanel({document:{getElementById:()=>null}});assert.equal(await absent.prepare(),false);absent.reset();absent.destroy();h.panel.destroy();
});
test('prepare requires authenticated read/export and idle scope, not unavailable authExpiresAt',async()=>{
  for(const patch of [{authenticated:false},{read:false},{export:false},{idle:false},{sessionId:null},{tenantId:null},{sessionId:'bad\n'}]){const h=harness({scope:{...baseScope(),...patch}});assert.equal(await h.panel.prepare(),false);assert.equal(h.calls.length,0);h.panel.destroy();}
  const h=harness();h.setBlocked(true);assert.equal(await h.panel.prepare(),false);h.setBlocked(false);assert.equal(await h.panel.prepare(),true);h.panel.destroy();
});
test('prepare sends exact nonce fields and only renders allowlisted metadata, never raw body',async()=>{
  const h=harness({hooks:{'export.prepare':value=>({...value,title:'<img src=x onerror=bad()>',path:'../../evil',body:'DO NOT DISPLAY'})}});assert.equal(await h.panel.prepare(),true);assert.equal(h.calls[0].type,'export.prepare');assert.match(h.calls[0].clientRequestId,/^[A-Za-z0-9_-]{16,128}$/);assert.match(h.$('metadata').textContent,/transcript-session-A-machine.txt/);assert.doesNotMatch(h.$('metadata').textContent,/onerror|DO NOT DISPLAY|never preview|evil/);assert.equal(h.$('save').disabled,false);noDownload(h);h.panel.destroy();
});
test('all format and edition combinations use exact browser filename and MIME types',async()=>{
  for(const format of Object.keys(mime))for(const edition of ['machine','reviewed']){const h=harness();h.$('format').value=format;h.$('edition').value=edition;await h.panel.prepare();assert.equal(await h.panel.save(),true);assert.deepEqual(h.pickers[0],{suggestedName:'transcript-session-A-'+edition+'.'+format,excludeAcceptAllOption:true,types:[{description:format==='vtt'?'WebVTT':format.toUpperCase(),accept:{[mime[format]]:['.'+format]}}]});h.panel.destroy();}
});
test('FSA picker invocation is synchronous, before authorization, and cancellation writes nothing',async()=>{
  const wait=deferred(),h=harness({hooks:{picker:()=>wait.promise}});await h.panel.prepare();const pending=h.panel.save();assert.equal(h.events.at(-1),'picker');assert.equal(h.calls.some(c=>c.type==='export.authorize'),false);wait.reject(Object.assign(Error('<script>secret</script>'),{name:'AbortError'}));assert.equal(await pending,false);noDownload(h);assert.doesNotMatch(h.$('status').textContent,/script|secret/);h.panel.destroy();
});
test('FSA reassembles sequential small slices, verifies digest before commit, and wipes buffers',async()=>{
  const bytes=new TextEncoder().encode('ABCDEF'.repeat(7000)),h=harness({bytes,chunkSize:777});await h.panel.prepare();assert.equal(await h.panel.save(),true);const offsets=h.calls.filter(c=>c.type==='export.chunk').map(c=>c.offset);assert.deepEqual(offsets,Array.from({length:Math.ceil(bytes.length/777)},(_,i)=>i*777));assert.ok(h.events.indexOf('digest')<h.events.indexOf('export.commit'));assert.ok(h.events.indexOf('export.commit')<h.events.indexOf('createWritable'));assert.deepEqual(h.writes[0],bytes);assert.equal(h.closes,1);assert.equal(h.aborts,0);assert.ok(h.references.every(ref=>ref.every(byte=>byte===0)));assert.equal(h.$('metadata').textContent,'');h.panel.destroy();
});
test('empty payload uses one offset-zero done chunk and independent empty SHA-256',async()=>{
  const h=harness({bytes:new Uint8Array()});await h.panel.prepare();assert.equal(await h.panel.save(),true);assert.equal(h.calls.filter(c=>c.type==='export.chunk').length,1);assert.equal(h.writes[0].length,0);assert.equal(h.closes,1);h.panel.destroy();
});
test('malformed or oversized prepare metadata fails closed without file access',async()=>{
  for(const patch of [{bytes:8388609},{bytes:-1},{bytes:1.5},{bytes:NaN},{filename:'../../evil.txt'},{mime:'text/html'},{sessionId:'other'},{tenantId:'other'},{clientRequestId:'bad'},{receiptId:'short'},{receiptId:'a'.repeat(16)+'\n'},{payloadSha256:'a'.repeat(64)+'\n'},{payloadSha256:'A'.repeat(64)},{resultVersion:'bad'},{expiresAtMs:Infinity},{expiresAtMs:160001},{expiresAtMs:100000}]){const h=harness({hooks:{'export.prepare':value=>({...value,...patch})}});assert.equal(await h.panel.prepare(),false,JSON.stringify(patch));noDownload(h);assert.equal(h.$('metadata').textContent,'');assert.equal(h.$('prepare').disabled,false);h.panel.destroy();}
});
test('strict base64 rejects whitespace, alphabet, noncanonical padding and oversized decoded chunk',async()=>{
  for(const base64 of ['Y Q==','YQ==\n','YQ--','YQ=','YR==','éééé',Buffer.alloc(32769).toString('base64')]){const h=harness({hooks:{'export.chunk':value=>({...value,base64})}});await h.panel.prepare();assert.equal(await h.panel.save(),false);assert.equal(h.calls.some(c=>c.type==='export.commit'),false);noDownload(h);h.panel.destroy();}
});
test('chunk holes, duplicates, total/permit/receipt mismatch, incorrect done and zero progress fail closed',async()=>{
  for(const patch of [{offset:1},{nextOffset:1},{nextOffset:NaN},{totalBytes:99},{receiptId:'other'},{permitId:'other'},{done:false},{done:'true'},{base64:'',nextOffset:0,done:false}]){const h=harness({hooks:{'export.chunk':value=>({...value,...patch})}});await h.panel.prepare();assert.equal(await h.panel.save(),false);assert.equal(h.calls.some(c=>c.type==='export.commit'),false);noDownload(h);h.panel.destroy();}
  const h=harness({bytes:new Uint8Array(40000),hooks:{'export.chunk':value=>value.offset?{...value,offset:0}:value}});await h.panel.prepare();assert.equal(await h.panel.save(),false);noDownload(h);h.panel.destroy();
});
test('hash mismatch rejects before commit; resultVersion is not treated as payload SHA',async()=>{
  const h=harness({hooks:{'export.prepare':value=>({...value,payloadSha256:'b'.repeat(64)})}});await h.panel.prepare();assert.equal(await h.panel.save(),false);assert.equal(h.calls.some(c=>c.type==='export.commit'),false);noDownload(h);assert.ok(h.references.every(ref=>ref.every(byte=>byte===0)));h.panel.destroy();
});
test('final commit must match every prepared field and a live at-most-five-second deadline',async()=>{
  for(const patch of [{receiptId:'other'},{permitId:'other'},{sessionId:'other'},{tenantId:'other'},{format:'vtt'},{edition:'reviewed'},{mime:'text/html'},{filename:'evil.txt'},{bytes:100},{payloadSha256:'c'.repeat(64)},{resultVersion:'c'.repeat(64)},{authorizedUntilMs:100000},{authorizedUntilMs:105001},{authorizedUntilMs:Infinity}]){const h=harness({hooks:{'export.commit':value=>({...value,...patch})}});await h.panel.prepare();assert.equal(await h.panel.save(),false,JSON.stringify(patch));noDownload(h);h.panel.destroy();}
});
test('authorize requires matching receipt, safe permit and bounded current deadline',async()=>{
  for(const patch of [{receiptId:'other'},{permitId:'short'},{permitId:'a'.repeat(16)+'\n'},{authorizedUntilMs:100000},{authorizedUntilMs:105001},{authorizedUntilMs:Infinity}]){const h=harness({hooks:{'export.authorize':value=>({...value,...patch})}});await h.panel.prepare();assert.equal(await h.panel.save(),false);assert.equal(h.calls.some(c=>c.type==='export.chunk'),false);noDownload(h);h.panel.destroy();}
});
test('scope loss across picker, authorize, chunk, digest and commit never invokes a writer',async()=>{
  for(const phase of ['picker','export.authorize','export.chunk','digest','export.commit']){const h=harness();if(phase==='picker')h.hooks.picker=handle=>{h.setScope({authGeneration:'new'});return handle;};else if(phase==='digest')h.hooks.digest=async(name,bytes)=>{const result=await webcrypto.subtle.digest(name,bytes);h.setScope({tenantId:'new'});return result;};else h.hooks[phase]=value=>{h.setScope({sessionId:'new'});return value;};await h.panel.prepare();assert.equal(await h.panel.save(),false,phase);noDownload(h);h.panel.destroy();}
});
test('deadline/scope change after createWritable or write aborts and never closes',async()=>{
  for(const stage of ['createWritable','write'])for(const reason of ['scope','deadline']){const h=harness();h.hooks[stage]=writer=>{if(reason==='scope')h.setScope({uiGeneration:1});else h.setNow(105000);return writer;};await h.panel.prepare();assert.equal(await h.panel.save(),false);assert.equal(h.closes,0);assert.equal(h.aborts,1);assert.equal(h.writes.length,stage==='write'?1:0);assert.ok(h.references.every(ref=>ref.every(byte=>byte===0)));h.panel.destroy();}
});
test('cancel and old deferred prepare cannot clear a successor receipt or busy owner',async()=>{
  const first=deferred(),second=deferred(),h=harness();let count=0;h.hooks['export.prepare']=value=>++count===1?first.promise.then(()=>value):second.promise.then(()=>value);
  const old=h.panel.prepare();const oldId=h.calls[0].clientRequestId;assert.equal(h.panel.busy,true);h.panel.cancel();assert.equal(h.panel.busy,false);const next=h.panel.prepare();const nextId=h.calls.find(c=>c.type==='export.prepare'&&c.clientRequestId!==oldId).clientRequestId;first.resolve();assert.equal(await old,false);assert.equal(h.panel.busy,true);assert.equal(h.$('save').disabled,true);assert.ok(h.calls.filter(c=>c.type==='export.cancel').every(c=>c.clientRequestId===oldId));second.resolve();assert.equal(await next,true);assert.equal(h.panel.busy,false);assert.equal(h.$('save').disabled,false);assert.notEqual(oldId,nextId);h.panel.destroy();
});
test('cancel during delayed write aborts synchronously and late completion cannot unlock new work',async()=>{
  const wait=deferred(),started=deferred(),h=harness({hooks:{write:()=>{started.resolve();return wait.promise;}}});await h.panel.prepare();const old=h.panel.save();await started.promise;h.panel.cancel();assert.equal(h.aborts,1);const nextWait=deferred();h.hooks['export.prepare']=value=>nextWait.promise.then(()=>value);const next=h.panel.prepare();assert.equal(h.panel.busy,true);wait.resolve();assert.equal(await old,false);assert.equal(h.panel.busy,true);assert.equal(h.closes,0);nextWait.resolve();await next;h.panel.destroy();
});
test('same identity polling preserves receipt; each identity dimension, permissions and expiration invalidate',async()=>{
  const h=harness();await h.panel.prepare();h.panel.update();h.panel.update();assert.equal(h.$('save').disabled,false);assert.equal(h.calls.filter(c=>c.type==='export.cancel').length,0);h.panel.destroy();
  for(const patch of [{authenticated:false},{base:'https://other.test'},{authGeneration:'other'},{uiGeneration:1},{tenantId:'other'},{sessionId:'other'},{read:false},{export:false},{idle:false}]){const item=harness();await item.panel.prepare();item.setScope(patch);item.panel.update();assert.equal(item.$('save').disabled,true);assert.equal(item.$('metadata').textContent,'');item.panel.destroy();}
  const expired=harness();await expired.panel.prepare();expired.setNow(160000);assert.equal(await expired.panel.save(),false);assert.equal(expired.pickers.length,0);expired.panel.destroy();
});
test('Blob fallback runs only on explicit Save, uses fixed name and delayed TTL revocation',async()=>{
  const h=harness({fsa:false});await h.panel.prepare();noDownload(h);assert.match(h.$('warning').textContent,/浏览器选择文件夹或提示/);assert.match(h.$('warning').textContent,/可能不阻止覆盖/);assert.equal(await h.panel.save(),true);assert.equal(h.pickers.length,0);assert.equal(h.anchors[0].download,'transcript-session-A-machine.txt');assert.equal(h.blobs[0].type,'text/plain');assert.equal(h.revoked.length,0);assert.ok(h.events.indexOf('export.commit')<h.events.indexOf('anchor'));assert.equal(h.timers.size,1);[...h.timers.values()][0]();assert.deepEqual(h.revoked,['blob:fixture-1']);assert.equal(h.timers.size,0);h.panel.destroy();
});
test('fallback never accumulates URLs and destroy/reset revokes and cancels without extra window listeners',async()=>{
  const h=harness({fsa:false});await h.panel.prepare();await h.panel.save();await h.panel.prepare();assert.equal(h.revoked.length,1);await h.panel.save();assert.equal(h.created.length,2);h.panel.destroy();assert.equal(h.revoked.length,2);assert.equal(h.timers.size,0);assert.ok([...h.nodes.values()].every(node=>[...node.listeners.values()].every(set=>set.size===0)));assert.equal(await h.panel.prepare(),false);
});
test('errors remain generic, metadata XSS is rejected and unsupported nonce generation sends nothing',async()=>{
  const secret='<img src=x onerror=exfiltrate()> private secret';const h=harness({hooks:{'export.prepare':()=>{throw Error(secret);}}});assert.equal(await h.panel.prepare(),false);assert.doesNotMatch(h.$('status').textContent,/onerror|private secret/);h.panel.destroy();
  const weak=harness({crypto:{randomUUID:()=>'<script>unsafe</script>'}});assert.equal(await weak.panel.prepare(),false);assert.equal(weak.calls.length,0);weak.panel.destroy();
  const html=await readFile(new URL('../../apps/chrome-extension/src/sidepanel.html',import.meta.url),'utf8'),source=await readFile(new URL('../../apps/chrome-extension/src/export-panel.mjs',import.meta.url),'utf8');assert.match(html,/id="export-status" role="status" aria-live="polite"/);assert.doesNotMatch(source,/innerHTML|chrome\.downloads|clipboard|localStorage|sessionStorage|console\./);assert.equal(source.includes("addEventListener('pagehide'"),false);
});
