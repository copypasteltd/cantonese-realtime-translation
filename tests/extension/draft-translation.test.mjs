import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createSidepanel} from '../../apps/chrome-extension/src/sidepanel.mjs';
import {createCaptionFeed} from '../../apps/chrome-extension/src/caption-feed.mjs';
import {SessionEventFeed} from '../../packages/session-state/src/event-feed.mjs';

const html=await readFile(new URL('../../apps/chrome-extension/src/sidepanel.html',import.meta.url),'utf8');
const css=await readFile(new URL('../../apps/chrome-extension/src/sidepanel.css',import.meta.url),'utf8');
const source=await readFile(new URL('../../apps/chrome-extension/src/sidepanel.mjs',import.meta.url),'utf8');
const clone=value=>structuredClone(value);
const deferred=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});return {promise,resolve,reject};};
const turn=()=>new Promise(resolve=>setImmediate(resolve));
async function settle(){await turn();await turn();}
class Node {
  constructor(tag,id=''){this.tagName=tag.toUpperCase();this.id=id;this.children=[];this.attributes=new Map();this.listeners=new Map();this.hidden=false;this.disabled=false;this.className='';this._value='';this._text='';this.replacements=0;}
  get innerHTML(){throw new Error('innerHTML is forbidden');}
  set innerHTML(_value){throw new Error('innerHTML is forbidden');}
  set textContent(value){assert.equal(typeof value,'string');this._text=value;this.children=[];}
  get textContent(){return this._text+this.children.map(child=>child.textContent).join('');}
  set value(value){assert.equal(typeof value,'string');this._value=this.tagName==='SELECT'&&!this.children.some(child=>child.value===value)?'':value;}
  get value(){return this._value;}
  append(...nodes){for(const node of nodes){assert.ok(node instanceof Node);if(node.tagName==='#FRAGMENT'){this.append(...node.children);node.children=[];}else this.children.push(node);}}
  replaceChildren(...nodes){this.replacements++;this.children=[];this._text='';this.append(...nodes);if(this.tagName==='SELECT')this._value=this.children[0]?.value||'';}
  setAttribute(name,value){assert.equal(typeof value,'string');this.attributes.set(name,value);}
  getAttribute(name){return this.attributes.get(name)??null;}
  removeAttribute(name){this.attributes.delete(name);}
  addEventListener(type,listener){if(!this.listeners.has(type))this.listeners.set(type,new Set());this.listeners.get(type).add(listener);}
  removeEventListener(type,listener){this.listeners.get(type)?.delete(listener);}
  dispatch(type){const event={type,target:this,preventDefault(){this.defaultPrevented=true;}};for(const listener of this.listeners.get(type)||[])listener(event);return event;}
}
function strictDOM(){
  const nodes=new Map();for(const match of html.matchAll(/<([a-z][a-z0-9-]*)\b[^>]*\bid="([^"]+)"[^>]*>/g)){assert.ok(!nodes.has(match[2]),'unique HTML ids');const node=new Node(match[1],match[2]);node.hidden=/\bhidden(?:\s|>)/.test(match[0]);nodes.set(node.id,node);}
  const document={activeElement:null,hidden:false,getElementById(id){assert.ok(nodes.has(id),'unknown DOM id: '+id);return nodes.get(id);},createElement(tag){assert.ok(['article','small','p','option'].includes(tag),'unexpected generated tag');return new Node(tag);},createDocumentFragment(){return new Node('#fragment');}};
  const scenario=document.getElementById('scenario');for(const value of ['conversation','meeting']){const option=new Node('option');option.value=value;scenario.append(option);}scenario.value='conversation';
  const window={listeners:new Map(),addEventListener(type,fn){assert.equal(type,'pagehide');this.listeners.set(type,fn);},removeEventListener(type){this.listeners.delete(type);}};
  return {document,window,nodes,$:id=>document.getElementById(id)};
}
const baseStatus=()=>({base:'https://captions.example.test',authenticated:true,authGeneration:'auth-A',authExpiresAt:200000,workspace:{id:'ten-A',name:'私人 A 空间',role:'member'},selectedSession:{id:'ses-A',title:'私人 A 会话',state:'idle',completed:false,permissions:{read:true,capture:true,control:false}},lastSessionId:null,run:null,selectedTabId:7,sources:[]});
const caption=text=>({id:'ses-A',tracks:[{id:'track-A',source_type:'mic'}],segments:[{track_id:'track-A',start_ms:1000,source_text:text,translated_text:'服务真实 fixture 译文'}]});
function harness({state=baseStatus(),snapshot=caption('私人字幕 A'),gum,FeedClass}={}){
  const dom=strictDOM(),calls=[],queues=new Map(),runtimeListeners=new Set(),permissions=[],media=[];let timer,cleared=false,tabQueries=0;
  const control={state:clone(state),snapshot:clone(snapshot),workspaces:[{id:'ten-A',name:'私人 A 空间',role:'member'},{id:'ten-B',name:'团队 B 空间',role:'org_admin'}],sessions:[clone(state.selectedSession),{id:'ses-B',title:'另一个会话',state:'idle',completed:false,permissions:{read:true,capture:true}}].filter(Boolean)};
  const chrome={runtime:{id:'ours',getURL:path=>'chrome-extension://ours/'+path,onMessage:{addListener:fn=>runtimeListeners.add(fn),removeListener:fn=>runtimeListeners.delete(fn)},async sendMessage(value){
    assert.equal(value.channel,'cantonese-captions/v1');assert.equal(value.target,'worker');
    const fields={status:[],snapshot:[],events:['after','limit'],'workspaces.list':[],'workspaces.select':['tenantId'],'sessions.list':[],'sessions.select':['sessionId'],'sessions.create':['title','scenario'],logout:[],login:['email','password'],configure:['base'],'start.tab':['tabId'],'start.mic':[],'stop.all':[]}[value.type];
    assert.ok(fields,'unexpected Chrome message: '+value.type);assert.deepEqual(Object.keys(value).sort(),['channel','target','type',...fields].sort());calls.push(clone(value));
    const queued=queues.get(value.type)?.shift();if(queued){const result=await queued(value);return result?.mockReply??{ok:true,data:clone(result)};}
    let data;if(value.type==='status')data=control.state;else if(value.type==='snapshot')data=control.snapshot;
    else if(value.type==='events')data=value.after==='0'?{cursor:'7',resync_required:false,events:[],snapshot:control.snapshot}:{cursor:value.after,resync_required:false,events:[]};
    else if(value.type==='workspaces.list')data={workspaces:control.workspaces,active_tenant_id:control.state.workspace?.id??null};
    else if(value.type==='sessions.list')data={sessions:control.sessions};
    else if(value.type==='workspaces.select'){control.state={...control.state,workspace:control.workspaces.find(row=>row.id===value.tenantId),selectedSession:null,lastSessionId:null,run:null};data=control.state;}
    else if(value.type==='sessions.select'){control.state={...control.state,selectedSession:control.sessions.find(row=>row.id===value.sessionId),lastSessionId:null,run:null};data=control.state;}
    else if(value.type==='sessions.create'){const session={id:'ses-new',title:value.title,scenario:value.scenario,state:'idle',completed:false,permissions:{read:true,capture:true,owner:true}};control.sessions.push(session);control.state={...control.state,selectedSession:session,run:null,lastSessionId:null};data=control.state;}
    else if(value.type==='logout'){control.state={...control.state,authenticated:false,authGeneration:null,workspace:null,selectedSession:null,lastSessionId:null,run:null,sources:[]};data=control.state;}
    else if(value.type==='configure'){control.state={...control.state,base:value.base,authenticated:false,workspace:null,selectedSession:null,run:null};data=control.state;}
    else if(value.type==='login'){control.state={...baseStatus(),authGeneration:'auth-B'};data=control.state;}
    else if(value.type==='stop.all'){control.state={...control.state,run:null,sources:[]};data=control.state;}
    else data=control.state;return {ok:true,data:clone(data)};
  }},permissions:{request(value){permissions.push(clone(value));return Promise.resolve(true);}},tabs:{query:async value=>{assert.deepEqual(value,{active:true,lastFocusedWindow:true});tabQueries++;return [{id:7}];}}};
  const navigator={mediaDevices:{getUserMedia(value){media.push(clone(value));if(gum)return gum();return Promise.resolve({getTracks:()=>[{stop(){}}]});}}};
  const app=createSidepanel({...dom,chrome,navigator,FeedClass,now:()=>100000,setInterval(fn,ms){assert.equal(ms,1000);timer=fn;return 19;},clearInterval(id){assert.equal(id,19);cleared=true;}});
  return {...dom,app,calls,control,chrome,permissions,media,queue(type,fn){if(!queues.has(type))queues.set(type,[]);queues.get(type).push(fn);},poll:()=>timer(),get cleared(){return cleared;},get tabQueries(){return tabQueries;},runtimeListeners};
}

