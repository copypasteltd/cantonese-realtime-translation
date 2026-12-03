/** Actual no-socket login API replies through both browser schemas; no browser/network/native. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {validateLoginPage as webPage,validateLoginRevocation as webRevoke} from '../../apps/web/src/login-inventory.mjs';
import {validateLoginPage as extensionPage,validateLoginRevocation as extensionRevoke} from '../../apps/chrome-extension/src/login-inventory.mjs';
const root=fileURLToPath(new URL('../../',import.meta.url));
const python=process.env.CANTO_PYTHON||path.join(root,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
const raw=execFileSync(python,['-X','utf8','-B','tests/boundaries/login_inventory_wire_fixture.py'],{cwd:root,encoding:'utf8',timeout:30000,maxBuffer:262144,stdio:['ignore','pipe','pipe']});
const fixture=JSON.parse(raw);

test('actual account pages validate identically with unknown legacy creation and exactly one caller across pages',()=>{
 const ids=[],rows=[];assert.equal(fixture.pages.length,2);
 for(const {after,page}of fixture.pages){
  const web=webPage(page,after),extension=extensionPage(page,after??undefined);
  assert.deepEqual(web,extension);assert.ok(web.logins.length<=50);
  ids.push(...web.logins.map(row=>row.login_id));rows.push(...web.logins);
 }
 assert.equal(rows.length,57);assert.equal(new Set(ids).size,ids.length);assert.deepEqual(ids,[...ids].sort());
 assert.equal(rows.filter(row=>row.is_current).length,1);assert.equal(rows.find(row=>row.is_current).login_id,fixture.self_id);
 assert.ok(rows.some(row=>row.created_at===null));assert.ok(rows.some(row=>row.created_at!==null));
 for(const row of rows)assert.deepEqual(Object.keys(row).sort(),['created_at','expires_at','is_current','kind','login_id']);
 assert.equal(fixture.pages[0].page.next_after,fixture.pages[0].page.logins.at(-1).login_id);
 assert.equal(fixture.pages[1].page.next_after,null);assert.equal(fixture.pages[0].page.device_identity,'not_attested');
});

test('actual selected revocation receipts validate without broadening their scope or clearing unrelated account data',()=>{
 for(const [result,id,self]of [[fixture.other_result,fixture.other_id,false],[fixture.self_result,fixture.self_id,true]]){
  assert.deepEqual(webRevoke(result,id,self),extensionRevoke(result,id,self));assert.equal(result.scope,'selected_credential_only');assert.equal(result.revoked_tracks,1);
 }
 assert.deepEqual(fixture.proof,{target_track_ended:true,caller_track_active:true,peer_track_active:true,invitation_count:1,source_count:1});
 assert.equal(fixture.no_set_cookie,true);assert.equal(fixture.caller_after_self,401);
 assert.throws(()=>webRevoke(fixture.other_result,fixture.self_id,true));assert.throws(()=>extensionRevoke(fixture.other_result,fixture.self_id,true));
});

test('both schemas reject extra secret fields, partial next pages, receipt self aliases and nonnumeric times',()=>{
 const page=fixture.pages[0].page;
 for(const mutate of [v=>v.logins[0].token='MUST-NOT-PUBLISH',v=>v.logins[0].expires_at='123',v=>v.logins[0].created_at=true,v=>v.logins[0].is_current=1,v=>{v.logins=v.logins.slice(0,1);v.next_after=v.logins[0].login_id;},v=>v.device_identity='attested_hardware']){
  const altered=structuredClone(page);mutate(altered);assert.throws(()=>webPage(altered));assert.throws(()=>extensionPage(altered));
 }
 for(const patch of [{requires_login:1},{revoked_tracks:true},{scope:'all_credentials'},{revoked_login_id:'other'},{secret:'forbidden'}]){
  const altered={...fixture.self_result,...patch};assert.throws(()=>webRevoke(altered,fixture.self_id,true));assert.throws(()=>extensionRevoke(altered,fixture.self_id,true));
 }
});
