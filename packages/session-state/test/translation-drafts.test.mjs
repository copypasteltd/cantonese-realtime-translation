/** Pure fixtures only: no services, model, browser, devices, or audio. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {SessionEventFeed,partialSegments,translationDrafts} from '../src/event-feed.mjs';
const tracks=[{id:'mic',source_type:'mic'},{id:'tab',source_type:'tab'}];
const partial=(patch={})=>({session_id:'s',track_id:'mic',segment_id:'live',source_revision:2,revision:2,start_ms:0,end_ms:400,source_text:'粵語原文繼續',translated_text:null,is_final:false,...patch});
const draft=(patch={})=>({session_id:'s',track_id:'mic',segment_id:'live',source_revision:2,revision:1,start_ms:0,end_ms:400,source_text:'粵語原文',translated_text:'普通话候选',is_final:false,kind:'translation-draft',source_basis:'observed-prefix',model_profile_version:'online-profile-v1',...patch});
const final=(patch={})=>({...partial(),segment_id:'done',revision:3,is_final:true,source_text:'定稿原文',...patch});
const snapshot=(patch={})=>({id:'s',version:8,state:'live',completed:false,permissions:{read:true},tracks,segments:[final()],partial_segments:[partial()],translation_drafts:[draft()],...patch});
const initial=(patch={})=>({cursor:'7',resync_required:false,events:[],snapshot:snapshot(),...patch});
const page=(patch={})=>({cursor:'7',resync_required:false,events:[],partial_segments:[partial()],translation_drafts:[draft()],...patch});
const defer=()=>{let resolve;const promise=new Promise(yes=>{resolve=yes;});return {promise,resolve};};
function fixture(options={}){const updates=[];const feed=new SessionEventFeed({onSnapshot:value=>updates.push(value),...options});feed.reset({sessionId:'s',scope:'fixture'});return {feed,updates};}
const parse=(value,partials=[partial()],durable=[])=>translationDrafts(value,'s',partials,durable,tracks);

test('strict separate parser clones valid fixed rows and absent field is empty without altering source partial contract',()=>{
 const input=draft(),result=parse([input]);assert.deepEqual(result,[input]);assert.notEqual(result[0],input);input.translated_text='mutation';assert.equal(result[0].translated_text,'普通话候选');
 assert.deepEqual(parse(undefined),[]);assert.equal(parse([draft({source_basis:'max-wait',type:'translation.partial'})])[0].type,'translation.partial');
 assert.equal(partialSegments([partial()],'s',tracks)[0].translated_text,null);assert.throws(()=>partialSegments([{...partial(),translated_text:'not source'}],'s',tracks));
});
test('actual safe ASCII ids positive safe integer versions and two-hour time bounds are enforced without coercion',()=>{
 const invalid=[];for(const key of ['session_id','track_id','segment_id','model_profile_version'])for(const value of [null,1,'','bad/id','中','a'.repeat(129),'safe\n','safe\r'])invalid.push({[key]:value});
 for(const key of ['source_revision','revision'])for(const value of [0,-1,1.1,'2',true,Number.MAX_SAFE_INTEGER+1,NaN,Infinity])invalid.push({[key]:value});
 for(const key of ['start_ms','end_ms'])for(const value of [-1,0.5,'0',null,7200001,Infinity])invalid.push({[key]:value});
 invalid.push({session_id:'other'},{start_ms:401});for(const patch of invalid)assert.throws(()=>parse([draft(patch)]),JSON.stringify(patch));
 const value=draft({segment_id:'a'.repeat(128),revision:Number.MAX_SAFE_INTEGER,source_revision:Number.MAX_SAFE_INTEGER,start_ms:7200000,end_ms:7200000});
 assert.equal(parse([value],[partial({...value,translated_text:null})]).length,1);
});
test('both texts require nonblank 2000 Unicode codepoints and reject lone surrogates format and non-whitespace control characters',()=>{
 for(const key of ['source_text','translated_text'])for(const value of [null,2,'',' \t\n','x'.repeat(2001),'😀'.repeat(2001),'x\uD800','x\u202E','x\u200B','x\u0000','x\u0085'])assert.throws(()=>parse([draft({[key]:value})]));
 const value=draft({source_text:'😀'.repeat(2000),translated_text:'字\t\n'.repeat(600)});assert.equal(parse([value],[partial({source_text:value.source_text})]).length,1);
});
test('fixed schema requires every field and rejects cursor event epoch human fields aliases unknown fields and invalid discriminants',()=>{
 for(const key of Object.keys(draft())){const value=draft();delete value[key];assert.throws(()=>parse([value]),key);}
 for(const patch of [{cursor:'1'},{event_id:null},{epoch:0},{id:'live'},{human_edit_version:1},{reviewed_translated_text:'human'},{history:[]},{unexpected:true},{type:'translation.final'},{type:undefined},{is_final:true},{is_final:0},{kind:'final'},{source_basis:'stable'}])assert.throws(()=>parse([draft(patch)]));
 for(const value of [null,{},'x',[null],new Array(1)])assert.throws(()=>parse(value));
});
test('row budget at most one candidate per track and provided track sets reject every unknown including empty sets',()=>{
 assert.throws(()=>parse([draft(),draft({segment_id:'other'})]));assert.throws(()=>translationDrafts([draft()],'s',[partial()],[],[]));assert.throws(()=>parse([draft({track_id:'unknown'})]));
 const known=Array.from({length:64},(_,i)=>({id:'t'+i})),rows=known.map(({id})=>draft({track_id:id})),partials=known.map(({id})=>partial({track_id:id}));
 assert.equal(translationDrafts(rows,'s',partials,[],known).length,64);assert.throws(()=>translationDrafts([...rows,draft({track_id:'t64'})],'s',partials,[],known));
});
test('current exact key revision time and observed source prefix determine eligibility, not history or a numeric guess',()=>{
 for(const patch of [{segment_id:'old'},{track_id:'tab'},{source_revision:1},{source_revision:3},{start_ms:1},{end_ms:401},{source_text:'粵語原文繼續更多'},{source_text:'異文'}])assert.deepEqual(parse([draft(patch)]),[]);
 assert.deepEqual(parse([draft()],[]),[]);assert.deepEqual(parse([draft()],[partial()],[final({segment_id:'live',revision:1})]),[]);
 assert.equal(parse([draft()],[partial()],[final({history:[final({segment_id:'live'})]})]).length,1);
 // Deterministic generated replacements preserve only the currently attached source revision.
 for(let revision=1;revision<=96;revision++){const source=partial({source_revision:revision,revision});assert.equal(parse([draft({source_revision:revision})],[source]).length,1);assert.equal(parse([draft({source_revision:revision+1})],[source]).length,0);}
});
test('snapshot and same-cursor envelope replacement never grows durable history or changes session version solely for drafts',()=>{
 const {feed}=fixture({maxSegments:1});feed.accept(initial());const durable=structuredClone(feed.value.segments);
 for(let revision=2;revision<=160;revision++)feed.accept(page({translation_drafts:[draft({revision,translated_text:'候选'+revision})]}));
 assert.equal(feed.cursor,'7');assert.equal(feed.value.version,8);assert.deepEqual(feed.value.segments,durable);assert.equal(feed.value.translation_drafts.length,1);assert.equal(feed.value.partial_segments[0].translated_text,null);
 assert.doesNotMatch(JSON.stringify(feed.value.segments),/translation-draft|候选|普通话/);
 feed.accept(page({translation_drafts:[]}));assert.deepEqual(feed.value.translation_drafts,[]);feed.accept(page());feed.accept({cursor:'7',resync_required:false,events:[]});assert.deepEqual(feed.value.translation_drafts,[]);assert.deepEqual(feed.value.partial_segments,[]);
});
test('malformed later candidates or snapshot copies fail whole page atomically even when overridden or detached',()=>{
 const {feed,updates}=fixture();feed.accept(initial());const before=structuredClone(feed.value),serial=feed.projectionSerial;
 for(const value of [[draft(),draft({track_id:'tab',translated_text:0})],[draft({segment_id:'detached',translated_text:'x\u200B'})],Array.from({length:65},()=>draft()),null]){
  assert.throws(()=>feed.accept(page({cursor:'8',events:[{...final({revision:9}),type:'translation.final',cursor:'8'}],translation_drafts:value})));assert.deepEqual(feed.value,before);assert.equal(feed.cursor,'7');assert.equal(feed.projectionSerial,serial);assert.equal(updates.length,1);
 }
 assert.throws(()=>feed.accept(initial({snapshot:snapshot({translation_drafts:[draft({cursor:'8'})]}),translation_drafts:[]})));assert.deepEqual(feed.value,before);
});
test('durable finals processed after draft parsing suppress same-key candidates and sources without resurrecting on resync',()=>{
 const {feed}=fixture();feed.accept(initial());feed.accept(page({cursor:'8',events:[{...final({segment_id:'live'}),type:'asr.final',cursor:'8'}]}));assert.deepEqual(feed.value.translation_drafts,[]);assert.deepEqual(feed.value.partial_segments,[]);
 feed.accept(initial({cursor:'9',resync_required:true,snapshot:snapshot({segments:[]})}));assert.deepEqual(feed.value.translation_drafts,[]);assert.deepEqual(feed.value.segments,[]);
});
test('slow metadata preserves only latest consistent candidates including a newer poll clear',async()=>{
 for(const clear of [false,true]){const {feed}=fixture(),wait=defer();feed.accept(initial());const pending=feed.refreshSnapshot(()=>wait.promise);
  const next=partial({source_revision:3,revision:3,source_text:'最新原文'});feed.accept(page({partial_segments:clear?[]:[next],translation_drafts:clear?[]:[draft({...next,translated_text:'最新候选',source_basis:'max-wait',kind:'translation-draft',model_profile_version:'online-profile-v1'})]}));
  wait.resolve(snapshot({permissions:{read:true,capture:false}}));await pending;assert.equal(feed.cursor,'7');assert.equal(feed.value.permissions.capture,false);assert.equal(feed.value.translation_drafts.length,clear?0:1);if(!clear)assert.equal(feed.value.translation_drafts[0].translated_text,'最新候选');
 }
});
test('metadata replaces and clones standalone drafts and absent server fields clear all rather than retaining private candidate text',async()=>{
 const {feed,updates}=fixture();feed.accept(initial());const value=snapshot({translation_drafts:[draft({translated_text:'元数据候选'})]});await feed.refreshSnapshot(async()=>value);
 value.translation_drafts[0].translated_text='input mutation';updates.at(-1).translation_drafts[0].translated_text='callback mutation';assert.equal(feed.value.translation_drafts[0].translated_text,'元数据候选');
 const fresh=snapshot();delete fresh.translation_drafts;delete fresh.partial_segments;await feed.refreshSnapshot(async()=>fresh);assert.deepEqual(feed.value.translation_drafts,[]);assert.deepEqual(feed.value.partial_segments,[]);assert.equal(feed.cursor,'7');
});
test('reset destroy authorization invalidation and late metadata cannot retain or restore scoped candidates',async()=>{
 const {feed}=fixture(),wait=defer();feed.accept(initial());const pending=feed.refreshSnapshot(()=>wait.promise);feed.reset({sessionId:'other',scope:'successor'});wait.resolve(snapshot());assert.equal(await pending,null);assert.equal(feed.value,null);
 feed.reset({sessionId:'s'});feed.accept(initial());feed.destroy();assert.equal(feed.value,null);
 for(const status of [401,403,404,410]){const h=fixture();h.feed.accept(initial());await h.feed.poll(async()=>{throw Object.assign(new Error('fixture'),{status});});assert.equal(h.feed.value,null);}
});
