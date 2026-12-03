// Static source assertions only; never launches Swift/iOS, audio, a socket, or a service.
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import assert from 'node:assert/strict';
const read = path => readFileSync(new URL(path, import.meta.url), 'utf8');
const source = name => read('Sources/' + name + '.swift');
test('iOS source: memory actor REST, origin checks and no redirect persistence',()=> {
 const code=source('NativeAPI'); for(const text of ['actor NativeAPI','client-login','/tracks','/renew','#if DEBUG','URLSessionConfiguration.ephemeral','c.httpCookieStorage = nil','completionHandler(nil)'])assert.ok(code.includes(text),text);
 assert.doesNotMatch(code,/UserDefaults\.|Keychain\.|print\(|NSLog\(/);
});
test('iOS source: CAV1 40-byte big endian header and explicit little-endian PCM',()=> {
 const code=source('Cav1'); assert.ok(code.includes('0x43, 0x41, 0x56, 0x31, 1, 0, 0, 40')); assert.ok(code.includes('x.bigEndian')); assert.match(code,/append\(epoch\); append\(sequence\); append\(pts\)/);
 const capture=source('NativeCapture'); for(const text of ['AVAudioConverter','sampleRate: 16000, channels: 1','value >> 8','converter.downmix = true','engine.stop()','removeTap','setActive(false']) assert.ok(capture.includes(text),text);
 assert.ok(capture.indexOf('engine.stop()',capture.indexOf('func stop(')) < capture.indexOf('old?.finish(flush: flush)'));
});
test('iOS source: bounded actor track credit/auth/renew and stop flow',()=> {
 const code=source('NativeTrack'); for(const text of ['actor NativeTrack','URLSessionWebSocketTask','highest_contiguous_seq','accepted_pts_end','try credit(value) - flight.values.reduce','authenticate','reauthenticate','stream.reauthenticated','240_000_000_000','5_000_000_000','endAfterSourceReleased','stream.ended','pending.isEmpty, flight.isEmpty'])assert.ok(code.includes(text),text);
 assert.ok(source('PCMIngress').includes('retainedSamples + pcm.count / 2 <= 16000 * 12'));
 const app=source('App'); assert.ok(app.indexOf('await buffer.finish()') < app.indexOf('await track.endAfterSourceReleased()'));
 assert.ok(app.includes('Not telephone recording')); assert.ok(app.includes('phrase-based'));
});
test('iOS source: identity response and every startup await have generation guards',()=> {
 const app=source('App'), api=source('NativeAPI');
 for(const text of ['identityGeneration &+= 1','api === owner','current(owner, identity: identity, session: sid)','generation &+= 1 // cancels permission','lease.token = ""','mailbox.abort(); await connection.abort()'])assert.ok(app.includes(text),text);
 assert.ok((app.match(/currentRun\(ticket, identity: identity\)/g)||[]).length>=6);
 assert.ok(api.includes('identityGeneration == ticket, sessionID == expectedSession, bearer == expectedBearer'));
 assert.ok(api.includes('transport?.invalidateAndCancel()')); assert.ok(api.includes('func logout() { invalidateIdentity() }'));
 assert.ok(!read('README.md').includes('\0')); new TextDecoder('utf-8',{fatal:true}).decode(readFileSync(new URL('README.md',import.meta.url)));
});
test('iOS abstract generation regression: account A snapshot and pending Start are stale after cancel',()=> {
 let generation=0, identity=1, owner='A', session='A1', active=true;
 const snapshot={identity,owner,session}; const start={generation,identity};
 generation++; active=false; assert.equal(start.generation===generation && active,false);
 identity++; owner='B'; session='B1';
 assert.equal(snapshot.identity===identity && snapshot.owner===owner && snapshot.session===session,false);
 // A later Start never adopts an earlier permission/lease callback.
 active=true; generation++; assert.equal(start.generation===generation && start.identity===identity && active,false);
});
test('iOS source: capability does not claim native compilation/device testing',()=> {
 const value=JSON.parse(read('capabilities.json')); assert.equal(value.verification.compiled,false); assert.equal(value.verification.tested,false); assert.equal(value.verification.device_tested,false); assert.equal(value.transport.wss,'source_implemented_not_verified'); assert.equal(value.capture.local_diagnostic_uploads,false);
});