const partial=(patch={})=>({session_id:'ses-A',track_id:'track-A',segment_id:'live',source_revision:2,revision:2,start_ms:400,end_ms:900,source_text:'粵語原文仲繼續',translated_text:null,is_final:false,...patch});
const draft=(patch={})=>({session_id:'ses-A',track_id:'track-A',segment_id:'live',source_revision:2,revision:1,start_ms:400,end_ms:900,source_text:'粵語原文',translated_text:'普通话候选',is_final:false,kind:'translation-draft',source_basis:'observed-prefix',model_profile_version:'online-profile-v1',...patch});
const final=(patch={})=>({...partial(),segment_id:'done',source_text:'定稿原文',translated_text:'定稿译文',is_final:true,...patch});
const snapshot=(patch={})=>({id:'ses-A',version:8,state:'live',completed:false,permissions:{read:true,capture:true},tracks:[{id:'track-A',source_type:'mic'}],segments:[final()],partial_segments:[partial()],translation_drafts:[draft()],...patch});
const initial=(patch={})=>({cursor:'7',resync_required:false,events:[],snapshot:snapshot(),...patch});
const page=(patch={})=>({cursor:'7',resync_required:false,events:[],partial_segments:[partial()],translation_drafts:[draft()],...patch});

test('adapter projects translations separately while durable and source partial rows and originals stay uncontaminated and cloned',async()=>{
 let raw;class InspectFeed extends SessionEventFeed{constructor(options){super(options);raw=this;}}
 const input=initial(),calls=[];const adapter=createCaptionFeed({FeedClass:InspectFeed,send:async(type,fields)=>{calls.push({type,fields});return input;}});
 const value=await adapter.read(baseStatus());assert.equal(value.caption_translation_drafts[0].translated_text,'普通话候选');assert.equal(value.translation_drafts[0].translated_text,'普通话候选');assert.equal(value.segments.length,2);assert.equal(value.segments.find(row=>row.is_final===false).translated_text,null);
 assert.equal(raw.cursor,'7');assert.equal(raw.value.version,8);assert.equal(raw.value.segments.length,1);assert.doesNotMatch(JSON.stringify(raw.value.segments),/候选|translation-draft|live/);assert.deepEqual(raw.value.partial_segments[0].translated_text,null);
 value.caption_translation_drafts[0].translated_text='render mutation';assert.equal(value.translation_drafts[0].translated_text,'普通话候选');value.partial_segments[0].source_text='source mutation';assert.equal(raw.value.translation_drafts[0].translated_text,'普通话候选');assert.equal(raw.value.partial_segments[0].source_text,'粵語原文仲繼續');assert.equal(input.snapshot.translation_drafts[0].translated_text,'普通话候选');assert.equal(input.snapshot.partial_segments[0].source_text,'粵語原文仲繼續');assert.doesNotMatch(JSON.stringify(calls),/token|Authorization|候选|https:/);adapter.destroy();
});
test('adapter replacement empty omitted stale and final projections cannot turn candidate translation into durable export data',async()=>{
 let index=0,raw;class InspectFeed extends SessionEventFeed{constructor(options){super(options);raw=this;}}
 const pages=[initial(),page({translation_drafts:[]}),page(),{cursor:'7',resync_required:false,events:[]},page({partial_segments:[partial({source_revision:3,revision:3})]}),page({cursor:'8',events:[{...final({segment_id:'live'}),type:'asr.final',cursor:'8'}]})];
 const adapter=createCaptionFeed({FeedClass:InspectFeed,send:async()=>pages[index++]});for(let round=0;round<pages.length;round++){const value=await adapter.read(baseStatus());assert.equal(value.caption_translation_drafts.length,[0,2].includes(round)?1:0);assert.doesNotMatch(JSON.stringify(raw.value.segments),/translation-draft|普通话候选/);assert.ok(raw.value.partial_segments.every(row=>row.translated_text===null));}assert.equal(raw.value.segments.length,2);adapter.destroy();
});
test('adapter metadata refresh preserves separation and scope reset rejects late candidate replies without changing worker request contract',async()=>{
 let time=0,calls=0;const wait=deferred();const adapter=createCaptionFeed({FeedClass:SessionEventFeed,now:()=>time,send:async type=>{if(type==='snapshot')return snapshot({translation_drafts:[draft({source_basis:'max-wait',translated_text:'元数据候选'})]});return ++calls===1?initial():calls===2?page():wait.promise;}});
 await adapter.read(baseStatus());time=15000;const value=await adapter.read(baseStatus());assert.equal(value.caption_translation_drafts[0].source_basis,'max-wait');assert.equal(value.segments.find(row=>row.is_final===false).translated_text,null);
 const pending=adapter.read(baseStatus());await Promise.resolve();adapter.observe({...baseStatus(),workspace:{id:'successor'}});wait.resolve(page({translation_drafts:[draft({translated_text:'迟到私密候选'})]}));assert.equal(await pending,null);adapter.destroy();assert.equal(adapter.sessionId(),'');
});
test('sidepanel renders one intact source and an independent fixed-labeled candidate using textContent and removes it on final',async t=>{
 const value=snapshot({translation_drafts:[draft({translated_text:'<img src=x onerror=fixture>候选'})]});const h=harness({snapshot:value,FeedClass:SessionEventFeed});t.after(()=>h.app.destroy());await h.app.ready;
 const article=h.$('captions').children.find(node=>node.children.some(child=>child.className==='translation-draft'));
 assert.ok(article);assert.equal(article.children.filter(node=>node.className==='original').length,1);assert.equal(article.children.find(node=>node.className==='original').textContent,'粵語原文仲繼續');assert.equal(article.children.filter(node=>node.className==='translated').length,0);
 assert.equal(article.children.find(node=>node.className==='translation-draft-label').textContent,'机器快译草稿·可修订 · 候选依据：观察前缀；非定稿');const candidate=article.children.find(node=>node.className==='translation-draft');assert.equal(candidate.textContent,'<img src=x onerror=fixture>候选');assert.equal(candidate.children.length,0);assert.equal(h.$('captions').children.length,2);
 h.queue('events',()=>page({translation_drafts:[draft({source_basis:'max-wait'})]}));await h.app.refresh();assert.match(h.$('captions').textContent,/候选依据：最长等待/);
 h.queue('events',()=>page({cursor:'8',events:[{...final({segment_id:'live'}),type:'asr.final',cursor:'8'}]}));await h.app.refresh();assert.doesNotMatch(h.$('captions').textContent,/机器快译|候选/);assert.match(h.$('captions').textContent,/定稿译文/);assert.equal(h.media.length,0);
});
test('sidepanel clears all candidate private text on malformed over-limit denied reset and logout boundaries without raw errors',async t=>{
 for(const reply of [{mockReply:{ok:false,error:'content_unavailable'}},page({translation_drafts:[draft({translated_text:0})]}),page({translation_drafts:Array.from({length:65},()=>draft())})]){
  const h=harness({snapshot:snapshot(),FeedClass:SessionEventFeed});t.after(()=>h.app.destroy());await h.app.ready;assert.match(h.$('captions').textContent,/普通话候选/);h.queue('events',()=>reply);await h.app.refresh();assert.equal(h.$('captions').textContent,'');assert.doesNotMatch(h.$('status').textContent,/translation_drafts|普通话候选|invalid_translation/);
 }
 const h=harness({snapshot:snapshot(),FeedClass:SessionEventFeed});t.after(()=>h.app.destroy());await h.app.ready;h.app.render({...baseStatus(),workspace:{id:'other'}});assert.equal(h.$('captions').textContent,'');h.app.render(baseStatus());await h.app.refresh();h.$('logout').dispatch('click');assert.equal(h.$('captions').textContent,'');await settle();assert.equal(h.$('captions').textContent,'');
});
test('sidepanel omitted optional projection clears candidate with source retained and introduces no dependency storage capture or logs',async t=>{
 const h=harness({snapshot:snapshot(),FeedClass:SessionEventFeed});t.after(()=>h.app.destroy());await h.app.ready;h.queue('events',()=>({cursor:'7',resync_required:false,events:[],partial_segments:[partial()]}));await h.app.refresh();assert.doesNotMatch(h.$('captions').textContent,/机器快译|候选/);assert.match(h.$('captions').textContent,/粵語原文仲繼續/);
 assert.deepEqual([...source.matchAll(/^import .* from '([^']+)';$/gm)].map(match=>match[1]).sort(),['./caption-feed.mjs','./caption-state.mjs','./capture-gate-panel.mjs','./capture-gate.mjs','./config.mjs','./content-panel.mjs','./export-panel.mjs','./login-panel.mjs','./management-panel.mjs','./messages.mjs','./offscreen-core.mjs','./session-management.mjs']);assert.doesNotMatch(source,/innerHTML|console\.log|localStorage|sessionStorage|tabs\.create|window\.open/);const adapterSource=await readFile(new URL('../../apps/chrome-extension/src/caption-feed.mjs',import.meta.url),'utf8');assert.doesNotMatch(adapterSource,/^import |mergeSegments|chrome\.|storage|fetch\(/m);assert.equal(h.permissions.length,0);assert.equal(h.media.length,0);
});
