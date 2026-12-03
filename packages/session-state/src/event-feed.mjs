/** Authorized incremental polling state. Call poll explicitly; this module starts no timer. */
import {mergeSegments,orderedSegments} from './session-state.mjs';
const MAX_CURSOR=9223372036854775807n;
const id=value=>typeof value==='string'&&/^[A-Za-z0-9_-]{1,128}$/.test(value);
const record=value=>value&&typeof value==='object'&&!Array.isArray(value);
const integer=value=>Number.isSafeInteger(value)&&value>=0;
const fail=code=>Object.assign(new Error('字幕事件响应无效，请重新同步。'),{code});
export function eventCursor(value){
 if(typeof value!=='string'||!/^(0|[1-9][0-9]{0,18})$/.test(value)||BigInt(value)>MAX_CURSOR)throw fail('invalid_event_cursor');
 return BigInt(value);
}
function segment(row,sessionId){
 const segmentId=row?.segment_id??row?.id;
 if(!record(row)||!id(segmentId)||!id(row.track_id)||(row.session_id!==undefined&&row.session_id!==sessionId)||
  row.is_final===false||!integer(row.revision)||!integer(row.source_revision??row.revision)||!integer(row.start_ms)||!integer(row.end_ms)||row.end_ms<row.start_ms)throw fail('invalid_event_segment');
 for(const key of ['source_text','translated_text','reviewed_source_text','reviewed_translated_text']){
  if(row[key]!=null&&(typeof row[key]!=='string'||Array.from(row[key]).length>20000))throw fail('invalid_event_segment');
 }
 return {...row,id:segmentId,segment_id:segmentId,session_id:sessionId};
}
const segmentKey=row=>row.track_id+':'+(row.segment_id??row.id);
/** A replace-only, bounded live projection. Never pass these rows to the durable reducer. */
export function partialSegments(value,sessionId,tracks){
 if(value===undefined)return [];
 if(!Array.isArray(value)||value.length>64)throw fail('invalid_partial_projection');
 const known=Array.isArray(tracks)&&tracks.length?new Set(tracks.filter(record).map(track=>track.id).filter(id)):null,seen=new Set();
 return value.map(row=>{
  const segmentId=row?.segment_id??row?.id;
  if(!record(row)||!id(sessionId)||!id(segmentId)||!id(row.track_id)||(row.id!==undefined&&row.id!==segmentId)||
   row.session_id!==sessionId||(known&&!known.has(row.track_id))||seen.has(row.track_id)||
   !Number.isSafeInteger(row.revision)||row.revision<=0||!Number.isSafeInteger(row.source_revision)||row.source_revision<=0||
   !integer(row.start_ms)||!integer(row.end_ms)||row.end_ms<row.start_ms||typeof row.source_text!=='string'||Array.from(row.source_text).length>2000||
   row.is_final!==false||(Object.hasOwn(row,'translated_text')&&row.translated_text!==null)||Object.hasOwn(row,'cursor')||Object.hasOwn(row,'event_id')||
   (row.type!==undefined&&row.type!=='asr.partial')||(row.epoch!==undefined&&(!integer(row.epoch)||row.epoch>0xffffffff))||
   (row.model_profile_version!==undefined&&!id(row.model_profile_version)))throw fail('invalid_partial_projection');
  seen.add(row.track_id);
  const result={id:segmentId,segment_id:segmentId,session_id:sessionId,track_id:row.track_id,revision:row.revision,source_revision:row.source_revision,
   start_ms:row.start_ms,end_ms:row.end_ms,source_text:row.source_text,translated_text:null,is_final:false};
  for(const key of ['type','model_profile_version'])if(Object.hasOwn(row,key))result[key]=row[key];
  return result;
 });
}
const draftId=value=>typeof value==='string'&&value.length>=1&&value.length<=128&&!/[^A-Za-z0-9_-]/.test(value);
const draftFields=['session_id','track_id','segment_id','source_revision','revision','start_ms','end_ms','source_text','translated_text','is_final','kind','source_basis','model_profile_version'];
const draftText=value=>typeof value==='string'&&value.trim().length>0&&Array.from(value).length<=2000&&
 Array.from(value).every(character=>!/[\p{Cs}\p{Cf}]/u.test(character)&&(!/\p{Cc}/u.test(character)||/\s/u.test(character)));
