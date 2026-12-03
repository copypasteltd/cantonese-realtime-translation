/** Event-feed adapter. Bearer authentication and backend selection remain private to the worker. */
const selectedId=state=>state?.run?.id||state?.selectedSession?.id||state?.lastSessionId||'';
export function captionFeedScope(state){return JSON.stringify([state?.base??'',state?.authenticated===true,state?.authGeneration??null,state?.workspace?.id??null,selectedId(state)]);}
const statusFor=code=>({login_required:401,invalid_auth:401,authentication_required:401,session_not_found:404,resource_not_found:404,content_expired:410,content_unavailable:410,capture_not_allowed:403,workspace_unavailable:403})[code];
export function createCaptionFeed({FeedClass,send,now=()=>Date.now(),metadataInterval=15000}){
 if(typeof FeedClass!=='function'||typeof send!=='function'||!Number.isFinite(metadataInterval)||metadataInterval<1000)throw new TypeError('Caption feed configuration is invalid');
 let scope='',state=null,generation=0,metadataAt=0,invalidated=null;
 const feed=new FeedClass({onInvalidate:error=>{invalidated=error;}});
 const reset=()=>{generation++;scope='';state=null;metadataAt=0;invalidated=null;feed.reset();};
 const observe=next=>{
  const nextScope=captionFeedScope(next);
  if(scope!==nextScope){reset();scope=nextScope;state=next;if(next?.authenticated&&selectedId(next))feed.reset({sessionId:selectedId(next),scope});}
  else state=next;
 };
 async function read(next,{isCurrent=()=>true}={}){
  observe(next);
  if(!next?.authenticated||!selectedId(next)||!isCurrent())return null;
  const ticket=generation,sessionId=selectedId(next),binding=scope;
  const current=()=>ticket===generation&&scope===binding&&isCurrent();
  const request=async(path)=>{
   if(!current())throw Object.assign(new Error('caption scope changed'),{name:'AbortError'});
   let type,fields;
   if(path==='/v1/sessions/'+encodeURIComponent(sessionId)){type='snapshot';fields={};}
   else{
    const target=new URL(path,'https://caption-adapter.invalid');
    if(target.pathname!=='/v1/sessions/'+encodeURIComponent(sessionId)+'/events'||target.searchParams.get('limit')!=='100')throw new Error('Unexpected caption request');
    type='events';fields={after:target.searchParams.get('after'),limit:100};
   }
   try{
    const result=await send(type,fields);
    if(!current())throw Object.assign(new Error('caption scope changed'),{name:'AbortError'});
    return result;
   }catch(error){const status=statusFor(error?.code);if(status)error.status=status;throw error;}
  };
  try{
   const initial=feed.value===null;
   let value=await feed.poll(request);
   if(!current())return null;
   if(invalidated){const error=invalidated;invalidated=null;throw error;}
   if(initial)metadataAt=now();
   else if(now()-metadataAt>=metadataInterval){value=await feed.refreshSnapshot(request);if(!current())return null;if(invalidated){const error=invalidated;invalidated=null;throw error;}metadataAt=now();}
   if(!value)return null;
   // This adapter result is consumed only by caption/status rendering. Keep the feed's
   // durable value and the separate server projection untouched for history/export.
   const projection=structuredClone(value),durable=Array.isArray(projection.segments)?projection.segments:[],key=row=>row.track_id+':'+(row.segment_id??row.id),finals=new Set(durable.map(key));
   const partials=Array.isArray(projection.partial_segments)?projection.partial_segments:[],live=partials.filter(row=>!finals.has(key(row)));
   // FeedClass validates this separate optional projection; never copy a candidate into a segment.
   const sources=new Map(live.map(row=>[key(row),row]));
   const caption_translation_drafts=(Array.isArray(projection.translation_drafts)?projection.translation_drafts:[]).filter(row=>{
    const source=sources.get(key(row));
    return source?.is_final===false&&row.session_id===sessionId&&row.source_revision===source.source_revision&&row.start_ms===source.start_ms&&row.end_ms===source.end_ms&&source.source_text.startsWith(row.source_text);
   }).map(row=>({...row}));
   return {...projection,caption_translation_drafts,segments:[...durable,...live].sort((a,b)=>a.start_ms-b.start_ms||key(a).localeCompare(key(b)))};
  }catch(error){if(!current()||error?.name==='AbortError')return null;throw error;}
 }
 return {read,observe,reset,destroy:reset,scope:()=>scope,sessionId:()=>selectedId(state)};
}
