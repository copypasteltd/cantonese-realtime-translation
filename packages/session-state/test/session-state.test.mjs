import test from 'node:test';import assert from 'node:assert/strict';import {mergeSegments,orderedSegments} from '../src/session-state.mjs';
test('revision merges idempotently, stale translation and foreign session cannot overwrite',()=>{
 const a={id:'x',session_id:'A',revision:4,source_revision:5,source_text:'原文',translated_text:'译文',is_final:true,start_ms:100};
 let state=mergeSegments(new Map(),[a],'A');for(let i=0;i<50;i++)state=mergeSegments(state,[a],'A');assert.equal(state.size,1);
 for(const b of [{...a,revision:3,translated_text:'old'},{...a,revision:6,source_revision:3,translated_text:'wrong'},{...a,session_id:'B',revision:8}])state=mergeSegments(state,[b],'A');
 assert.equal(state.get('x').translated_text,'译文');assert.equal(state.get('x').revision,4);
 state=mergeSegments(state,[{id:'y',revision:1,source_revision:1,start_ms:0}],'A');assert.deepEqual(orderedSegments(state).map(x=>x.id),['y','x']);
});
