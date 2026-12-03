/** No-socket actual API -> browser validators/recording guard, not browser/audio/native execution. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {validateCaptureGate as webGate} from '../../apps/web/src/capture-gate.mjs';
import {validateCaptureGate as extensionGate} from '../../apps/chrome-extension/src/capture-gate.mjs';
import {recordingGate} from '../../apps/web/src/core.mjs';
const root=fileURLToPath(new URL('../../',import.meta.url));
const python=process.env.CANTO_PYTHON||path.join(root,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
const raw=execFileSync(python,['-X','utf8','-B','tests/boundaries/capture_gate_wire_fixture.py'],{cwd:root,encoding:'utf8',timeout:30000,maxBuffer:131072,stdio:['ignore','pipe','pipe']});
const fixture=JSON.parse(raw),sid=fixture.initial.session_id;

test('actual controller gate CAS and projected paused hints agree with both clients without live pause or automatic resume',()=>{
 for(const doc of [fixture.initial,fixture.paused,fixture.resumed])assert.deepEqual(webGate(doc,sid),extensionGate(doc,sid));
 assert.equal(fixture.initial.version,0);assert.equal(fixture.initial.paused,false);assert.equal(fixture.paused.version,1);assert.equal(fixture.resumed.version,2);
 assert.equal(fixture.paused.scope,'new_tracks_only');assert.equal(fixture.resumed.requires_explicit_start,true);
 assert.equal(fixture.no_tracks_before_resume,true);assert.equal(fixture.no_auto_track,true);assert.equal(fixture.unchanged_session_before_explicit_start,true);
 assert.equal(fixture.provider_health_from_gate_commands,0);assert.equal(fixture.provider_health_from_paused_start,0);assert.equal(fixture.explicit_start_status,201);assert.equal(fixture.track_count_after_explicit_start,1);
 assert.equal(fixture.denied_code,'session_capture_paused');assert.equal(fixture.stale_code,'capture_gate_version_conflict');assert.equal(fixture.active_pause_code,'capture_gate_stop_required');
 const controller=fixture.controller_snapshot;assert.equal(controller.permissions.owner,false);assert.equal(controller.permissions.control,true);assert.equal(controller.permissions.read,true);assert.equal(Object.hasOwn(controller,'tenant_id'),false);
 for(const snapshot of [fixture.controller_snapshot,fixture.collector_snapshot,fixture.viewer_snapshot]){
  assert.equal(snapshot.capture_paused,true);assert.equal(snapshot.permissions.capture,false);assert.equal(snapshot.state,'idle');assert.equal(snapshot.completed,false);
  const hostileHint={...snapshot,permissions:{...snapshot.permissions,capture:true}};
  assert.equal(recordingGate({user:{id:'fixture'},session:hostileHint,capabilities:{ready:true},secure:true,supported:true}).allowed,false);
 }
 assert.equal(fixture.refreshed_collector.capture_paused,false);assert.equal(fixture.refreshed_collector.permissions.capture,true);
});

test('client schemas reject false control promises, wrong independent versions, malformed hints and foreign scopes',()=>{
 for(const patch of [{paused:1},{paused:null},{version:true},{version:'1'},{version:-1},{version:Number.MAX_SAFE_INTEGER+1},{scope:'resume_existing_stream'},{requires_explicit_start:false},{applies_after_all_tracks_ended:1},{session_id:'other'},{actor_id:'private'}]){
  const changed={...fixture.paused,...patch};assert.throws(()=>webGate(changed,sid));assert.throws(()=>extensionGate(changed,sid));
 }
 const snapshot=fixture.collector_snapshot;
 for(const value of [null,1,'true',{},[]])assert.equal(recordingGate({user:{id:'fixture'},session:{...snapshot,capture_paused:value,permissions:{...snapshot.permissions,capture:true}},capabilities:{ready:true},secure:true,supported:true}).allowed,false);
});
