/** One in-memory creation operation. It never retries automatically or stores credentials. */
function stable(value) {
 if(value===null||typeof value==='string'||typeof value==='boolean'||typeof value==='number'&&Number.isFinite(value))return JSON.stringify(value);
 if(Array.isArray(value))return '['+Array.from(value,stable).join(',')+']';
 const prototype=value&&typeof value==='object'?Object.getPrototypeOf(value):undefined;
 if(value&&(prototype===null||prototype&&Object.getPrototypeOf(prototype)===null&&Object.prototype.toString.call(value)==='[object Object]'))return '{'+Object.keys(value).sort().map(key=>JSON.stringify(key)+':'+stable(value[key])).join(',')+'}';
 throw new TypeError('Creation request must be finite JSON data');
}
export function validCreationKey(value){return typeof value==='string'&&/^[A-Za-z0-9_-]{16,128}$/.test(value);}
export class CreationOperation {
 constructor({randomUUID=()=>globalThis.crypto.randomUUID(),ttlMilliseconds=24*60*60*1000,now=()=>globalThis.performance.now()}={}){
  if(typeof randomUUID!=='function'||!Number.isFinite(ttlMilliseconds)||ttlMilliseconds<=0)throw new TypeError('Creation key configuration is invalid');
  Object.assign(this,{randomUUID,ttlMilliseconds,now});this.current=null;
 }
 begin(scope,body){
  if(typeof scope!=='string'||scope.length>2048)throw new TypeError('Creation scope is invalid');
  const canonical=stable(body),at=this.now();
  if(this.current&&this.current.scope===scope&&this.current.body===canonical){
   if(at-this.current.created>=this.ttlMilliseconds)throw Object.assign(new Error('创建重试窗口已过期，请先核对已有资源，再明确开始新操作。'),{code:'idempotency_window_expired'});
   return this.current;
  }
  const key=this.randomUUID();if(!validCreationKey(key))throw new TypeError('Creation key generator returned invalid key');
  this.current=Object.freeze({key,scope,body:canonical,created:at});return this.current;
 }
 succeed(operation){if(this.current===operation)this.current=null;}
 reset(){this.current=null;}
}
