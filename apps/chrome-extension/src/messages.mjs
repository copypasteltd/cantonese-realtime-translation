import {EXPORT_ERRORS,EXPORT_MAX_BYTES} from './transcript-export.mjs';
import {CONTENT_ERRORS} from './transcript-content.mjs';
import {CAPTURE_GATE_ERRORS} from './capture-gate.mjs';
import {LOGIN_ERRORS,validLoginPassword} from './login-inventory.mjs';
import {MANAGEMENT_ERRORS,validManagementRequest} from './session-management.mjs';
export const CHANNEL = 'cantonese-captions/v1';
const exportId=value=>typeof value==='string'&&value.length>=16&&value.length<=128&&!/[^A-Za-z0-9_-]/.test(value);
const workerTypes = new Set(['status','configure','login','logout','workspaces.list','workspaces.select','sessions.list','sessions.select','sessions.create','events','start.tab','start.mic','stop.all','snapshot','track.renew','export.prepare','export.authorize','export.chunk','export.commit','export.cancel','content.history','content.search','content.save','content.cancel','manage.roles.load','manage.roles.save','manage.glossary.load','manage.glossary.save','manage.retention.load','manage.retention.save','manage.cancel','captureGate.load','captureGate.save','captureGate.cancel','login.list','login.revoke','login.cancel']);
const identifier=value=>typeof value==='string'&&/^[A-Za-z0-9_-]{1,128}$/.test(value);
// The server cursor is canonical non-negative decimal, bounded by signed int64. Never coerce a JS Number.
export const validCursor=value=>typeof value==='string'&&/^(0|[1-9][0-9]{0,18})$/.test(value)&&BigInt(value)<=9223372036854775807n;
const offscreenTypes = new Set(['offscreen.status','offscreen.prepare','offscreen.attach','offscreen.stopAll']);
export function isOwnSender(sender, runtime, page) {
  if (!sender || sender.id !== runtime.id || sender.tab) return false;
  // Chrome may omit url for a service-worker sender; identity still must be this extension.
  if (page==='service-worker.mjs' && sender.url===undefined) return true;
  if (typeof sender.url !== 'string') return false;
  const base = runtime.getURL('');
  if (!sender.url.startsWith(base)) return false;
  return page ? sender.url === runtime.getURL(page) : [runtime.getURL('sidepanel.html'),runtime.getURL('offscreen.html')].includes(sender.url);
}
export function validMessage(value, target) {
  if (!value || typeof value !== 'object' || Array.isArray(value) || value.channel !== CHANNEL || value.target !== target || typeof value.type !== 'string') return false;
  if(!['worker','offscreen'].includes(target))return false;
  const allowed = target === 'worker' ? workerTypes : offscreenTypes;
  if (!allowed.has(value.type)) return false;
  const fields = {'captureGate.load':['clientRequestId'],'captureGate.save':['clientRequestId','loadToken','paused','expectedVersion','confirmed'],'captureGate.cancel':['clientRequestId','loadToken'],'login.list':['clientRequestId','after'],'login.revoke':['clientRequestId','loadToken','loginId','currentPassword','confirmed'],'login.cancel':['clientRequestId','loadToken'],'manage.roles.load':['clientRequestId','pageSize','after','directoryVersion','loadToken'],'manage.roles.save':['clientRequestId','loadToken','userId','role','revoked','expectedVersion','confirmed'],'manage.glossary.load':['clientRequestId'],'manage.glossary.save':['clientRequestId','loadToken','entries','expectedVersion'],'manage.retention.load':['clientRequestId'],'manage.retention.save':['clientRequestId','loadToken','retentionDays','expectedVersion'],'manage.cancel':['clientRequestId','loadToken'],'content.history':['clientRequestId','segmentId','pageSize','machineAfter','humanAfter','historyVersion','loadToken'],'content.search':['clientRequestId','query','offset'],'content.save':['clientRequestId','loadToken','segmentId','expectedEditVersion','sourceText','translatedText','reason'],'content.cancel':['clientRequestId','loadToken'],'export.prepare':['clientRequestId','format','edition'],'export.authorize':['clientRequestId','receiptId'],'export.chunk':['clientRequestId','receiptId','permitId','offset'],'export.commit':['clientRequestId','receiptId','permitId'],'export.cancel':['clientRequestId','receiptId'],configure:['base'],login:['email','password'],'workspaces.select':['tenantId'],'sessions.select':['sessionId'],'sessions.create':['title','scenario'],events:['after','limit'],'start.tab':['tabId'],'track.renew':['source','sessionId','trackId'],'offscreen.prepare':['source','streamId','authExpiresAt'],'offscreen.attach':['source','url','token','epoch','sessionId','trackId','expiresIn','authExpiresAt']}[value.type] || [];
  if (Object.keys(value).some(key => !['channel','target','type',...fields].includes(key))) return false;
  if(value.type.startsWith('captureGate.')){
    if(!exportId(value.clientRequestId))return false;
    if(value.type==='captureGate.load')return true;
    if(value.type==='captureGate.cancel')return !Object.hasOwn(value,'loadToken')||exportId(value.loadToken);
    return exportId(value.loadToken)&&typeof value.paused==='boolean'&&Number.isSafeInteger(value.expectedVersion)&&value.expectedVersion>=0&&value.expectedVersion<=Number.MAX_SAFE_INTEGER-1&&value.confirmed===true;
  }
  if(value.type.startsWith('login.')){
    if(!exportId(value.clientRequestId))return false;
    if(value.type==='login.list')return !Object.hasOwn(value,'after')||identifier(value.after);
    if(value.type==='login.cancel')return !Object.hasOwn(value,'loadToken')||exportId(value.loadToken);
    return exportId(value.loadToken)&&identifier(value.loginId)&&value.confirmed===true&&validLoginPassword(value.currentPassword);
  }
  if(value.type.startsWith('manage.'))return validManagementRequest(value);
  if(value.type.startsWith('content.')){
    if(!exportId(value.clientRequestId))return false;
    if(value.type==='content.cancel')return !Object.hasOwn(value,'loadToken')||exportId(value.loadToken);
    const unicode=(input,max,meaningful=false)=>{if(typeof input!=='string')return false;let count=0,visible=false;for(const point of input){const cp=point.codePointAt(0);if(++count>max||cp>=0xd800&&cp<=0xdfff||/\p{Cc}/u.test(point)&&!['\t','\r','\n'].includes(point))return false;if(!/[\p{C}\p{Z}\s]/u.test(point))visible=true;}return !meaningful||visible;};
    if(value.type==='content.search')return unicode(value.query,500)&&value.query.length>0&&!!value.query.trim()&&Number.isInteger(value.offset)&&value.offset>=0&&value.offset<=1000000;
    if(typeof value.segmentId!=='string'||value.segmentId.length<1||value.segmentId.length>128||/[^A-Za-z0-9_-]/.test(value.segmentId))return false;
    if(value.type==='content.history'){
      const cursor=input=>typeof input==='string'&&/^(0|[1-9][0-9]*)$/.test(input)&&! /[^0-9]/.test(input)&&input.length<=16&&Number(input)<=Number.MAX_SAFE_INTEGER;
      if(Object.hasOwn(value,'pageSize')&&value.pageSize!==20)return false;
      for(const key of ['machineAfter','humanAfter'])if(Object.hasOwn(value,key)&&!cursor(value[key]))return false;
      if(Object.hasOwn(value,'historyVersion')&&(typeof value.historyVersion!=='string'||value.historyVersion.length!==64||/[^a-f0-9]/.test(value.historyVersion)))return false;
      if(Object.hasOwn(value,'loadToken')&&!exportId(value.loadToken))return false;
      const continuation=Object.hasOwn(value,'loadToken')||Object.hasOwn(value,'historyVersion')||['machineAfter','humanAfter'].some(key=>value[key]!==undefined&&value[key]!=='0');
      return !continuation||exportId(value.loadToken)&&value.pageSize===20&&cursor(value.machineAfter)&&cursor(value.humanAfter)&&typeof value.historyVersion==='string'&&value.historyVersion.length===64&&!/[^a-f0-9]/.test(value.historyVersion);
    }
    if(!exportId(value.loadToken)||!Number.isInteger(value.expectedEditVersion)||value.expectedEditVersion<0||value.expectedEditVersion>2147483646)return false;
    if(!['sourceText','translatedText'].some(key=>Object.hasOwn(value,key)))return false;
    for(const key of ['sourceText','translatedText','reason'])if(Object.hasOwn(value,key)&&!unicode(value[key],key==='reason'?1000:20000,true))return false;
    return true;
  }
  if(value.type.startsWith('export.')){
    if(!exportId(value.clientRequestId))return false;
    if(value.type==='export.prepare')return ['txt','json','srt','vtt'].includes(value.format)&&['machine','reviewed'].includes(value.edition);
    if(value.type==='export.cancel')return value.receiptId===undefined||exportId(value.receiptId);
    if(!exportId(value.receiptId))return false;
    if(value.type==='export.authorize')return true;
    if(!exportId(value.permitId))return false;
    return value.type!=='export.chunk'||Number.isInteger(value.offset)&&value.offset>=0&&value.offset<=EXPORT_MAX_BYTES;
  }
  if (value.type === 'configure') return typeof value.base === 'string' && value.base.length < 2048;
  if (value.type === 'login') return typeof value.email === 'string' && value.email.length < 320 && typeof value.password === 'string' && value.password.length > 0 && value.password.length <= 1024;
  if (value.type === 'start.tab') return Number.isInteger(value.tabId) && value.tabId >= 0;
  if(value.type==='workspaces.select')return identifier(value.tenantId);
  if(value.type==='sessions.select')return identifier(value.sessionId);
  if(value.type==='sessions.create')return typeof value.title==='string'&&value.title.trim().length>0&&value.title.length<=200&&['conversation','meeting'].includes(value.scenario);
  if(value.type==='events')return validCursor(value.after)&&(value.limit===undefined||Number.isInteger(value.limit)&&value.limit>=1&&value.limit<=100);
  if(value.type==='track.renew')return ['tab','mic'].includes(value.source)&&identifier(value.sessionId)&&identifier(value.trackId);
  if(value.authExpiresAt!==undefined&&(!Number.isFinite(value.authExpiresAt)||value.authExpiresAt<=0))return false;
  if(value.type==='offscreen.attach'&&(!identifier(value.sessionId)||!identifier(value.trackId)||!Number.isFinite(value.expiresIn)||value.expiresIn<=0))return false;
  if (value.type === 'offscreen.prepare') return ['tab','mic'].includes(value.source) && (value.source !== 'tab' || typeof value.streamId === 'string' && value.streamId.length > 0 && value.streamId.length < 4096);
  if (value.type === 'offscreen.attach') return ['tab','mic'].includes(value.source) && typeof value.url === 'string' && typeof value.token === 'string' && value.token.length > 0 && value.token.length < 8192 && Number.isInteger(value.epoch) && value.epoch > 0 && value.epoch <= 0xffffffff;
  return true;
}
export const message = (target,type,fields={}) => ({channel:CHANNEL,target,type,...fields});
export function installMessageHandler(runtime,target,page,handle) {
  runtime.onMessage.addListener((value,sender,reply) => {
    if (value?.target !== target) return false;
    const expectedPage=typeof page==='function'?page(value):page;
    if (!expectedPage || !isOwnSender(sender,runtime,expectedPage) || !validMessage(value,target)) {reply({ok:false,error:'invalid_extension_message'}); return false;}
    Promise.resolve().then(() => handle(value)).then(data => reply({ok:true,data}), error => reply({ok:false,error:safeError(error)}));
    return true;
  });
}
export function safeError(error) {
  const code = typeof error?.code === 'string' ? error.code : error?.name;
  const safe = ['NotAllowedError','NotFoundError','NotReadableError','AbortError','SecurityError','permission_required','login_required','login_failed','backend_error','invalid_backend','busy','invoke_current_tab','source_already_active','track_limit','capture_failed','offscreen_unavailable','invalid_stream_endpoint','provider_not_ready','session_cleanup_required','drain_unconfirmed','token_renewal_failed','invalid_response','invalid_extension_message','capture_not_allowed','session_capture_paused','session_completed','session_not_found','resource_not_found','content_expired','content_unavailable','workspace_unavailable','idempotency_conflict','idempotency_result_unavailable','idempotency_resource_deleted','invalid_idempotency_key','idempotency_limit','idempotency_window_expired','creation_recovery_required'];
  return safe.includes(code)||EXPORT_ERRORS.includes(code)||CONTENT_ERRORS.includes(code)||MANAGEMENT_ERRORS.includes(code)||LOGIN_ERRORS.includes(code)||CAPTURE_GATE_ERRORS.includes(code) ? code : 'operation_failed';
}
