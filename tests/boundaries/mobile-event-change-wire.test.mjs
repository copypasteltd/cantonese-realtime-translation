/** Real no-socket ASGI wire + independent mobile finite-reference facts; no native/SDK execution. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {SessionEventFeed,eventCursor} from '../../packages/session-state/src/event-feed.mjs';

const root=fileURLToPath(new URL('../../',import.meta.url));
const python=process.env.CANTO_PYTHON||path.join(root,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
const raw=execFileSync(python,['-X','utf8','-B','tests/boundaries/mobile_event_change_wire_fixture.py'],{
 cwd:root,encoding:'utf8',timeout:30000,maxBuffer:8*1024*1024,stdio:['ignore','pipe','pipe'],
});
const fixture=JSON.parse(raw);

function assertReadonly(wire){
 assert.equal(wire.readonly,true);
 assert.equal(wire.sets_cookie,false);
 assert.match(wire.content_type,new RegExp('^application/json(?:;|$)'));
 assert.ok(wire.body_bytes>0&&wire.body_bytes<=8*1024*1024);
}
async function pollWire(feed,wire){
 return feed.poll(async url=>{
  assert.equal(url,wire.path);
  assert.equal(url,'/v1/sessions/'+fixture.session_id+'/events?after='+feed.cursor+'&limit=100');
  eventCursor(feed.cursor);
  return structuredClone(wire.payload);
 });
}

test('real initial and quiet mobile event pages are read-only JS-compatible hints, not metadata publication',async t=>{
 const {initial,quiet,changed,final}=fixture;
 assert.equal(fixture.session_id,'session'); // Actual seeded SID, never normalized response identifiers.
 for(const wire of [initial.wire,initial.actual_snapshot,quiet.wire,changed.wire,changed.held_snapshot,final.quiet_hint,final.actual_snapshot])assertReadonly(wire);
 for(const wire of [initial.wire,quiet.wire,changed.wire,final.quiet_hint])assert.equal(wire.cache_control,'no-store');
 assert.equal(fixture.usage_samples,0);
 assert.equal(initial.wire.readiness_calls,1);
 assert.equal(quiet.wire.readiness_calls,0);
 assert.equal(changed.wire.readiness_calls,0);

 const first=initial.wire.payload;
 assert.equal(first.snapshot.id,fixture.session_id);
 assert.equal(first.snapshot.permissions.read,true);
 assert.equal(first.snapshot.permissions.control,false);
 assert.equal(first.snapshot.permissions.capture,true);
 assert.equal(Object.hasOwn(first.snapshot,'tenant_id'),false);
 assert.deepEqual(first.events,[]);
 assert.equal(first.resync_required,false);
 assert.ok(eventCursor(first.cursor)>0n);
 assert.equal(initial.proposal.needs_snapshot,true);
 assert.equal(initial.prepared.cursor,'0');
 assert.equal(initial.prepared.metadata_publications,0);
 assert.equal(initial.prepared.metadata_at,null);
 assert.equal(initial.prepared.capture_fresh,false);
 assert.equal(initial.prepared.pending,true);
 assert.equal(initial.actual_snapshot.path,'/v1/sessions/session');
 assert.equal(initial.published,true);
 assert.equal(initial.accepted.cursor,first.cursor);
 assert.equal(initial.accepted.metadata_publications,1);
 assert.equal(initial.accepted.metadata_at,0);
 assert.equal(initial.accepted.pending,false);

 const feed=new SessionEventFeed();
 feed.reset({sessionId:fixture.session_id,scope:'synthetic-mobile-account-workspace'});
 t.after(()=>feed.destroy());
 await pollWire(feed,initial.wire);
 const priorMetadata=structuredClone({permissions:feed.value.permissions,capture_paused:feed.value.capture_paused,version:feed.value.version});
 assert.deepEqual(quiet.wire.payload.events,[]);
 assert.equal(Object.hasOwn(quiet.wire.payload,'snapshot'),false);
 assert.equal(quiet.wire.payload.cursor,first.cursor);
 assert.equal(quiet.proposal.needs_snapshot,false);
 for(const field of ['cursor','metadata_publications','metadata_at','capture_fresh','actual_gets'])assert.equal(quiet.accepted[field],quiet.before[field]);
 await pollWire(feed,quiet.wire);
 assert.equal(feed.cursor,quiet.accepted.cursor);
 assert.deepEqual({permissions:feed.value.permissions,capture_paused:feed.value.capture_paused,version:feed.value.version},priorMetadata);
 // Actual gate metadata has changed; this existing JS consumer also needs a real
 // full GET to discover it. Its onSnapshot callback is NOT the mobile publisher.
 assert.equal(changed.held_snapshot.payload.capture_paused,true);
 assert.equal(changed.held_snapshot.payload.permissions.capture,false);
 assert.equal(feed.value.permissions.capture,true);
 assert.equal(feed.value.segments.length,0);

 const delta=changed.wire.payload;
 assert.equal(delta.events.length,1);
 assert.equal(delta.events[0].type,'asr.final');
 assert.equal(delta.events[0].session_id,fixture.session_id);
 assert.equal(delta.events[0].event_id,'evt_'+delta.events[0].cursor);
 assert.equal(typeof delta.events[0].cursor,'string');
 assert.ok(eventCursor(delta.cursor)>eventCursor(first.cursor));
 assert.equal(delta.cursor,delta.events.at(-1).cursor);
 await pollWire(feed,changed.wire);
 assert.equal(feed.cursor,delta.cursor);
 assert.equal(feed.value.segments[0].source_text,'synthetic source');
 assert.equal(feed.value.permissions.capture,true); // Event success is not a permission refresh.
 assert.ok(Buffer.byteLength(raw)<8*1024*1024); // Fixture admission only, not measured native memory.
});

test('modeled Stop rejects the staged old proposal and final publication uses a real later durable GET',async t=>{
 const {initial,changed,stopped,final}=fixture;
 assert.equal(changed.proposal.needs_snapshot,true);
 assert.equal(changed.prepared.cursor,initial.accepted.cursor);
 assert.equal(changed.prepared.metadata_publications,initial.accepted.metadata_publications);
 assert.equal(changed.prepared.pending,true);
 assert.equal(stopped.after_stop.cursor,'0');
 assert.equal(stopped.after_stop.pending,false);
 assert.equal(stopped.automatic_blocked,true);
 assert.equal(stopped.final_waited_for_old_slot,true);
 assert.equal(stopped.late_publish,false);
 assert.equal(stopped.late_commit_error,'stale');
 assert.deepEqual(stopped.after_late_attempts,stopped.after_stop);
 assert.equal(final.old_settle_preserved_final_slot,true);
 assert.equal(final.before_publish.slot_kind,'final');
 assert.equal(final.before_publish.final_gets,1);
 assert.equal(final.before_publish.metadata_publications,1);
 assert.equal(final.published,true);
 assert.equal(final.accepted.metadata_publications,2);
 assert.equal(final.accepted.metadata_at,3);
 assert.equal(final.accepted.cursor,'0'); // Final actual GET must not promote the later event head.
 assert.equal(final.settled.slot_kind,null);
 assert.equal(final.automatic_still_blocked,true);
 assert.ok(eventCursor(final.server_head)>eventCursor(changed.wire.payload.cursor));
 assert.equal(final.quiet_hint.readiness_calls,0);
 assert.deepEqual(final.quiet_hint.payload.events,[]);
 assert.equal(final.quiet_hint.payload.cursor,final.server_head);
 assert.equal(Object.hasOwn(final.quiet_hint.payload,'snapshot'),false);

 const oldRows=changed.held_snapshot.payload.segments;
 assert.equal(oldRows.some(row=>row.id===final.segment_id),false);
 assert.equal(final.actual_snapshot.path,'/v1/sessions/session');
 assert.equal(final.actual_snapshot.readiness_calls,1);
 assert.equal(final.actual_snapshot.payload.id,fixture.session_id);
 const row=final.actual_snapshot.payload.segments.find(row=>row.id===final.segment_id);
 assert.ok(row);
 assert.equal(row.source_text,'synthetic durable source inserted after Stop');
 assert.equal(row.source_text,final.stored_source);
 assert.equal(row.source_text,final.source_text);
 assert.equal(row.is_final,true);
 assert.equal(row.revision,1);
 assert.equal(row.source_revision,1);
 assert.equal(fixture.durable_segments,2);

 // Consume the real final response through the existing JS full-snapshot path.
 // This is wire compatibility, not a claim to execute either mobile implementation.
 const feed=new SessionEventFeed();
 feed.reset({sessionId:fixture.session_id,scope:'synthetic-final-owner'});
 t.after(()=>feed.destroy());
 await pollWire(feed,initial.wire);
 await pollWire(feed,changed.wire);
 const cursor=feed.cursor;
 assert.equal(feed.value.segments.some(item=>item.id===final.segment_id),false);
 await feed.refreshSnapshot(async url=>{
  assert.equal(url,final.actual_snapshot.path);
  return structuredClone(final.actual_snapshot.payload);
 });
 assert.equal(feed.cursor,cursor);
 assert.equal(feed.value.segments.find(item=>item.id===final.segment_id).source_text,final.stored_source);
 assert.equal(feed.value.permissions.capture,false);
 assert.equal(feed.value.capture_paused,true);
});
