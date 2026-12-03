/** Real Worker controller + exact runtime routing; synthetic bytes/fetch/Chrome only. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createWorkerController} from '../../apps/chrome-extension/src/worker-core.mjs';
import {message,installMessageHandler,validMessage} from '../../apps/chrome-extension/src/messages.mjs';

const base='https://caption.example.test';
const clientA='request-client-A-000000000000';
const clientB='request-client-B-000000000000';
const deferred=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});return{promise,resolve,reject};};
const area=initial=>{const data=structuredClone(initial);return{data,get:async key=>({[key]:structuredClone(data[key])}),set:async values=>Object.assign(data,structuredClone(values)),remove:async key=>{delete data[key];}};};
const rights=()=>({read:true,capture:true,control:true,owner:true,export:true,edit:true});
const mime={txt:'text/plain',json:'application/json',srt:'application/x-subrip',vtt:'text/vtt'};
function harness(){
 const auth={base,token:'fixture-private-bearer',expiresAt:Date.now()+600000,generation:'auth-generation-A',userId:'owner-A',tenantId:'tenant-A',workspace:{id:'tenant-A',name:'Fixture',role:'org_admin'}};
 const selected={id:'session-A',title:'Untrusted / path title',state:'idle',completed:true,permissions:rights(),base,authGeneration:auth.generation,createdByExtension:false};
 const session=area({captionAuth:auth,captionSelectedSession:selected}),local=area({captionSettings:{base}});
 const h={session,local,log:[],body:new TextEncoder().encode('合成导出内容；非实际字幕。'),intercept:null,permitted:true,active:false};
 h.snapshot={id:selected.id,tenant_id:auth.tenantId,owner_id:auth.userId,title:selected.title,state:'idle',completed:true,version:4,expires_at:null,permissions:rights(),tracks:[],segments:[]};
 const runtime={id:'fixture-extension',getURL:path=>'chrome-extension://fixture-extension/'+path,getContexts:async()=>h.active?[{}]:[],sendMessage:async()=>({ok:true,data:{sources:h.active?[{source:'mic',state:'capturing'}]:[],events:[],drainConfirmed:true}})};
 h.chrome={runtime,storage:{session,local},permissions:{contains:async()=>h.permitted},offscreen:{closeDocument:async()=>{h.active=false;}},tabs:{query:async()=>[{id:1}]}};
 h.fetcher=async(url,options)=>{
  const request={url,options,path:new URL(url).pathname};h.log.push(request);
  if(h.intercept){const value=await h.intercept(request);if(value!==undefined)return value;}
  const bearer=options.headers?.Authorization;
  if(bearer!=='Bearer '+h.session.data.captionAuth?.token)return Response.json({error:{code:'invalid_auth'}},{status:401});
  if(request.path==='/v1/workspaces')return Response.json({workspaces:[h.session.data.captionAuth.workspace],active_tenant_id:h.session.data.captionAuth.tenantId});
  if(request.path.endsWith('/transcript/export')){
   const format=new URL(url).searchParams.get('format');
   return new Response(h.body,{headers:{'Content-Type':mime[format]+'; charset=utf-8','Content-Length':String(h.body.length),'X-Result-Version':'a'.repeat(64),'Cache-Control':'no-store','Content-Disposition':'attachment; filename="../../do-not-trust.txt"'}});
  }
  if(request.path==='/v1/sessions/session-A')return Response.json(h.snapshot);
  throw new Error('Unexpected fixture request '+request.path);
 };
 h.controller=createWorkerController(h.chrome,h.fetcher);h.request=(type,fields={})=>h.controller.handle(message('worker',type,fields));return h;
}
const prepare=(h,id=clientA,format='txt',edition='machine')=>h.request('export.prepare',{clientRequestId:id,format,edition});
async function transfer(h,meta){
 const auth=await h.request('export.authorize',{clientRequestId:meta.clientRequestId,receiptId:meta.receiptId});
 const bytes=[];let offset=0,done=false;
 do{
  const row=await h.request('export.chunk',{clientRequestId:meta.clientRequestId,receiptId:meta.receiptId,permitId:auth.permitId,offset});
  assert.equal(row.offset,offset);assert.equal(row.totalBytes,meta.bytes);assert.ok(row.nextOffset-offset<=32768);
  bytes.push(Buffer.from(row.base64,'base64'));offset=row.nextOffset;done=row.done;
 }while(!done);
 return {auth,bytes:Buffer.concat(bytes),offset};
}

test('all eight explicit combinations expose metadata only; payload and result-version have independent hashes',async()=>{
 for(const format of Object.keys(mime))for(const edition of ['machine','reviewed']){
  const h=harness(),meta=await prepare(h,clientA,format,edition);
  assert.equal(meta.filename,'transcript-session-A-'+edition+'.'+format);assert.equal(meta.mime,mime[format]);
  assert.equal(meta.resultVersion,'a'.repeat(64));assert.equal(meta.bytes,h.body.length);
  assert.match(meta.payloadSha256,/^[a-f0-9]{64}$/);assert.notEqual(meta.payloadSha256,meta.resultVersion);
  const printable=JSON.stringify(meta);for(const secret of ['fixture-private-bearer','合成导出内容','Untrusted','../../'])assert.ok(!printable.includes(secret));
  assert.ok(!JSON.stringify(h.session.data).includes('合成导出内容'));assert.ok(!JSON.stringify(h.local.data).includes('合成导出内容'));
  assert.equal(h.log.filter(row=>row.path.endsWith('/transcript/export')).length,1);
  await h.request('export.cancel',{clientRequestId:clientA,receiptId:meta.receiptId});
 }
});

test('sequential bounded chunks reproduce exact bytes and commit consumes the one-shot receipt',async()=>{
 const h=harness();h.body=new TextEncoder().encode('合成'.repeat(21000));
 const meta=await prepare(h),{auth,bytes}=await transfer(h,meta);assert.deepEqual(bytes,Buffer.from(h.body));
 const before=h.log.filter(row=>row.path==='/v1/sessions/session-A').length;
 const committed=await h.request('export.commit',{clientRequestId:clientA,receiptId:meta.receiptId,permitId:auth.permitId});
 assert.equal(committed.bytes,meta.bytes);assert.equal(committed.payloadSha256,meta.payloadSha256);assert.ok(committed.authorizedUntilMs>Date.now());
 assert.ok(h.log.filter(row=>row.path==='/v1/sessions/session-A').length>before,'final fresh authorization');
 await assert.rejects(h.request('export.chunk',{clientRequestId:clientA,receiptId:meta.receiptId,permitId:auth.permitId,offset:0}));
 assert.equal(h.chrome.downloads,undefined);
});

test('revocation between transfer and commit prevents final save authorization without returning body',async()=>{
 const h=harness(),meta=await prepare(h),{auth}=await transfer(h,meta);
 h.snapshot.permissions={...rights(),export:false};
 await assert.rejects(h.request('export.commit',{clientRequestId:clientA,receiptId:meta.receiptId,permitId:auth.permitId}));
 assert.ok(!JSON.stringify(h.session.data).includes('合成导出内容'));
});

test('worker restart loses receipt and permits instead of restoring content from storage',async()=>{
 const h=harness(),meta=await prepare(h),authorization=await h.request('export.authorize',{clientRequestId:clientA,receiptId:meta.receiptId});
 const restarted=createWorkerController(h.chrome,h.fetcher);
 await assert.rejects(restarted.handle(message('worker','export.chunk',{clientRequestId:clientA,receiptId:meta.receiptId,permitId:authorization.permitId,offset:0})));
 assert.ok(!JSON.stringify(h.session.data).includes(meta.receiptId));
 await h.request('export.cancel',{clientRequestId:clientA,receiptId:meta.receiptId});
});

test('an old cancellation cannot erase a later prepared request or steal its client capability',async()=>{
 const h=harness(),old=await prepare(h);await h.request('export.cancel',{clientRequestId:clientA,receiptId:old.receiptId});
 const next=await prepare(h,clientB);
 await h.request('export.cancel',{clientRequestId:clientA,receiptId:old.receiptId});
 const authorization=await h.request('export.authorize',{clientRequestId:clientB,receiptId:next.receiptId});assert.ok(authorization.permitId);
 await assert.rejects(h.request('export.chunk',{clientRequestId:clientA,receiptId:next.receiptId,permitId:authorization.permitId,offset:0}));
 await h.request('export.cancel',{clientRequestId:clientB,receiptId:next.receiptId});
});

test('export is a strict sidepanel capability, not offscreen/content/external or arbitrary API routing',async()=>{
 let listener,called=0;const h=harness();
 installMessageHandler({...h.chrome.runtime,onMessage:{addListener:fn=>{listener=fn;}}},'worker',value=>value.type==='track.renew'?'offscreen.html':'sidepanel.html',()=>{called++;return null;});
 const request=message('worker','export.prepare',{clientRequestId:clientA,format:'txt',edition:'machine'});
 assert.equal(validMessage(request,'worker'),true);
 for(const sender of [{id:'other',url:h.chrome.runtime.getURL('sidepanel.html')},{id:h.chrome.runtime.id,url:h.chrome.runtime.getURL('offscreen.html')},{id:h.chrome.runtime.id,url:h.chrome.runtime.getURL('sidepanel.html'),tab:{id:1}},{id:h.chrome.runtime.id,url:h.chrome.runtime.getURL('sidepanel.html?fake=1')}])assert.equal(listener(request,sender,()=>{}),false);
 assert.equal(called,0);assert.equal(listener(request,{id:h.chrome.runtime.id,url:h.chrome.runtime.getURL('sidepanel.html')},()=>{}),true);
 await Promise.resolve();assert.equal(called,1);
 for(const fields of [{clientRequestId:clientA,format:'txt',edition:'machine',path:'/private'},{clientRequestId:clientA,format:'html',edition:'machine'},{clientRequestId:clientA+'\n',format:'txt',edition:'machine'}])assert.equal(validMessage(message('worker','export.prepare',fields),'worker'),false);
});

test('out-of-order, cross-receipt and premature commit requests cannot mint terminal authorization',async()=>{
 const h=harness();h.body=new Uint8Array(50000).fill(65);const meta=await prepare(h),auth=await h.request('export.authorize',{clientRequestId:clientA,receiptId:meta.receiptId});
 await assert.rejects(h.request('export.chunk',{clientRequestId:clientA,receiptId:meta.receiptId,permitId:auth.permitId,offset:32768}));
 await assert.rejects(h.request('export.commit',{clientRequestId:clientA,receiptId:meta.receiptId,permitId:auth.permitId}));
 await h.request('export.cancel',{clientRequestId:clientA,receiptId:meta.receiptId});
});

test('current401 is status-first even for malformed body; a prior credential cannot remove replacement auth',async()=>{
 const h=harness();h.intercept=async req=>req.path.endsWith('/transcript/export')?new Response('not JSON;private backend text',{status:401}):undefined;
 await assert.rejects(prepare(h));assert.equal(h.session.data.captionAuth,undefined);
 const other=harness(),gate=deferred();let entered;
 const start=new Promise(resolve=>{entered=resolve;});
 other.intercept=async req=>{if(req.path.endsWith('/transcript/export')){entered();return gate.promise;}};
 const request=prepare(other);const rejected=assert.rejects(request);await start;
 other.session.data.captionAuth={...other.session.data.captionAuth,token:'replacement-token',generation:'auth-generation-B'};
 gate.resolve(new Response('old401',{status:401}));await rejected;
 assert.equal(other.session.data.captionAuth.token,'replacement-token');
});

test('MV3 export adds no privileged downloads, clipboard, content or external capability',async()=>{
 const manifest=JSON.parse(await readFile(new URL('../../apps/chrome-extension/src/manifest.json',import.meta.url),'utf8'));
 assert.deepEqual(manifest.permissions,['tabCapture','offscreen','storage','sidePanel']);
 for(const key of ['content_scripts','externally_connectable','web_accessible_resources'])assert.equal(manifest[key],undefined);
 assert.ok(!manifest.permissions.includes('downloads'));assert.ok(!manifest.permissions.includes('clipboardWrite'));
});
