/** Actual no-socket API responses through extension policy parsers. No browser or native runtime. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {validateRoleDocument,validateGlossaryDocument,validateRetentionDocument,parseGlossaryText,formatGlossaryText,parseRetentionDays} from '../../apps/chrome-extension/src/session-management.mjs';
const root=fileURLToPath(new URL('../../',import.meta.url));
const python=process.env.CANTO_PYTHON||path.join(root,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
const raw=execFileSync(python,['-X','utf8','-B','tests/boundaries/session_management_wire_fixture.py'],{cwd:root,encoding:'utf8',timeout:30000,maxBuffer:1048576,stdio:['ignore','pipe','pipe']});
const response=JSON.parse(raw);

test('actual role GET/int and POST/bool, null/empty/literal effective glossary and expired policy agree with extension parsers',()=>{
 assert.equal(typeof response.roles.roles[0].revoked,'number');assert.equal(typeof response.role_saved.role.revoked,'boolean');
 const loaded=validateRoleDocument(response.roles),saved=validateRoleDocument(response.role_saved,true);
 assert.ok(loaded.roles.every(row=>typeof row.revoked==='boolean'));assert.equal(saved.role.version,2);assert.equal(saved.role.revoked,true);
 const [inherited,empty,literal,reset]=response.glossaries.map(validateGlossaryDocument);
 assert.equal(inherited.entries,null);assert.equal(inherited.override,false);assert.deepEqual(empty.entries,[]);assert.equal(empty.override,true);
 assert.equal(literal.entries[0].source,' ＡＢＣ ');assert.equal(literal.effective.entries[1].source,'e\u0301');
 assert.deepEqual(parseGlossaryText(formatGlossaryText(literal.entries)),literal.entries);assert.equal(reset.entries,null);assert.equal(reset.effective.version,'tenant0/session3');
 for(const document of response.glossaries)assert.equal(validateGlossaryDocument(document).applies_to,'future_segments');
 const policies=response.policies.map(doc=>validateRetentionDocument(doc,'session'));
 assert.equal(policies[1].retention_days,0);assert.equal(policies[1].expires_at,null);assert.equal(policies[2].expired,true);assert.equal(policies[2].accessible,false);
 assert.deepEqual(policies[2],policies[3]);assert.equal(policies[2].original_audio_stored,false);assert.equal(policies[2].deletion_scope,'local_sqlite_content');
 assert.equal(parseRetentionDays('0'),0);assert.equal(parseRetentionDays('365'),365);
});

test('wire validators reject malformed numeric roles, mixed inheritance/effective policy and false deletion guarantees',()=>{
 const roles=structuredClone(response.roles);roles.roles[0].revoked=true;assert.throws(()=>validateRoleDocument(roles));
 const saved=structuredClone(response.role_saved);saved.role.revoked=1;assert.throws(()=>validateRoleDocument(saved,true));
 for(const mutate of [doc=>doc.override=false,doc=>doc.effective.version+='\n',doc=>doc.effective.entries[0].source='not the override',doc=>doc.content_hash='a'.repeat(64)+'\n']){
  const doc=structuredClone(response.glossaries[2]);mutate(doc);assert.throws(()=>validateGlossaryDocument(doc));
 }
 for(const mutate of [doc=>doc.original_audio_stored=true,doc=>doc.deletion_scope='all_backups_erased',doc=>doc.needs_contract=[],doc=>doc.retention_days=true,doc=>doc.accessible=true]){
  const doc=structuredClone(response.policies[2]);mutate(doc);assert.throws(()=>validateRetentionDocument(doc,'session'));
 }
 assert.throws(()=>validateRetentionDocument(response.policies[0],'other-session'));
 for(const value of ['00','+1','1.0','1\n','366','１２'])assert.throws(()=>parseRetentionDays(value));
});
