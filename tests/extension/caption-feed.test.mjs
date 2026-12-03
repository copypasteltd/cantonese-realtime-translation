import test from'node:test';import assert from'node:assert/strict';
import{SessionEventFeed}from'../../packages/session-state/src/event-feed.mjs';
import{createCaptionFeed,captionFeedScope}from'../../apps/chrome-extension/src/caption-feed.mjs';
const state=(id='s',gen='a')=>({base:'https://fixture.invalid',authenticated:true,authGeneration:gen,workspace:{id:'t'},selectedSession:{id},run:null});
const segment={id:'seg',segment_id:'seg',track_id:'tr',session_id:'s',revision:1,source_revision:1,start_ms:0,end_ms:200,source_text:'fixture source',translated_text:null};
const snapshot=(patch={})=>({id:'s',state:'idle',version:1,completed:false,tracks:[],segments:[segment],...patch});
const initial=()=>({cursor:'1',resync_required:false,events:[],snapshot:snapshot()});
const empty=()=>({cursor:'1',resync_required:false,events:[]});
const defer=()=>{let resolve,reject;const promise=new Promise((y,n)=>{resolve=y;reject=n;});return{promise,resolve,reject};};
test('adapter routes cursor reads through worker messages without token or arbitrary URL',async()=>{const calls=[];const feed=createCaptionFeed({FeedClass:SessionEventFeed,send:async(type,fields)=>{calls.push({type,fields});return calls.length===1?initial():empty();}});await feed.read(state());await feed.read(state());assert.deepEqual(calls,[{type:'events',fields:{after:'0',limit:100}},{type:'events',fields:{after:'1',limit:100}}]);assert.doesNotMatch(JSON.stringify(calls),/Authorization|token|https:/);});
test('metadata refresh is bounded by interval and never changes event cursor',async()=>{let time=0;const calls=[];const feed=createCaptionFeed({FeedClass:SessionEventFeed,now:()=>time,send:async type=>{calls.push(type);return type==='snapshot'?snapshot({permissions:{capture:false}}):calls.length===1?initial():empty();}});await feed.read(state());time=14999;await feed.read(state());assert.equal(calls.includes('snapshot'),false);time=15000;const result=await feed.read(state());assert.equal(result.permissions.capture,false);assert.equal(calls.filter(x=>x==='snapshot').length,1);});
test('worker revocation code maps to terminal status and rejects old captions',async()=>{for(const code of ['login_required','session_not_found','content_unavailable','workspace_unavailable']){const feed=createCaptionFeed({FeedClass:SessionEventFeed,send:async()=>{throw Object.assign(new Error('fixture failure'),{code});}});await assert.rejects(feed.read(state()),e=>[401,403,404,410].includes(e.status));}});
test('reset or external invalidation drops late response without publication',async()=>{const wait=defer();const feed=createCaptionFeed({FeedClass:SessionEventFeed,send:()=>wait.promise});let valid=true;const p=feed.read(state(),{isCurrent:()=>valid});await Promise.resolve();valid=false;feed.reset();wait.resolve(initial());assert.equal(await p,null);assert.equal(feed.sessionId(),'');});
test('account workspace and selection feed scopes are independent',()=>{const original=state();for(const change of [{...original,authenticated:false},{...original,authGeneration:'b'},{...original,workspace:{id:'other'}},state('other'),{...original,base:'https://other.invalid'}])assert.notEqual(captionFeedScope(original),captionFeedScope(change));});
const partial=(patch={})=>({...segment,id:'live',segment_id:'live',is_final:false,source_text:'live fixture',...patch});
test('render result combines latest partials but feed durable value remains separate and bounded',async()=>{
 let raw,index=0;class InspectFeed extends SessionEventFeed{constructor(options){super(options);raw=this;}}
 const pages=[{...initial(),partial_segments:[partial()]},{...empty(),partial_segments:[partial({id:'new-live',segment_id:'new-live',revision:2,source_text:'latest fixture'})]},{...empty(),partial_segments:[]},{...empty(),partial_segments:[partial()]},empty()];
 const adapter=createCaptionFeed({FeedClass:InspectFeed,send:async()=>pages[index++]});
 for(let i=0;i<pages.length;i++){
  const value=await adapter.read(state());assert.equal(raw.value.segments.length,1);assert.equal(raw.cursor,'1');
  assert.equal(value.segments.length,1+raw.value.partial_segments.length);assert.doesNotMatch(JSON.stringify(raw.value.segments),/live fixture|latest fixture/);
  if(i===0){assert.match(JSON.stringify(value.segments),/live fixture/);value.segments[0].source_text='mutated render copy';value.partial_segments[0].source_text='mutated partial copy';assert.equal(raw.value.segments[0].source_text,'fixture source');assert.equal(raw.value.partial_segments[0].source_text,'live fixture');}
  if(i===1){assert.equal(value.segments.find(row=>row.segment_id==='new-live').source_text,'latest fixture');assert.doesNotMatch(JSON.stringify(value.segments),/live fixture/);}
  if(i===2||i===4)assert.deepEqual(value.partial_segments,[]);
 }
});
test('same-track durable final immediately removes its partial without adapter history contamination',async()=>{
 let index=0;const pages=[{...initial(),partial_segments:[partial()]},{cursor:'2',resync_required:false,events:[{...partial({is_final:true,source_text:'final fixture',revision:2}),type:'asr.final',cursor:'2'}],partial_segments:[partial({revision:99})]}];
 const adapter=createCaptionFeed({FeedClass:SessionEventFeed,send:async()=>pages[index++]});await adapter.read(state());const value=await adapter.read(state());assert.deepEqual(value.partial_segments,[]);assert.equal(value.segments.length,2);assert.match(JSON.stringify(value.segments),/final fixture/);assert.doesNotMatch(JSON.stringify(value.segments),/live fixture/);
});
test('old scope late read cannot restore private partials after workspace or destroy',async()=>{
 const wait=defer();let count=0;const adapter=createCaptionFeed({FeedClass:SessionEventFeed,send:async()=>++count===1?{...initial(),partial_segments:[partial()]}:wait.promise});
 const first=await adapter.read(state());assert.equal(first.partial_segments.length,1);const pending=adapter.read(state());await Promise.resolve();adapter.observe({...state(),workspace:{id:'new-workspace'}});wait.resolve({...empty(),partial_segments:[partial({source_text:'old private fixture'})]});assert.equal(await pending,null);adapter.destroy();assert.equal(adapter.sessionId(),'');
});
test('metadata refresh never merges live projection into durable value',async()=>{
 let raw,time=0,calls=0;class InspectFeed extends SessionEventFeed{constructor(options){super(options);raw=this;}}
 const adapter=createCaptionFeed({FeedClass:InspectFeed,now:()=>time,send:async type=>type==='snapshot'?snapshot({partial_segments:[partial({source_text:'metadata fixture'})]}):++calls===1?initial():empty()});
 await adapter.read(state());time=15000;const value=await adapter.read(state());assert.equal(value.segments.length,2);assert.equal(raw.value.segments.length,1);assert.equal(raw.value.partial_segments[0].source_text,'metadata fixture');assert.equal(raw.cursor,'1');
});
