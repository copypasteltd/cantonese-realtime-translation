import test from 'node:test';import assert from 'node:assert/strict';
import{SessionEventFeed,eventCursor}from'../src/event-feed.mjs';
const row=(patch={})=>({id:'seg',segment_id:'seg',session_id:'s',track_id:'mic',revision:1,source_revision:1,start_ms:0,end_ms:200,source_text:'fixture source',translated_text:null,is_final:true,...patch});
const snap=(patch={})=>({id:'s',state:'idle',completed:false,version:1,tracks:[{id:'mic',source_type:'mic'}],segments:[row()],permissions:{read:true,capture:true},...patch});
const initial=(cursor='1',patch={})=>({cursor,resync_required:false,events:[],snapshot:snap(patch)});
const event=(cursor,patch={})=>({type:'translation.final',cursor:String(cursor),...row({revision:2,translated_text:'fixture translated'}),...patch});
const envelope=(events,cursor=events.at(-1)?.cursor??'1')=>({cursor,resync_required:false,events});
const partial=(patch={})=>row({id:'live',segment_id:'live',type:'asr.partial',is_final:false,source_text:'live fixture',...patch});
const deferred=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});return{promise,resolve,reject};};
function fixture(options={}){const updates=[],errors=[],clears=[];const feed=new SessionEventFeed({onSnapshot:(...args)=>updates.push(args),onError:e=>errors.push(e),onInvalidate:e=>clears.push(e),...options});feed.reset({sessionId:'s',scope:'user-tenant-s'});return{feed,updates,errors,clears};}
test('cursor decimal grammar and signed64 boundaries never lose precision',()=>{assert.equal(eventCursor('9007199254740993'),9007199254740993n);assert.equal(eventCursor('9223372036854775807'),9223372036854775807n);for(const c of [1,null,'','+1','-1','01','1.0',' 1','1e3','9223372036854775808'])assert.throws(()=>eventCursor(c));});
test('first poll gets scoped snapshot then merges ordered revisions without repeat segments',async()=>{const h=fixture(),calls=[];await h.feed.poll(async(path)=>{calls.push(path);return initial();});await h.feed.poll(async(path)=>{calls.push(path);return envelope([event('2')]);});assert.match(calls[0],/after=0&limit=100$/);assert.match(calls[1],/after=1&limit=100$/);assert.equal(h.feed.value.segments.length,1);assert.equal(h.feed.value.segments[0].translated_text,'fixture translated');assert.equal(h.feed.cursor,'2');});
test('snapshot/resync replace stale content but conservative cursor can repeat same model revision',()=>{const h=fixture();h.feed.accept(initial('5',{segments:[row({revision:8,translated_text:'new fixture'})]}));h.feed.accept(envelope([event('6',{revision:2})]));assert.equal(h.feed.value.segments[0].revision,8);h.feed.accept({...initial('10',{segments:[]}),resync_required:true});assert.deepEqual(h.feed.value.segments,[]);assert.equal(h.feed.cursor,'10');});
test('scope reset aborts old poll and suppresses uncancellable success and failure',async()=>{for(const reject of [false,true]){const h=fixture(),wait=deferred();let signal;const p=h.feed.poll(async(path,options)=>{signal=options.signal;return wait.promise;});await Promise.resolve();h.feed.reset({sessionId:'other',scope:'new-user'});assert.equal(signal.aborted,true);if(reject)wait.reject(new Error('old private fixture'));else wait.resolve(initial());assert.equal(await p,null);assert.equal(h.updates.length,0);assert.equal(h.errors.length,0);assert.equal(h.feed.value,null);}});
test('same feed poll is single flight and starts no timer itself',async()=>{const h=fixture(),wait=deferred();let calls=0;const request=()=>{calls++;return wait.promise;};const first=h.feed.poll(request),second=h.feed.poll(request);assert.equal(first,second);wait.resolve(initial());await first;assert.equal(calls,1);});
test('revoked expired forbidden or missing content clears state before reporting',async()=>{for(const status of [401,403,404,410]){const h=fixture();h.feed.accept(initial());await h.feed.poll(async()=>{throw Object.assign(new Error('fixture'),{status});});assert.equal(h.feed.value,null);assert.equal(h.feed.sessionId,'');assert.equal(h.clears.length,1);assert.equal(h.errors.length,1);}});
test('network or malformed page does not advance cursor or erase accepted content',async()=>{const h=fixture();h.feed.accept(initial('7'));await assert.rejects(h.feed.poll(async()=>{throw new TypeError('offline fixture');}));assert.equal(h.feed.cursor,'7');assert.equal(h.feed.value.segments.length,1);await assert.rejects(h.feed.poll(async()=>envelope([event('8',{session_id:'foreign'})])));assert.equal(h.feed.cursor,'7');assert.equal(h.feed.value.segments[0].translated_text,null);});
test('page validation is atomic even when a later event is malformed',()=>{const h=fixture();h.feed.accept(initial());assert.throws(()=>h.feed.accept(envelope([event('2'),event('3',{type:'executable-instruction'})])));assert.equal(h.feed.cursor,'1');assert.equal(h.feed.value.segments[0].revision,1);});
test('reject duplicate/out-of-order event cursors and row/count/metadata excess',()=>{const h=fixture({maxSegments:2});h.feed.accept(initial());for(const page of [envelope([event('2'),event('2')]),envelope([event('3'),event('2')]),envelope([event('2')],'1'),envelope(Array.from({length:101},(_,i)=>event(String(i+2)))),{...initial(),snapshot:snap({segments:[row({id:'a',segment_id:'a'}),row({id:'b',segment_id:'b'}),row({id:'c',segment_id:'c'})]})}])assert.throws(()=>h.feed.accept(page));assert.equal(h.feed.cursor,'1');});
test('source revision clears old translation, pending warnings preserve original',()=>{const h=fixture();h.feed.accept(initial('1',{segments:[row({revision:2,translated_text:'old translation'})]}));h.feed.accept(envelope([event('2',{type:'asr.final',source_revision:2,revision:3,translated_text:null,source_text:'new fixture'})]));assert.equal(h.feed.value.segments[0].translated_text,null);h.feed.accept(envelope([event('3',{type:'warning',source_revision:2,revision:3,source_text:'new fixture',translated_text:null,translation_state:'failed'})]));assert.equal(h.feed.value.segments[0].source_text,'new fixture');});
test('periodic metadata refresh keeps cursor, permissions and newer human edit independent of model revision',async()=>{const h=fixture();h.feed.accept(initial('8',{segments:[row({revision:8,human_edit_version:1,reviewed_source_text:'old human'})]}));await h.feed.refreshSnapshot(async()=>snap({version:10,permissions:{read:true,capture:false},segments:[row({revision:7,human_edit_version:2,reviewed_source_text:'new human'})]}));assert.equal(h.feed.cursor,'8');assert.equal(h.feed.value.permissions.capture,false);assert.equal(h.feed.value.segments[0].revision,8);assert.equal(h.feed.value.segments[0].human_edit_version,2);assert.equal(h.feed.value.segments[0].reviewed_source_text,'new human');});
test('a slow metadata snapshot cannot undo a newer session state event',async()=>{const h=fixture(),wait=deferred();h.feed.accept(initial('1'));const pending=h.feed.refreshSnapshot(()=>wait.promise);h.feed.accept(envelope([{type:'session.state',session_id:'s',cursor:'2',state:'draining',version:10,completed:true}]));wait.resolve(snap({version:2,state:'idle',completed:false}));await pending;assert.equal(h.feed.value.version,10);assert.equal(h.feed.value.completed,true);assert.equal(h.feed.value.state,'draining');assert.equal(h.feed.cursor,'2');});
test('cursor may not skip unreturned events and snapshot envelopes have no mixed event batch',()=>{const h=fixture();h.feed.accept(initial('1'));for(const page of [envelope([],'8'),envelope([event('2')],'8'),{...initial('8'),events:[event('2')]}])assert.throws(()=>h.feed.accept(page));assert.equal(h.feed.cursor,'1');});
test('session state events change state only at nondecreasing session version',()=>{const h=fixture();h.feed.accept(initial('1',{version:10}));h.feed.accept(envelope([{type:'session.state',session_id:'s',cursor:'2',state:'live',version:8,completed:false}]));assert.equal(h.feed.value.state,'idle');h.feed.accept(envelope([{type:'session.state',session_id:'s',cursor:'3',state:'draining',version:11,completed:true}]));assert.equal(h.feed.value.completed,true);});
test('bounded deterministic generated pages produce latest revision oracle across replay/resync',()=>{for(let seed=1;seed<=64;seed++){const h=fixture();h.feed.accept(initial('1',{segments:[]}));let cursor=1;const expected=new Map();for(let round=0;round<20;round++){const sid='seg'+((seed*17+round*7)%9),revision=round+1;expected.set(sid,revision);const current=event(String(++cursor),{id:sid,segment_id:sid,revision,source_revision:1,translated_text:'value-'+revision});h.feed.accept(envelope([current]));}assert.equal(h.feed.value.segments.length,expected.size);for(const segment of h.feed.value.segments)assert.equal(segment.revision,expected.get(segment.segment_id));const before=structuredClone(h.feed.value);h.feed.accept({cursor:String(cursor),resync_required:false,events:[]});assert.deepEqual(h.feed.value,before);}});

