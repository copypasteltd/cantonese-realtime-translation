import fs from 'node:fs/promises';import path from 'node:path';import {fileURLToPath} from 'node:url';import {spawnSync} from 'node:child_process';
const root=path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const targets=['web','chrome-extension'];const option=process.argv.indexOf('--app');
const selected=option>=0?[process.argv[option+1]]:targets;
if(selected.some(x=>!targets.includes(x)))throw new Error('Unknown independent build target');
const shared={'creation-key.mjs':'packages/protocol/src/creation-key.mjs','event-feed.mjs':'packages/session-state/src/event-feed.mjs','protocol.mjs':'packages/protocol/src/protocol.mjs','session-state.mjs':'packages/session-state/src/session-state.mjs','audio.mjs':'packages/audio/src/audio.mjs','audio-core.mjs':'packages/audio/src/audio-core.mjs','audio-profile.mjs':'packages/audio/src/audio-profile.mjs','input-diagnostics.mjs':'packages/audio/src/input-diagnostics.mjs','capture-processor.mjs':'packages/audio/src/capture-processor.mjs','stream-client.mjs':'packages/stream-client/src/stream-client.mjs'};
for(const target of selected){
 const script=path.join(root,'apps',target,'build.mjs');await fs.access(script);
 const result=spawnSync(process.execPath,[script],{cwd:root,stdio:'inherit'});if(result.status!==0)process.exit(result.status||1);
 const out=path.join(root,'apps',target,'dist','shared');await fs.mkdir(out,{recursive:true});
 for(const [name,source]of Object.entries(shared))await fs.copyFile(path.join(root,source),path.join(out,name));
 console.log('BUILT '+target+' (isolated client + published shared libraries)');
}
