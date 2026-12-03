// Pure, app-local session-role page wire model. No I/O or retained directory state.
const MAX=Number.MAX_SAFE_INTEGER;
const error=code=>Object.assign(new Error(code),{code});
const own=(value,key)=>Object.hasOwn(value,key);
const id=value=>typeof value==='string'&&value.length>=1&&value.length<=128&&!/[^A-Za-z0-9_-]/.test(value);
const cursor=value=>typeof value==='string'&&value.length<=16&&/^(0|[1-9][0-9]*)$/.test(value)&&! /[^0-9]/.test(value)&&Number(value)<=MAX;
const pin=value=>typeof value==='string'&&value.length===64&&!/[^0-9a-f]/.test(value);
function object(value,code){if(!value||typeof value!=='object'||Array.isArray(value)||![Object.prototype,null].includes(Object.getPrototypeOf(value)))throw error(code);return value;}
function keys(value,allowed,required,code){object(value,code);if(Reflect.ownKeys(value).some(key=>!allowed.includes(key))||required.some(key=>!own(value,key)))throw error(code);return value;}
function array(value,max){if(!Array.isArray(value)||value.length>max)throw error('manage_invalid_response');for(let i=0;i<value.length;i++)if(!own(value,i))throw error('manage_invalid_response');return value;}
function options(value,scope,code){
  keys(value,scope?['tenantId','sessionId','after','version']:['after','version'],scope?['tenantId','sessionId']:[],code);
  const after=own(value,'after')?value.after:'0',version=own(value,'version')?value.version:null;
  if(!cursor(after)||version!==null&&!pin(version)||after!=='0'&&version===null||scope&&(!id(value.tenantId)||!id(value.sessionId)))throw error(code);
  return {after,version};
}
export function rolePagePath(sessionId,request={}){
  if(!id(sessionId))throw error('manage_invalid_request');const {after,version}=options(request,false,'manage_invalid_request');
  return '/v1/sessions/'+sessionId+'/roles?page_size=20&after='+after+(version===null?'':'&directory_version='+version);
}
export function validateRolePage(value,request){
  const code='manage_invalid_response',{after,version}=options(request,true,code);
  keys(value,['roles','directory_page'],['roles','directory_page'],code);
  const raw=value.directory_page,fields=['kind','tenant_id','session_id','version','page_size','after','next','previous','row_cursors'];
  keys(raw,fields,fields,code);
  if(raw.kind!=='roles'||raw.tenant_id!==request.tenantId||raw.session_id!==request.sessionId||!pin(raw.version)||version!==null&&raw.version!==version||raw.page_size!==20||raw.after!==after)throw error(code);
  const seen=new Set(),roles=array(value.roles,20).map(row=>{
    object(row,code);if(['user_id','role','revoked','version'].some(key=>!own(row,key))||!id(row.user_id)||!['viewer','collector','controller'].includes(row.role)||(row.revoked!==0&&row.revoked!==1)||typeof row.version!=='number'||!Number.isSafeInteger(row.version)||row.version<1)throw error(code);
    const key=row.user_id+'|'+row.role;if(seen.has(key))throw error(code);seen.add(key);
    return Object.freeze({user_id:row.user_id,role:row.role,revoked:row.revoked,version:row.version});
  });
  const row_cursors=array(raw.row_cursors,20).slice();if(row_cursors.length!==roles.length)throw error(code);
  let prior=Number(after);for(const item of row_cursors){if(!cursor(item)||Number(item)<=prior)throw error(code);prior=Number(item);}
  if(after==='0'?raw.previous!==null:!cursor(raw.previous)||Number(raw.previous)>=Number(after))throw error(code);
  if(raw.next!==null&&(!cursor(raw.next)||roles.length!==20||raw.next!==row_cursors.at(-1)))throw error(code);
  const directory_page=Object.freeze({kind:'roles',tenant_id:request.tenantId,session_id:request.sessionId,version:raw.version,page_size:20,after,next:raw.next,previous:raw.previous,row_cursors:Object.freeze(row_cursors)});
  return Object.freeze({roles:Object.freeze(roles),directory_page});
}
