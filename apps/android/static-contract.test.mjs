// Source inspection only. Does not run Android, compile Kotlin, record, or connect to a service.
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import assert from 'node:assert/strict';
const read = path => readFileSync(new URL(path, import.meta.url), 'utf8');
const native = name => read('app/src/main/java/local/cantonese/caption/' + name + '.kt');
test('Android source: pinned native transport, ephemeral credentials and TLS release policy', () => {
 const api=native('NativeApi'); assert.match(read('app/build.gradle.kts'), /okhttp:4\.12\.0/);
 for(const text of ['client-login','/tracks','/renew','BuildConfig.DEBUG','followRedirects(false)','private var bearer']) assert.ok(api.includes(text), text);
 assert.doesNotMatch(api,/HttpLoggingInterceptor|SharedPreferences|trustAll|HostnameVerifier/);
 assert.match(read('app/src/main/res/xml/network_security_config.xml'),/base-config cleartextTrafficPermitted="false"/);
 assert.ok(!read('app/src/main/res/xml/network_security_config.xml').includes('true'));
});
test('Android source: CAV1 header endian and exact field order', () => {
 const code=native('Cav1'); assert.match(code,/allocate\(40 \+ pcm.size\).*BIG_ENDIAN/);
 assert.ok(code.indexOf('.putInt(epoch.toInt()).putLong(sequence.toLong()).putLong(pts.toLong())')>0);
 assert.match(code,/putInt\(pcm.size \/ 2\).putInt\(pcm.size\).putInt\(0\).put\(pcm\)/);
 const worker=native('AudioRecordWorker'); assert.match(worker,/sample and 255/); assert.match(worker,/sample shr 8/);
 assert.ok(worker.indexOf('audio?.release()') < worker.indexOf('stopped(failed)'));
});
test('Android source: bounded serial mailbox, watermark credit, auth/renew and stop barrier', () => {
 const code=native('NativeStream');
 for(const text of ['newSingleThreadScheduledExecutor','ArrayBlockingQueue','retainedSamples + count > 16000 * 12','credit(value) - flight.values.sumOf','highest_contiguous_seq','accepted_pts_end','authenticate','stream.ready','reauthenticate','stream.reauthenticated','240, 240','5, 5','endAfterSourceReleased','stream.ended','CLOSED_BEFORE_ENDED']) assert.ok(code.includes(text),text);
 assert.match(code,/ending && !endSent && flight.isEmpty\(\) && inbox.isEmpty\(\)/);
 const manifest=read('app/src/main/AndroidManifest.xml'); for(const text of ['RECORD_AUDIO','FOREGROUND_SERVICE_MICROPHONE','POST_NOTIFICATIONS','foregroundServiceType="microphone"'])assert.ok(manifest.includes(text));
 assert.doesNotMatch(native('AudioRecordWorker'),/newWebSocket|\.join\(/);
});
test('Android source: Stop invalidates permission and delayed service startup tickets',()=> {
 const activity=native('MainActivity'), service=native('MicrophoneService');
 assert.ok(activity.includes('permissionRequests[code] = PermissionTicket(ticket, action, microphone)'));
 assert.ok(activity.includes('val request = permissionRequests.remove(code) ?: return'));
 assert.ok(activity.includes('NativeStartGate.valid(request.ticket)'));
 const stop=activity.slice(activity.indexOf('private fun sendStop()'),activity.indexOf('override fun onRequestPermissionsResult'));
 assert.ok(stop.indexOf('NativeStartGate.cancel()') < stop.indexOf('if (NativeState.active)'));
 assert.ok(service.includes('!NativeStartGate.valid(startTicket)')); assert.ok(service.includes('START_TICKET'));
 assert.ok(!read('README.md').includes('\0')); new TextDecoder('utf-8',{fatal:true}).decode(readFileSync(new URL('README.md',import.meta.url)));
});
test('Android abstract cancellation regression: late mic/notification/dispatch cannot start after Stop',()=> {
 let generation=0; const begin=()=>++generation, stop=()=>++generation, valid=t=>t===generation;
 for(const phase of ['mic_permission','notification_permission','service_dispatch','track_ready']) {
  const ticket=begin(); stop(); assert.equal(valid(ticket),false,phase);
  const newer=begin(); assert.equal(valid(ticket),false); assert.equal(valid(newer),true);
 }
});
test('Android source: capability does not claim native compilation or device test',()=> {
 const value=JSON.parse(read('capabilities.json')); assert.equal(value.verification.compiled,false); assert.equal(value.verification.tested,false); assert.equal(value.verification.device_tested,false); assert.equal(value.transport.wss,'source_implemented_not_verified'); assert.equal(value.capture.local_diagnostic_uploads,false);
});
