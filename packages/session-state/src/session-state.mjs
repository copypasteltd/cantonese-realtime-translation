/** Pure scoped reducer. A newer source invalidates the previous translation. */
const keyOf=s=>s.track_id?String(s.track_id)+':'+String(s.id??s.segment_id):String(s.id??s.segment_id);
export function mergeSegments(current,incoming,sessionId){
  const next=new Map([...current].filter(([,s])=>!s.session_id||s.session_id===sessionId));
  for(const segment of incoming??[]){
    if(!segment||typeof segment!=='object'||(segment.session_id&&segment.session_id!==sessionId))continue;
    const id=segment.id??segment.segment_id;if(typeof id!=='string'||!id)continue;
    const key=keyOf(segment),previous=next.get(key),revision=Number(segment.revision??0),source=Number(segment.source_revision??revision);
    if(!Number.isSafeInteger(revision)||revision<0||!Number.isSafeInteger(source)||source<0)continue;
    if(previous){const oldRev=Number(previous.revision??0),oldSource=Number(previous.source_revision??oldRev);
      if(revision<oldRev||source<oldSource)continue;
      if(previous.is_final&&segment.is_final===false&&revision<=oldRev)continue;
    }
    const merged={...previous,...segment,id};
    // Model events and human edits use independent revision clocks.
    const oldHuman=Number(previous?.human_edit_version??0),newHuman=Number(segment.human_edit_version??0);
    if(previous&&oldHuman>newHuman){for(const field of ['human_edit_version','reviewed_source_text','reviewed_translated_text'])if(Object.hasOwn(previous,field))merged[field]=previous[field];}
    if(previous&&source>Number(previous.source_revision??previous.revision??0)&&!Object.hasOwn(segment,'translated_text'))merged.translated_text='';
    next.set(key,merged);
  }
  return next;
}
export function orderedSegments(segments){return [...segments.values()].sort((a,b)=>(a.start_ms??0)-(b.start_ms??0)||keyOf(a).localeCompare(keyOf(b)));}
