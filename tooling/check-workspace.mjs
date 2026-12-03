import fs from 'node:fs/promises';import path from 'node:path';import {fileURLToPath}from'node:url';
const root=path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const apps=['web','chrome-extension','windows','macos','android','ios'];const issues=[];let files=0;
async function walk(dir){const out=[];for(const e of await fs.readdir(dir,{withFileTypes:true})){if(['node_modules','dist','build','bin','obj','.venv','.runtime','.data','.git','__pycache__'].includes(e.name))continue;const p=path.join(dir,e.name);if(e.isDirectory())out.push(...await walk(p));else out.push(p);}return out;}
for(const app of apps){
 const dir=path.join(root,'apps',app);
 try{await fs.access(path.join(dir,'README.md'));}catch{issues.push(app+': missing independent README');}
 try{for(const file of await walk(dir)){files++;if(!/\.(m?js|ts|tsx|json|html|cs|swift|kt|kts|xml|xaml|csproj)$/.test(file))continue;const text=await fs.readFile(file,'utf8');
 for(const other of apps.filter(x=>x!==app)){if(text.includes('apps/'+other+'/')||text.includes('apps\\'+other+'\\')||new RegExp('\\.\\./'+other+'/').test(text))issues.push(path.relative(root,file)+': imports/references another app '+other);}
 if(/方案03_HyMT2|from\s+app\.server|import\s+app\.server/.test(text))issues.push(path.relative(root,file)+': prototype dependency');
 }}catch{issues.push(app+': directory missing');}
}
for(const file of await walk(path.join(root,'services'))){if(!/\.py$/.test(file))continue;const text=await fs.readFile(file,'utf8');if(/(?:^|\n)\s*(?:import sounddevice|from sounddevice)/.test(text))issues.push(path.relative(root,file)+': server audio device dependency');if(/(?:^|\n)\s*(?:import app\.|from app\.)/.test(text))issues.push(path.relative(root,file)+': prototype import');}
console.log(JSON.stringify({checked_apps:apps,files,issues},null,2));if(issues.length)process.exit(1);
