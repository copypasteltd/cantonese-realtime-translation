/** Pure function execution only: no browser, listener, network or native runtime. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {validateRolePage,rolePagePath} from '../../apps/chrome-extension/src/role-pages.mjs';
const version='a'.repeat(64),scope={tenantId:'tenant-A',sessionId:'session-A'};
const row=(i=1,patch={})=>({user_id:'member-'+i,role:'viewer',revoked:i%2,version:2,...patch});
function page({after='0',count=20,next=count===20?String(Number(after)+count):null,previous=after==='0'?null:'0',pin=version}={}){
 return {roles:Array.from({length:count},(_,i)=>row(Number(after)+i+1)),directory_page:{kind:'roles',tenant_id:scope.tenantId,session_id:scope.sessionId,version:pin,page_size:20,after,next,previous,row_cursors:Array.from({length:count},(_,i)=>String(Number(after)+i+1))}};
}
const validate=(value,options={})=>validateRolePage(value,{...scope,...options});
const bad=fn=>assert.throws(fn,{code:'manage_invalid_response'});
const badPath=fn=>assert.throws(fn,{code:'manage_invalid_request'});

test('01 fixed role GET paths retain canonical query ordering and pinned Previous0',()=>{
 assert.equal(rolePagePath('session-A'),'/v1/sessions/session-A/roles?page_size=20&after=0');
 assert.equal(rolePagePath('session-A',{after:'20',version}),'/v1/sessions/session-A/roles?page_size=20&after=20&directory_version='+version);
 assert.equal(rolePagePath('session-A',{after:'0',version}),'/v1/sessions/session-A/roles?page_size=20&after=0&directory_version='+version);
});
test('02 path options reject unsafe IDs unknown keys wrong values and own undefined before construction',()=>{
 for(const sid of [null,undefined,0,'','bad/id','x?x=1','x\n','é','x'.repeat(129)])badPath(()=>rolePagePath(sid));
 for(const options of [null,[],false,{after:undefined},{after:null},{version:undefined},{version:''},{version:'A'.repeat(64)},{after:'1'},{after:'01',version},{page_size:20},{after:'0',token:version}])badPath(()=>rolePagePath('session-A',options));
 assert.equal(rolePagePath('session-A',{version:null}),rolePagePath('session-A'));
});
test('03 public output is detached deeply frozen raw numeric GET data and ignores private row fields',()=>{
 const value=page(),privateValue={};privateValue.cycle=privateValue;value.roles[19].private=privateValue;
 const actual=validate(value);assert.deepEqual(Object.keys(actual).sort(),['directory_page','roles']);
 assert.deepEqual(Object.keys(actual.roles[19]).sort(),['revoked','role','user_id','version']);assert.equal(typeof actual.roles[0].revoked,'number');
 for(const item of [actual,actual.roles,actual.roles[0],actual.directory_page,actual.directory_page.row_cursors])assert.equal(Object.isFrozen(item),true);
 value.roles[0].version=99;value.directory_page.row_cursors[0]='99';assert.equal(actual.roles[0].version,2);assert.equal(actual.directory_page.row_cursors[0],'1');
 assert.throws(()=>{actual.roles.push(row(99));},TypeError);
});
test('04 top-level and all nine metadata keys are exact own fields without legacy fallback',()=>{
 for(const field of ['roles','directory_page']){const value=page();delete value[field];bad(()=>validate(value));}
 const extra=page();extra.private='not copied';bad(()=>validate(extra));
 for(const field of Object.keys(page().directory_page)){const value=page();delete value.directory_page[field];bad(()=>validate(value));}
 for(const field of ['token','rowid','members']){const value=page();value.directory_page[field]=null;bad(()=>validate(value));}
 for(const value of [null,[],{roles:[]},{roles:[],directory_page:null},new Date()])bad(()=>validate(value));
 const symbol=page();symbol.directory_page[Symbol('unknown')]=true;bad(()=>validate(symbol));
});
test('05 complete scope kind pin and actual integer page size must match the request',()=>{
 for(const patch of [{kind:'members'},{tenant_id:'tenant-B'},{session_id:null},{session_id:'session-B'},{version:'A'.repeat(64)},{version:'a'.repeat(63)},{page_size:'20'},{page_size:true},{page_size:19},{after:'1'}]){const value=page();Object.assign(value.directory_page,patch);bad(()=>validate(value));}
 bad(()=>validate(page(),{version:'b'.repeat(64)}));
 for(const options of [{tenantId:undefined},{sessionId:null},{after:undefined},{after:null},{version:undefined},{private:true}])bad(()=>validate(page(),options));
 assert.equal(validate(page(),{version}).directory_page.version,version);
});
test('06 decimal strings are canonical ASCII exact safe integers including the upper boundary',()=>{
 for(const cursor of [0,1,true,null,undefined,'','00','01','-1','+1','1.0','1e2',' 1','1 ','1\n','١','１','9007199254740992','9'.repeat(100)]){
  const value=page({count:1,next:null});value.directory_page.row_cursors[0]=cursor;bad(()=>validate(value));
  badPath(()=>rolePagePath('session-A',{after:cursor,version}));
 }
 const value=page({count:1,next:null});value.directory_page.row_cursors=['9007199254740991'];assert.equal(validate(value).directory_page.row_cursors[0],'9007199254740991');
 const last=page({after:'9007199254740991',count:0,next:null,previous:'9007199254740990'});assert.equal(validate(last,{after:last.directory_page.after,version}).roles.length,0);
});
test('07 every row requires safe identity closed roles positive actual safe version and GET numeric revoked',()=>{
 for(const patch of [{user_id:''},{user_id:'x\n'},{user_id:'é'},{user_id:'a'.repeat(129)},{role:'owner'},{role:'admin'},{revoked:true},{revoked:false},{revoked:'0'},{revoked:null},{revoked:2},{version:0},{version:true},{version:'2'},{version:1.5},{version:Infinity},{version:9007199254740992}]){const value=page();Object.assign(value.roles[19],patch);bad(()=>validate(value));}
 for(const field of ['user_id','role','revoked','version']){const value=page();delete value.roles[19][field];bad(()=>validate(value));}
 const value=page();value.roles[0]=row(1,{role:'collector',version:Number.MAX_SAFE_INTEGER});value.roles[1]=row(1,{role:'controller',revoked:0});assert.equal(validate(value).roles.length,20);
});
test('08 compound duplicates sparse arrays row overflow and malformed final row reject whole documents',()=>{
 const duplicate=page();duplicate.roles[19]={...duplicate.roles[0]};bad(()=>validate(duplicate));
 const tooMany=page({count:21,next:null});bad(()=>validate(tooMany));
 for(const target of ['roles','cursors']){const value=page();delete (target==='roles'?value.roles:value.directory_page.row_cursors)[19];bad(()=>validate(value));}
 for(const final of [null,[],true,new Date()]){const value=page();value.roles[19]=final;bad(()=>validate(value));}
 const value=page();value.roles[19].version=0;const before=structuredClone(value);bad(()=>validate(value));assert.deepEqual(value,before);
});
test('09 aligned row cursors strictly increase beyond after and navigation edges obey full-page rules',()=>{
 for(const cursors of [[],Array(20).fill('1'),Array.from({length:20},(_,i)=>String(20-i)),['0',...Array.from({length:19},(_,i)=>String(i+2))]]){const value=page();value.directory_page.row_cursors=cursors;bad(()=>validate(value));}
 for(const previous of ['0','1',undefined]){const value=page();value.directory_page.previous=previous;bad(()=>validate(value));}
 for(const previous of [null,'20','21','00']){const value=page({after:'20'});value.directory_page.previous=previous;bad(()=>validate(value,{after:'20',version}));}
 for(const next of ['0','19','21',undefined]){const value=page();value.directory_page.next=next;bad(()=>validate(value));}
 bad(()=>validate(page({count:19,next:'19'})));bad(()=>validate(page({count:0,next:'0'})));
 const sparse=page({after:'40',count:2,next:null,previous:'0'});sparse.directory_page.row_cursors=['100','9007199254740991'];assert.equal(validate(sparse,{after:'40',version}).directory_page.previous,'0');
});
test('10 zero and twenty rows are valid without fabricated next edges and requests never mutate input',()=>{
 for(const count of [0,1,19,20]){const value=page({count,next:null}),before=structuredClone(value);assert.equal(validate(value).roles.length,count);assert.deepEqual(value,before);}
 const next=page({after:'20',count:20,next:'40',previous:'0'}),options={...scope,after:'20',version},before=structuredClone(options);
 assert.equal(validateRolePage(next,options).directory_page.next,'40');assert.deepEqual(options,before);
});
