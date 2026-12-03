import {cp,mkdir} from 'node:fs/promises';
import {dirname,resolve} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
const root=dirname(fileURLToPath(import.meta.url));
export async function build({outDir=resolve(root,'dist')}={}){
  await mkdir(outDir,{recursive:true});await cp(resolve(root,'src'),outDir,{recursive:true});
  return {outDir,sharedRequired:['shared/audio.mjs','shared/audio-core.mjs','shared/input-diagnostics.mjs','shared/audio-profile.mjs','shared/capture-processor.mjs','shared/protocol.mjs','shared/stream-client.mjs','shared/event-feed.mjs','shared/session-state.mjs','shared/creation-key.mjs']};
}
if(process.argv[1]&&import.meta.url===pathToFileURL(resolve(process.argv[1])).href){const result=await build();console.log('Extension source copied to '+result.outDir+'; root integrator must copy packaged shared audio/stream-client dependencies before loading.');}
