import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs/promises';import path from 'node:path';import{fileURLToPath}from'node:url';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
test('core runtime has no dependencies on prototype source or other client entrypoints',async()=>{
 for(const file of ['packages/protocol/src/protocol.mjs','packages/audio/src/audio.mjs','packages/stream-client/src/stream-client.mjs']){const text=await fs.readFile(path.join(root,file),'utf8');assert(!/方案03|apps\/(web|chrome-extension|windows|macos|android|ios)/.test(text),file);}
 const ag=await fs.readFile(path.join(root,'AGENTS.md'),'utf8');assert(ag.includes('servers never open or enumerate sound devices'));
});
