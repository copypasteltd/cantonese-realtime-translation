export const DEFAULT_BASE = 'http://127.0.0.1:18930';
export const fail = code => { const error = new Error(code); error.code = code; return error; };
// Two-argument controller fixtures use only flat string creation bodies. Production
// injects the packaged CreationOperation; no credential or user text is persisted.
export function fallbackCreationOperation(){
  return {current:null,begin(scope,body){
    if(!body||Object.getPrototypeOf(body)!==Object.prototype||Object.values(body).some(value=>typeof value!=='string'))throw fail('invalid_response');
    const canonical=JSON.stringify(body,Object.keys(body).sort()),at=globalThis.performance?.now()??Date.now();
    if(this.current?.scope===scope&&this.current.body===canonical){
      if(at-this.current.created>=86400000)throw fail('idempotency_window_expired');
      return this.current;
    }
    const key=crypto.randomUUID();
    if(!/^[A-Za-z0-9_-]{16,128}$/.test(key))throw fail('invalid_idempotency_key');
    return this.current=Object.freeze({key,scope,body:canonical,created:at});
  },succeed(operation){if(this.current===operation)this.current=null;},reset(){this.current=null;}};
}
export function normalizeBase(value) {
  let url; try {url = new URL(value);} catch {throw fail('invalid_backend');}
  const loopback = ['127.0.0.1','localhost','[::1]'].includes(url.hostname);
  if (!['http:','https:'].includes(url.protocol) || (url.protocol !== 'https:' && !loopback) || url.username || url.password || url.search || url.hash || !['','/'].includes(url.pathname)) throw fail('invalid_backend');
  return url.origin;
}
// Chrome host match patterns cannot narrow by port; network requests still pin full origin.
export const originPattern = base => {const url=new URL(normalizeBase(base));return url.protocol+'//'+url.hostname+'/*';};
export function streamEndpoint(base,path) {
  const httpBase = new URL(normalizeBase(base));
  const url = new URL(path,httpBase);
  if (url.username || url.password || url.search || url.hash || !['http:','https:','ws:','wss:'].includes(url.protocol)) throw fail('invalid_stream_endpoint');
  if (url.host !== httpBase.host || (httpBase.protocol === 'https:' && !['https:','wss:'].includes(url.protocol))) throw fail('invalid_stream_endpoint');
  url.protocol = httpBase.protocol === 'https:' ? 'wss:' : 'ws:';
  return url.href;
}
