/** Actual API fixture responses through real JS validators; no network/browser/native execution. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {validateHistory as webHistory,historyBaseline,historyQuery} from '../../apps/web/src/history-page.mjs';
import {validateHistory as extensionHistory,createEditPatch} from '../../apps/chrome-extension/src/transcript-content.mjs';
const root=fileURLToPath(new URL('../../',import.meta.url));
const python=process.env.CANTO_PYTHON||path.join(root,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
const raw=execFileSync(python,['-X','utf8','-B','tests/boundaries/history_page_wire_fixture.py'],{cwd:root,encoding:'utf8',timeout:30000,maxBuffer:8*1024*1024,stdio:['ignore','pipe','pipe']});
const value=JSON.parse(raw);
const extensionRequest=req=>({pageSize:req.page_size,machineAfter:req.machine_after,humanAfter:req.human_after,...(req.history_version?{historyVersion:req.history_version}:{})});

test('actual server first middle independent and terminal pages validate in both browser adapters with one latest baseline',()=>{
 for(let index=0;index<value.pages.length;index++){
  const response=value.pages[index],request=value.requests[index];
  const web=webHistory(response,'session','one',request),extension=extensionHistory(response,'session','one',extensionRequest(request));
  assert.deepEqual(web.history_page,extension.history_page);
  const {author_id:_ownerOnlyAuthor,...publicLatest}=web.latest_human_edit;assert.deepEqual(publicLatest,extension.latest_human_edit);
  assert.equal(Object.hasOwn(extension.latest_human_edit,"author_id"),false);
  assert.equal(historyBaseline(web).edit_version,245);assert.equal(historyBaseline(web).source_text,'human-245');
  const patch=createEditPatch(extension,'user changed draft',extension.machine.translated_text,'review');
  assert.deepEqual(patch,{expected_edit_version:245,source_text:'user changed draft',reason:'review'});
  assert.ok(web.history.length<=20&&web.human_edits.length<=20);
  const query=historyQuery(request);assert.ok(query.startsWith('?page_size=20&machine_after='));
 }
 assert.equal(value.pages[2].human_edits[0].edit_version,21);
 assert.equal(value.pages[3].human_edits.length,0);assert.equal(value.pages[3].history.length,0);
});

test('both adapters reject oversized legacy and reject mixed pins or terminal cursor forgery while accepting bounded initial legacy',()=>{
 const initial={page_size:20,machine_after:'0',human_after:'0'};
 assert.throws(()=>webHistory(value.legacy_large,'session','one',initial));assert.throws(()=>extensionHistory(value.legacy_large,'session','one',extensionRequest(initial)));
 assert.equal(webHistory(value.legacy_small,'session','small',initial).history_page,undefined);
 assert.equal(extensionHistory(value.legacy_small,'session','small',extensionRequest(initial)).history_page,undefined);
 const source=value.pages[1],request=value.requests[1];
 for(const mutate of [row=>row.history_page.version='a'.repeat(64),row=>row.history_page.machine_after='01',row=>row.history_page.machine_next='0',row=>row.latest_human_edit.edit_version--]){
  const altered=structuredClone(source);mutate(altered);
  assert.throws(()=>webHistory(altered,'session','one',request));assert.throws(()=>extensionHistory(altered,'session','one',extensionRequest(request)));
 }
 assert.throws(()=>webHistory(value.legacy_small,'session','small',request));assert.throws(()=>extensionHistory(value.legacy_small,'session','small',extensionRequest(request)));
});