/** Ephemeral candidate translations, tied to exactly the current source partial. Never durable input. */
export function translationDrafts(value,sessionId,partials,durable,tracks){
 if(value===undefined)return [];
 if(!Array.isArray(value)||value.length>64)throw fail('invalid_translation_drafts');
 const known=tracks===undefined?null:new Set(Array.isArray(tracks)?tracks.filter(record).map(track=>track.id).filter(id):[]),seen=new Set();
 // Validate every row, including stale/detached candidates, before filtering any of them.
 const candidates=Array.from(value,row=>{
  if(!record(row)||!draftId(sessionId)||Reflect.ownKeys(row).some(key=>!draftFields.includes(key)&&key!=='type')||
   draftFields.some(key=>!Object.hasOwn(row,key))||row.session_id!==sessionId||!draftId(row.session_id)||!draftId(row.track_id)||!draftId(row.segment_id)||
   (known&&!known.has(row.track_id))||seen.has(row.track_id)||!draftId(row.model_profile_version)||
   !Number.isSafeInteger(row.source_revision)||row.source_revision<1||!Number.isSafeInteger(row.revision)||row.revision<1||
   !integer(row.start_ms)||row.start_ms>7200000||!integer(row.end_ms)||row.end_ms>7200000||row.end_ms<row.start_ms||
   !draftText(row.source_text)||!draftText(row.translated_text)||row.is_final!==false||row.kind!=='translation-draft'||
   !['observed-prefix','max-wait'].includes(row.source_basis)||(Object.hasOwn(row,'type')&&row.type!=='translation.partial'))throw fail('invalid_translation_drafts');
  seen.add(row.track_id);
  const result=Object.fromEntries(draftFields.map(key=>[key,row[key]]));
  if(Object.hasOwn(row,'type'))result.type=row.type;
  return result;
 });
 const live=new Map((partials??[]).map(row=>[segmentKey(row),row])),finals=new Set((durable??[]).filter(row=>row.is_final!==false).map(segmentKey));
 return candidates.filter(row=>{
  const source=live.get(segmentKey(row));
  return source?.is_final===false&&source.session_id===sessionId&&!finals.has(segmentKey(row))&&source.source_revision===row.source_revision&&
   source.start_ms===row.start_ms&&source.end_ms===row.end_ms&&typeof source.source_text==='string'&&source.source_text.startsWith(row.source_text);
 });
}
function withoutFinals(partials,durable){
 const finals=new Set(durable.filter(row=>row.is_final!==false).map(segmentKey));
 return partials.filter(row=>!finals.has(segmentKey(row)));
}
function snapshot(value,sessionId,maxSegments){
 if(!record(value)||value.id!==sessionId||!Array.isArray(value.segments)||value.segments.length>maxSegments||!Array.isArray(value.tracks)||value.tracks.length>100)throw fail('invalid_event_snapshot');
 const result=structuredClone(value);
 result.segments=value.segments.map(row=>segment(row,sessionId));
 result.partial_segments=partialSegments(value.partial_segments,sessionId,value.tracks);
 result.translation_drafts=translationDrafts(value.translation_drafts,sessionId,result.partial_segments,result.segments,value.tracks);
 return result;
}
export class SessionEventFeed {
 constructor({onSnapshot=()=>{},onError=()=>{},onInvalidate=()=>{},maxSegments=10000}={}){
  if(!Number.isSafeInteger(maxSegments)||maxSegments<1||maxSegments>10000)throw new TypeError('Invalid segment budget');
  Object.assign(this,{onSnapshot,onError,onInvalidate,maxSegments});this.generation=0;this.sessionId='';this.scope='';this.cursor='0';this.value=null;this.pending=null;this.controller=null;this.metadataGeneration=0;this.projectionSerial=0;
 }
 reset({sessionId='',scope=''}={}){
  if(sessionId&&!id(sessionId))throw fail('invalid_session_id');
  if(typeof scope!=='string'||scope.length>2048)throw fail('invalid_event_scope');
  this.generation++;this.metadataGeneration++;this.projectionSerial++;this.controller?.abort();this.controller=null;this.pending=null;
  this.sessionId=sessionId;this.scope=scope;this.cursor='0';this.value=null;
 }
 destroy(){this.reset();}
 current(ticket){return ticket.generation===this.generation&&ticket.scope===this.scope&&ticket.sessionId===this.sessionId;}
 ticket(){return{generation:this.generation,scope:this.scope,sessionId:this.sessionId};}
 invalidate(error,ticket){
  if(!this.current(ticket))return;
  this.reset();this.onInvalidate(error);this.onError(error);
 }
 poll(request){
  if(!this.sessionId)return Promise.resolve(null);
  if(this.pending)return this.pending;
  const ticket=this.ticket(),controller=new AbortController();this.controller=controller;
  const current=()=>this.current(ticket)&&!controller.signal.aborted;
  const operation=(async()=>{
   try{
    const envelope=await Promise.resolve().then(()=>current()?request('/v1/sessions/'+encodeURIComponent(ticket.sessionId)+'/events?after='+this.cursor+'&limit=100',{signal:controller.signal}):null);
    if(!current())return null;
    this.accept(envelope,ticket);
    return this.value;
   }catch(error){
    if(!current())return null;
    if([401,403,404,410].includes(error?.status)){this.invalidate(error,ticket);return null;}
    // A malformed/over-limit page must never advance the accepted cursor.
    this.onError(error);throw error;
   }finally{if(current()){this.pending=null;this.controller=null;}}
  })();
  this.pending=operation;return operation;
 }
 accept(envelope,ticket=this.ticket()){
  if(!this.current(ticket)||!ticket.sessionId)return false;
  if(!record(envelope)||!Array.isArray(envelope.events)||envelope.events.length>100||typeof envelope.resync_required!=='boolean')throw fail('invalid_event_response');
  const received=eventCursor(envelope.cursor),old=eventCursor(this.cursor),isSnapshot=Object.hasOwn(envelope,'snapshot');
  if((old===0n||envelope.resync_required)&&!isSnapshot)throw fail('missing_event_snapshot');
  if(received<old&&!envelope.resync_required)throw fail('event_cursor_regression');
  if(isSnapshot&&envelope.events.length)throw fail('invalid_event_response');
  if(!isSnapshot&&envelope.events.length===0&&received!==old)throw fail('invalid_event_order');
  let next=isSnapshot?snapshot(envelope.snapshot,ticket.sessionId,this.maxSegments):this.value?structuredClone(this.value):null;
  if(!next)throw fail('missing_event_snapshot');
  const partials=Object.hasOwn(envelope,'partial_segments')?partialSegments(envelope.partial_segments,ticket.sessionId,next.tracks):isSnapshot?next.partial_segments:[];
  const drafts=translationDrafts(Object.hasOwn(envelope,'translation_drafts')?envelope.translation_drafts:isSnapshot?next.translation_drafts:undefined,ticket.sessionId,partials,next.segments,next.tracks);
  let rows=mergeSegments(new Map(),next.segments,ticket.sessionId),last=old;
  for(const event of envelope.events){
   if(!record(event)||event.session_id!==ticket.sessionId||!['asr.final','translation.final','warning','session.state'].includes(event.type))throw fail('invalid_event_scope');
   const cursor=eventCursor(event.cursor);
   if(cursor<=last||cursor>received)throw fail('invalid_event_order');
   last=cursor;
   if(event.type==='session.state'){
    if(!['idle','live','draining'].includes(event.state)||!integer(event.version)||typeof event.completed!=='boolean')throw fail('invalid_event_state');
    if(event.version>=Number(next.version??0)){next.state=event.state;next.completed=event.completed;next.version=event.version;}
   }else rows=mergeSegments(rows,[segment(event,ticket.sessionId)],ticket.sessionId);
  }
  if(!isSnapshot&&envelope.events.length&&last!==received)throw fail('invalid_event_order');
  if(rows.size>this.maxSegments)throw fail('event_history_limit');
  next.segments=orderedSegments(rows);
  next.partial_segments=withoutFinals(partials,[...next.segments,...(this.value?.segments??[])]);
  next.translation_drafts=translationDrafts(drafts,ticket.sessionId,next.partial_segments,next.segments,next.tracks);
  this.cursor=envelope.cursor;this.value=next;this.projectionSerial++;
  this.onSnapshot(structuredClone(next),{reason:envelope.resync_required?'resync':isSnapshot?'snapshot':'events',cursor:this.cursor,eventCount:envelope.events.length});
  return true;
 }
 /** Periodic/mutation metadata refresh does not move the event cursor or lose concurrent revisions. */
 async refreshSnapshot(request){
  if(!this.sessionId)return null;
  const ticket=this.ticket(),serial=++this.metadataGeneration,projectionSerial=this.projectionSerial;
  try{
   const value=await request('/v1/sessions/'+encodeURIComponent(ticket.sessionId));
   if(!this.current(ticket)||serial!==this.metadataGeneration)return null;
   const next=snapshot(value?.session??value,ticket.sessionId,this.maxSegments);
   // Replace metadata/permissions and human editions; merge model revisions idempotently.
   const rows=mergeSegments(mergeSegments(new Map(),next.segments,ticket.sessionId),this.value?.segments??[],ticket.sessionId);
   if(rows.size>this.maxSegments)throw fail('event_history_limit');
   if(Number(this.value?.version??0)>Number(next.version??0)){next.version=this.value.version;next.state=this.value.state;next.completed=this.value.completed;}
   next.segments=orderedSegments(rows);
   // A metadata request that began before a newer poll must not restore its old live text.
   next.partial_segments=withoutFinals(projectionSerial===this.projectionSerial?next.partial_segments:this.value?.partial_segments??[],next.segments);
   next.translation_drafts=translationDrafts(projectionSerial===this.projectionSerial?next.translation_drafts:this.value?.translation_drafts,ticket.sessionId,next.partial_segments,next.segments,next.tracks);
   this.value=next;this.projectionSerial++;
   this.onSnapshot(structuredClone(next),{reason:'metadata',cursor:this.cursor,eventCount:0});return this.value;
  }catch(error){
   if(!this.current(ticket)||serial!==this.metadataGeneration)return null;
   if([401,403,404,410].includes(error?.status)){this.invalidate(error,ticket);return null;}
   this.onError(error);throw error;
  }
 }
}
