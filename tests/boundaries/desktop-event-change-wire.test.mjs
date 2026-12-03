/** Real no-socket API -> JS event consumer and independent desktop change oracle. No native runtime. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {SessionEventFeed,eventCursor} from '../../packages/session-state/src/event-feed.mjs';
const root=fileURLToPath(new URL('../../',import.meta.url));
const python=process.env.CANTO_PYTHON||path.join(root,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
const raw=execFileSync(python,['-X','utf8','-B','tests/boundaries/desktop_event_change_wire_fixture.py'],{cwd:root,encoding:'utf8',timeout:30000,maxBuffer:8388608,stdio:['ignore','pipe','pipe']});
const fixture=JSON.parse(raw);

test('actual event pages agree with browser cursor/partial semantics and desktop change-trigger requirements',async t=>{
 const feed=new SessionEventFeed();feed.reset({sessionId:fixture.session_id,scope:'synthetic-account-workspace'});t.after(()=>feed.destroy());
 const before=[];
 for(const step of fixture.steps){
  before.push(step.needs_snapshot);assert.equal(feed.cursor,step.after);
  await feed.poll(async url=>{assert.match(url,/\/events\?after=/);assert.equal(new URL(url,'https://fixture.test').searchParams.get('after'),step.after);return structuredClone(step.page);});
  assert.equal(feed.cursor,step.committed_cursor);
  assert.equal((feed.value?.partial_segments?.length??0)>0,step.has_volatile);
 }
 assert.deepEqual(before,[true,false,true,true,true,false,true]);
 assert.equal(fixture.retained_segments,1);assert.equal(feed.value.segments[0].source_text,'synthetic source');
 assert.equal(feed.value.partial_segments.length,0);assert.equal(fixture.steps[3].page.cursor,fixture.steps[4].page.cursor);
 assert.equal(fixture.steps[3].page.events.length,0);assert.equal(fixture.steps[4].page.events.length,0);
 assert.equal(typeof fixture.steps[2].page.events[0].cursor,'string');assert.equal(fixture.steps[2].page.events[0].event_id,'evt_'+fixture.steps[2].page.events[0].cursor);
 // Existing JS resync consumer and the independent desktop oracle both allow the real lower head with a snapshot.
 feed.cursor=fixture.resync_after;await feed.poll(async()=>structuredClone(fixture.resync));
 assert.equal(feed.cursor,fixture.resync.cursor);assert.ok(eventCursor(feed.cursor)<eventCursor(fixture.resync_after));assert.equal(fixture.resync.resync_required,true);
});

test('a malformed late event cannot advance a browser cursor; desktop source budgets remain separate from runtime proof',async t=>{
 const errors=[],feed=new SessionEventFeed({onError:error=>errors.push(error)});feed.reset({sessionId:fixture.session_id,scope:'same-scope'});t.after(()=>feed.destroy());
 await feed.poll(async()=>structuredClone(fixture.steps[0].page));const before=feed.cursor;
 const page=structuredClone(fixture.steps[2].page);page.events.push({...page.events[0],cursor:page.cursor,event_id:'evt_'+page.cursor,session_id:'foreign-session'});
 await assert.rejects(feed.poll(async()=>page),{code:'invalid_event_scope'});assert.equal(feed.cursor,before);assert.equal(errors.length,1);
 assert.equal(feed.value.segments.length,0);assert.equal(feed.value.partial_segments.length,0);
 assert.equal(fixture.steps[1].needs_snapshot,false);assert.equal(fixture.steps[5].needs_snapshot,false);assert.equal(fixture.steps[6].needs_snapshot,true);
 // The validated page is small in this fixture, not a performance/memory/SDK benchmark.
 assert.ok(Buffer.byteLength(raw)<8*1024*1024);
});
