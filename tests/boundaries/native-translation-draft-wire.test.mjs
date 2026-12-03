/** Actual no-socket ASGI fields -> existing JS helper + independent Python oracle; no native execution. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {SessionEventFeed,partialSegments,translationDrafts} from '../../packages/session-state/src/event-feed.mjs';

const root=fileURLToPath(new URL('../../',import.meta.url));
const python=process.env.CANTO_PYTHON||path.join(root,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
const raw=execFileSync(python,['-X','utf8','-B','tests/boundaries/native_translation_draft_wire_fixture.py'],{
 cwd:root,encoding:'utf8',timeout:30000,maxBuffer:8*1024*1024,stdio:['ignore','pipe','pipe'],
});
const wire=JSON.parse(raw);
const fields=['session_id','track_id','segment_id','source_revision','revision','start_ms','end_ms','source_text','translated_text','is_final','kind','source_basis','model_profile_version'];

function project(snapshot){
 const partials=partialSegments(snapshot.partial_segments,snapshot.id,snapshot.tracks);
 return translationDrafts(snapshot.translation_drafts,snapshot.id,partials,snapshot.segments,snapshot.tracks);
}
function consumerCopy(variant){
 // These finite mutations are not additional server observations. Reconstruct
 // them from actual response rows rather than hand-authoring a second schema.
 const snapshot=structuredClone(wire.actual[variant.source].snapshot),operation=variant.operation;
 switch(operation.target){
  case 'omitted':delete snapshot.translation_drafts;break;
  case 'array':snapshot.translation_drafts=structuredClone(operation.value);break;
  case 'row':Object.assign(snapshot.translation_drafts[0],operation.patch);break;
  case 'missing':delete snapshot.translation_drafts[0][operation.key];break;
  case 'duplicate':snapshot.translation_drafts.push(structuredClone(snapshot.translation_drafts[0]));break;
  case 'same-key-final':{
   const final={...snapshot.partial_segments[0],id:snapshot.partial_segments[0].segment_id,is_final:true,type:'asr.final'};
   snapshot.segments=[final];snapshot.translation_drafts[0].revision=Number.MAX_SAFE_INTEGER;break;
  }
  case 'late-null':snapshot.translation_drafts.push(null);break;
  case 'late-stale-malformed':{
   const row=structuredClone(snapshot.translation_drafts[0]);
   row.source_revision++;row.translated_text=null;snapshot.translation_drafts.push(row);break;
  }
  default:assert.fail('unknown bounded consumer-copy operation');
 }
 return snapshot;
}
async function refresh(feed,snapshot){
 return feed.refreshSnapshot(async url=>{
  assert.equal(url,'/v1/sessions/session');return structuredClone(snapshot);
 });
}

test('actual authorized draft snapshots preserve literal binding and independent revisions, then actual drain clears without durable side effects',async t=>{
 assert.equal(wire.no_socket_loop,true);
 assert.ok(Buffer.byteLength(raw)<8*1024*1024); // Fixture admission, not native memory/performance evidence.
 const {actual}=wire,observed=actual.observed_prefix.snapshot,row=observed.translation_drafts[0];
 assert.equal(observed.id,'session');assert.equal(observed.permissions.read,true);
 assert.deepEqual(observed.tracks.map(track=>track.id),['track']);
 assert.deepEqual([row.session_id,row.track_id,row.segment_id],['session','track','native']);
 assert.deepEqual(Object.keys(row).sort(),fields.toSorted());
 assert.equal(row.kind,'translation-draft');assert.equal(row.source_basis,'observed-prefix');assert.equal(row.is_final,false);
 assert.equal(row.source_revision,7);assert.equal(row.revision,2);
 assert.ok(observed.partial_segments[0].source_text.startsWith(row.source_text));
 assert.ok(observed.partial_segments[0].source_text.length>row.source_text.length);
 assert.equal(observed.partial_segments[0].translated_text,null);assert.deepEqual(observed.segments,[]);
 const cloned=project(observed);assert.deepEqual(cloned,actual.observed_prefix.projection);
 assert.notEqual(cloned[0],row);cloned[0].translated_text='caller mutation';assert.equal(row.translated_text,'synthetic native draft');

 const maxWait=actual.max_wait.snapshot,full=maxWait.translation_drafts[0];
 assert.equal(full.source_basis,'max-wait');assert.equal(full.source_text,maxWait.partial_segments[0].source_text);
 assert.ok(full.revision>full.source_revision);assert.equal(actual.max_wait.projection.length,1);
 const nfd=actual.literal_nfd_prefix.snapshot,nfdText=nfd.translation_drafts[0].source_text;
 assert.equal(nfdText,'Cafe\u0301 粵語😀');assert.notEqual(nfdText,nfdText.normalize('NFC'));
 const rewritten=actual.canonical_but_not_literal.snapshot.partial_segments[0].source_text;
 assert.equal(rewritten.normalize('NFD'),nfd.partial_segments[0].source_text);
 assert.equal(rewritten.startsWith(nfdText),false);
 assert.deepEqual(actual.canonical_but_not_literal.snapshot.translation_drafts,[]);
 // Only unambiguous ordinary whitespace is used; JS/native White_Space edge
 // policies differ. This is not full Unicode lexical parity or native decoding.

 const feed=new SessionEventFeed();feed.reset({sessionId:'session',scope:'synthetic-authorized-owner'});t.after(()=>feed.destroy());
 for(const [name,step] of Object.entries(actual)){
  assert.equal(step.snapshot.id,'session',name);
  assert.deepEqual(project(step.snapshot),step.projection,name);
  assert.ok(step.snapshot.partial_segments.every(source=>source.translated_text===null),name);
  await refresh(feed,step.snapshot);assert.deepEqual(feed.value.translation_drafts,step.projection,name);
  assert.equal(feed.value.segments.length,step.snapshot.segments.length,name);
 }
 for(const name of ['current_revision_changed','current_start_changed','current_end_changed','current_prefix_changed','empty_projection']){
  assert.deepEqual(actual[name].snapshot.translation_drafts,[],name);assert.deepEqual(actual[name].projection,[],name);
 }
 assert.equal(actual.current_revision_changed.snapshot.partial_segments[0].source_revision,8);
 assert.equal(actual.before_stop.projection.length,1);
 const final=actual.durable_final.snapshot.segments[0],late=actual.durable_final.snapshot.translation_drafts[0];
 assert.deepEqual([final.session_id,final.track_id,final.segment_id],['session','track','native']);
 assert.equal(final.source_text,observed.partial_segments[0].source_text);assert.equal(final.is_final,true);
 assert.ok(late.revision>final.revision);assert.equal(late.source_revision,final.source_revision);
 assert.deepEqual(actual.durable_final.projection,[]);assert.equal(feed.value.segments[0].segment_id,'native');
 // This actual GET uses an explicit synthetic durable insertion, not the final
 // processing pipeline. Both consumers give its same-key final precedence.
 assert.equal(actual.after_stop.snapshot.state,'draining');assert.equal(actual.after_stop.snapshot.tracks[0].state,'draining');
 assert.deepEqual(actual.after_stop.snapshot.translation_drafts,[]);assert.deepEqual(feed.value.translation_drafts,[]);
 const stopFeed=new SessionEventFeed();stopFeed.reset({sessionId:'session',scope:'synthetic-stop-clear'});t.after(()=>stopFeed.destroy());
 await refresh(stopFeed,actual.before_stop.snapshot);assert.equal(stopFeed.value.translation_drafts.length,1);
 await refresh(stopFeed,actual.after_stop.snapshot);assert.deepEqual(stopFeed.value.translation_drafts,[]);
 assert.equal(stopFeed.value.segments[0].segment_id,'native');
 // The server may retain accepted source while draining: only draft clearing
 // is asserted here, not a native Stop UI or completed source/final drain.
 assert.equal(wire.stop_closed_draft_scheduler,true);
 assert.deepEqual(wire.before,wire.after_drafts);
 assert.deepEqual(wire.before.durable_counts,{segments:0,transcript_history:0,human_edits:0,session_events:0});
 assert.equal(wire.after_drafts.provider_calls,0);assert.equal(wire.after_stop.provider_calls,0);
 assert.equal(wire.after_stop.sample_count,0);
 assert.equal(wire.after_final_seed.durable_counts.segments,1);assert.equal(wire.after_final_seed.durable_counts.transcript_history,1);
 assert.deepEqual(wire.after_stop.durable_counts,{...wire.after_final_seed.durable_counts,session_events:wire.after_final_seed.durable_counts.session_events+1}); // Drain state transition, not a draft event.
 assert.deepEqual(wire.exclusions.map(result=>[result.status,result.draft_absent]),[[200,true],[200,true],[200,true],[200,true],[404,true]]);
});

test('actual-row consumer copies agree with independent oracle rejection before filtering or atomic snapshot publication',async t=>{
 const feed=new SessionEventFeed(),publications=[];feed.onSnapshot=value=>publications.push(value);
 feed.reset({sessionId:'session',scope:'synthetic-consumer-only'});t.after(()=>feed.destroy());
 const baseline=wire.actual.observed_prefix.snapshot;
 await refresh(feed,baseline);
 for(const variant of wire.consumer_only_valid){
  const snapshot=consumerCopy(variant);
  assert.equal(variant.oracle.rejected,false,variant.name);
  assert.deepEqual(project(snapshot),variant.oracle.projection,variant.name);
  if(variant.name==='legacy_omitted_field'){
   assert.equal(Object.hasOwn(snapshot,'translation_drafts'),false);
   await refresh(feed,snapshot);assert.deepEqual(feed.value.translation_drafts,[]);
  }else if(variant.name==='optional_ws_discriminant'){
   assert.equal(variant.oracle.projection[0].type,'translation.partial');
  }else{
   assert.deepEqual(variant.oracle.projection,[],variant.name);
  }
  if(variant.name==='same_key_final_beats_higher_draft_revision'){
   assert.deepEqual([snapshot.segments[0].session_id,snapshot.segments[0].track_id,snapshot.segments[0].segment_id],['session','track','native']);
   assert.equal(snapshot.translation_drafts[0].revision,Number.MAX_SAFE_INTEGER);
   assert.equal(snapshot.segments[0].source_revision,snapshot.translation_drafts[0].source_revision);
   // Same-key final is a consumer-only copy, NOT a server final-pipeline observation.
  }
 }
 await refresh(feed,baseline);
 const prior=structuredClone(feed.value);
 for(const variant of wire.consumer_only_rejected){
  const snapshot=consumerCopy(variant),serial=feed.projectionSerial,count=publications.length;
  assert.equal(variant.oracle.rejected,true,variant.name);
  assert.throws(()=>project(snapshot),{code:'invalid_translation_drafts'},variant.name);
  await assert.rejects(refresh(feed,snapshot),{code:'invalid_translation_drafts'},variant.name);
  assert.deepEqual(feed.value,prior,variant.name);
  assert.equal(feed.projectionSerial,serial,variant.name);assert.equal(publications.length,count,variant.name);
 }
 const late=consumerCopy(wire.consumer_only_rejected.find(value=>value.name==='valid_then_stale_malformed'));
 assert.deepEqual(project({...late,translation_drafts:late.translation_drafts.slice(0,1)}),wire.actual.observed_prefix.projection);
 assert.ok(late.translation_drafts[1].source_revision>late.partial_segments[0].source_revision);
 assert.equal(late.translation_drafts[1].translated_text,null);
 assert.throws(()=>project(late),{code:'invalid_translation_drafts'}); // Whole validation precedes stale/duplicate filtering.
});
