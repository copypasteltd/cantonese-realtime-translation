import test from 'node:test';
import assert from 'node:assert/strict';
import {ManagementClient,isSessionOwner,isWorkspaceAdmin,managementScope} from '../../apps/web/src/management-client.mjs';
const ctx=(session='s',user='u')=>({viewer:false,user:{id:user},tenant:{id:'t'},session:{id:session,owner_id:user,tenant_id:'t',permissions:{owner:true,read:true,capture:true}},selection:1,workspaceRole:'org_admin',captureBusy:false,actionBusy:false});
const gate=c=>isSessionOwner(c)&&!c.captureBusy;
const deferred=()=>{let resolve,reject;const promise=new Promise((ok,no)=>{resolve=ok;reject=no;});return {promise,resolve,reject};};
test('management access is owner/workspace scoped and viewer denies all',()=>{
 assert.equal(isSessionOwner(ctx()),true);assert.equal(isWorkspaceAdmin(ctx()),true);
 assert.equal(isSessionOwner({...ctx(),viewer:true}),false);assert.equal(isWorkspaceAdmin({...ctx(),viewer:true}),false);
 assert.equal(isSessionOwner({...ctx(),tenant:{id:'other'}}),false);assert.equal(isSessionOwner({...ctx(),session:{...ctx().session,permissions:{owner:false}}}),false);
 assert.notEqual(managementScope(ctx('a')),managementScope(ctx('b')));
});
test('scope change aborts old request and suppresses stale success even if fetch ignores cancellation',async()=>{
 const wait=deferred(),events=[],calls=[];const client=new ManagementClient(async(p,o)=>{calls.push(o);return wait.promise;});client.setContext(ctx('a'));
 const pending=client.run('load',gate,request=>request('/v1/sessions/a'),r=>events.push(r));
 client.setContext(ctx('b'));assert.equal(calls[0].signal.aborted,true);wait.resolve({private:'A'});assert.equal(await pending,undefined);assert.deepEqual(events,[]);
});
test('account/logout invalidates old errors and subsequent requests in multi-step operation',async()=>{
 const wait=deferred();let calls=0;const client=new ManagementClient(async()=>{calls++;return wait.promise;});client.setContext(ctx());
 const pending=client.run('read',gate,async request=>{await request('/v1/sessions/s');return request('/v1/sessions/s/roles');});
 client.setContext({viewer:false,user:null,tenant:null,session:null,selection:2});wait.reject(new Error('old account'));
 assert.equal(await pending,undefined);assert.equal(calls,1);
});
test('same slot latest wins but unrelated forms remain independent',async()=>{
 const first=deferred(),second=deferred();const seen=[];let count=0;const client=new ManagementClient(()=>++count===1?first.promise:second.promise);client.setContext(ctx());
 const a=client.run('load',gate,r=>r('/v1/sessions/s'),x=>seen.push(x));const b=client.run('load',gate,r=>r('/v1/sessions/s'),x=>seen.push(x));
 second.resolve('new');await b;first.resolve('old');await a;assert.deepEqual(seen,['new']);
});
test('guards recheck permissions and busy state before applying or issuing next request',async()=>{
 const wait=deferred();let calls=0,applied=0;const client=new ManagementClient(()=>{calls++;return wait.promise;});client.setContext(ctx());
 const p=client.run('save',gate,async r=>{await r('/v1/sessions/s/roles');return r('/v1/sessions/s');},()=>applied++);
 client.setContext({...ctx(),captureBusy:true});wait.resolve({});await p;assert.equal(calls,1);assert.equal(applied,0);
});
test('poll version updates do not cancel form reads and captured params do not mutate',async()=>{
 const wait=deferred(),seen=[];const client=new ManagementClient(()=>wait.promise);const original=ctx();client.setContext(original);
 const p=client.run('read',gate,async(r,c)=>{await r('/v1/sessions/s');return c.session.id;},r=>seen.push(r));original.session.id='injected';client.setContext({...ctx(),session:{...ctx().session,version:200}});wait.resolve({});await p;assert.deepEqual(seen,['s']);
});
test('current errors propagate without retries; destroyed client cannot dispatch',async()=>{
 let count=0;const client=new ManagementClient(async()=>{count++;throw Object.assign(new Error('conflict'),{status:409});});client.setContext(ctx());
 await assert.rejects(client.run('save',gate,r=>r('/v1/sessions/s/roles')),e=>e.status===409);assert.equal(count,1);client.destroy();assert.equal(await client.run('save',gate,()=>{count++;}),undefined);assert.equal(count,1);
});
