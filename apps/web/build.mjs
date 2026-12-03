import { cp, mkdir } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
const source = fileURLToPath(new URL('./src/', import.meta.url));
const destination = fileURLToPath(new URL('./dist/', import.meta.url));
await mkdir(destination, { recursive: true });
// Shared assets are produced by the coordinating build; never remove or overwrite them.
await cp(source, destination, { recursive: true, force: true });
console.log('Web source copied to apps/web/dist (shared assets preserved).');