test('snapshot and event partial projections replace exactly without durable history or cursor growth',()=>{
 const h=fixture({maxSegments:1});h.feed.accept(initial('1',{partial_segments:[partial()]}));
 assert.equal(h.feed.value.segments.length,1);assert.equal(h.feed.value.partial_segments[0].source_text,'live fixture');
 for(let revision=2;revision<=300;revision++)h.feed.accept({...envelope([]),partial_segments:[partial({id:'live'+revision,segment_id:'live'+revision,revision,source_revision:revision,source_text:'current '+revision})]});
 assert.equal(h.feed.cursor,'1');assert.equal(h.feed.value.segments.length,1);assert.equal(h.feed.value.partial_segments.length,1);assert.equal(h.feed.value.partial_segments[0].source_text,'current 300');
 assert.equal(h.updates.at(-1)[0].partial_segments[0].revision,300);assert.doesNotMatch(JSON.stringify(h.feed.value.segments),/live fixture|current 300/);
 h.feed.accept({...envelope([]),partial_segments:[]});assert.deepEqual(h.feed.value.partial_segments,[]);
 h.feed.accept({...envelope([]),partial_segments:[partial()]});h.feed.accept(envelope([]));assert.deepEqual(h.feed.value.partial_segments,[]);
});
test('envelope projection is authoritative over snapshot copy and callbacks never share live row references',()=>{
 const h=fixture(),p=partial();h.feed.accept({...initial('1',{partial_segments:[p]}),partial_segments:[partial({source_text:'envelope fixture'})]});
 p.source_text='mutated request';h.updates[0][0].partial_segments[0].source_text='mutated callback';
 assert.equal(h.feed.value.partial_segments[0].source_text,'envelope fixture');
 h.feed.accept({...initial('2',{partial_segments:[partial()]}),partial_segments:[]});assert.deepEqual(h.feed.value.partial_segments,[]);
 h.feed.accept(initial('3'));assert.deepEqual(h.feed.value.partial_segments,[]);
});
test('validate every partial before committing durable rows cursor or live projection',()=>{
 const h=fixture();h.feed.accept(initial('1',{partial_segments:[partial()]}));const before=structuredClone(h.feed.value),serial=h.feed.projectionSerial;
 const invalid=[null,{},[partial(),partial({id:'another',segment_id:'another'})],Array.from({length:65},(_,i)=>partial({track_id:'t'+i})),
  ...[{segment_id:'bad/id'},{id:'different'},{track_id:'../bad'},{track_id:'unknown'},{session_id:'other'},{session_id:undefined},{revision:0},{revision:1.5},{revision:Number.MAX_SAFE_INTEGER+1},{source_revision:0},{source_revision:undefined},{source_revision:'1'},{start_ms:-1},{end_ms:Infinity},{end_ms:-1},{start_ms:201},{source_text:'x'.repeat(2001)},{source_text:4},{is_final:true},{is_final:0},{translated_text:'not allowed'},{translated_text:false},{cursor:'1'},{event_id:null},{type:'asr.final'},{epoch:-1}].map(patch=>[partial(patch)])];
 for(const partial_segments of invalid){assert.throws(()=>h.feed.accept({...envelope([event('2')]),partial_segments}));assert.equal(h.feed.cursor,'1');assert.equal(h.feed.projectionSerial,serial);assert.deepEqual(h.feed.value,before);}
 assert.throws(()=>h.feed.accept(initial('2',{partial_segments:[partial(),partial({track_id:'foreign'})]})));assert.deepEqual(h.feed.value,before);
 assert.throws(()=>h.feed.accept(initial('2',{segments:[partial()]})));assert.deepEqual(h.feed.value,before);
});
test('64 distinct tracks are bounded independently of durable history and partial output drops human metadata',()=>{
 const h=fixture({maxSegments:1}),tracks=Array.from({length:64},(_,i)=>({id:'t'+i})),partial_segments=tracks.map(({id})=>partial({track_id:id,human_edit_version:99,reviewed_source_text:'private human fixture',history:['not durable']}));
 h.feed.accept(initial('1',{tracks,partial_segments}));assert.equal(h.feed.value.partial_segments.length,64);assert.equal(h.feed.value.segments.length,1);
 assert.doesNotMatch(JSON.stringify(h.feed.value.partial_segments),/human|history/);
});
test('durable final suppresses same-key partial on initial pages live updates and stale snapshots',()=>{
 const h=fixture();h.feed.accept(initial('1',{partial_segments:[partial({id:'seg',segment_id:'seg'})]}));assert.deepEqual(h.feed.value.partial_segments,[]);
 h.feed.accept({...envelope([event('2',{type:'asr.final',id:'live',segment_id:'live',is_final:true})]),partial_segments:[partial({revision:500})]});assert.deepEqual(h.feed.value.partial_segments,[]);
 h.feed.accept({...envelope([],'2'),partial_segments:[partial({revision:1000})]});assert.deepEqual(h.feed.value.partial_segments,[]);
 h.feed.accept({...initial('3',{segments:[],partial_segments:[partial({revision:2000})]}),resync_required:true});assert.deepEqual(h.feed.value.partial_segments,[]);
});
test('metadata snapshots replace and copy their separate projection without moving durable cursor',async()=>{
 const h=fixture();h.feed.accept(initial('8',{partial_segments:[partial()]}));await h.feed.refreshSnapshot(async()=>snap({partial_segments:[partial({source_text:'metadata fixture'})]}));
 assert.equal(h.feed.cursor,'8');assert.equal(h.feed.value.partial_segments[0].source_text,'metadata fixture');
 h.updates.at(-1)[0].partial_segments.length=0;assert.equal(h.feed.value.partial_segments.length,1);
 await h.feed.refreshSnapshot(async()=>snap());assert.deepEqual(h.feed.value.partial_segments,[]);assert.equal(h.feed.cursor,'8');
});
test('metadata begun before a same-cursor poll cannot restore stale or cleared partial projection',async()=>{
 for(const next of [[partial({source_text:'new poll fixture'})],[]]){
  const h=fixture(),wait=deferred();h.feed.accept(initial('1',{partial_segments:[partial()]}));const pending=h.feed.refreshSnapshot(()=>wait.promise);
  h.feed.accept({...envelope([]),partial_segments:next});wait.resolve(snap({partial_segments:[partial({source_text:'stale metadata fixture'})],permissions:{read:true,capture:false}}));await pending;
  assert.deepEqual(h.feed.value.partial_segments.map(x=>x.source_text),next.map(x=>x.source_text));assert.equal(h.feed.value.permissions.capture,false);assert.equal(h.feed.cursor,'1');
 }
});
test('reset destroy and late old-scope metadata clear partial projection',async()=>{
 const h=fixture(),wait=deferred();h.feed.accept(initial('1',{partial_segments:[partial()]}));const pending=h.feed.refreshSnapshot(()=>wait.promise);
 h.feed.reset({sessionId:'other',scope:'different'});wait.resolve(snap({partial_segments:[partial()]}));assert.equal(await pending,null);assert.equal(h.feed.value,null);
 h.feed.reset({sessionId:'s',scope:'again'});h.feed.accept(initial('1',{partial_segments:[partial()]}));h.feed.destroy();assert.equal(h.feed.value,null);assert.equal(h.feed.cursor,'0');
});
