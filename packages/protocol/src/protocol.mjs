/** CAV1 binary framing. Header is big endian; PCM payload is signed little endian. */
export const HEADER_BYTES = 40;
export const SAMPLE_RATE = 16000;
export const MAX_SAMPLES = 3200;
export const MAX_U64 = (1n << 64n) - 1n;
export class ProtocolError extends Error {
  constructor(code, message) { super(message); this.name='ProtocolError'; this.code=code; }
}
function integer(value, max, name) {
  if (!Number.isInteger(value) || value<0 || value>max) throw new ProtocolError('FORMAT_MISMATCH',name+' is out of range');
  return value;
}
function u64(value,name) {
  if (typeof value === 'string' && !/^(0|[1-9][0-9]*)$/.test(value)) throw new ProtocolError('FORMAT_MISMATCH',name+' must be a decimal string');
  if (typeof value !== 'bigint' && typeof value !== 'string') throw new ProtocolError('FORMAT_MISMATCH',name+' must be bigint or decimal string');
  let n;try{n=BigInt(value);}catch{throw new ProtocolError('FORMAT_MISMATCH',name+' invalid');}
  if(n<0n||n>MAX_U64) throw new ProtocolError('FORMAT_MISMATCH',name+' out of range');return n;
}
export function encodeAudioFrame(input) {
  if(!input || !(input.samples instanceof Int16Array)) throw new ProtocolError('FORMAT_MISMATCH','samples must be Int16Array');
  const samples=input.samples, count=samples.length;
  if(count<1||count>MAX_SAMPLES) throw new ProtocolError('FRAME_TOO_LARGE','1..3200 samples required');
  const out=new ArrayBuffer(HEADER_BYTES+count*2), view=new DataView(out);
  view.setUint32(0,0x43415631);view.setUint8(4,1);view.setUint8(5,0);view.setUint16(6,40);
  view.setUint32(8,integer(input.epoch,0xffffffff,'epoch'));
  const seq=u64(input.seq??input.seqBigInt,'seq'),pts=u64(input.ptsSamples??input.ptsSamplesBigInt,'pts_samples');
  if(pts+BigInt(count)>MAX_U64)throw new ProtocolError('FORMAT_MISMATCH','pts_samples end overflows uint64');
  view.setBigUint64(12,seq);
  view.setBigUint64(20,pts);
  view.setUint32(28,count);view.setUint32(32,count*2);view.setUint32(36,0);
  for(let i=0;i<count;i++)view.setInt16(40+i*2,samples[i],true);
  return out;
}
export function decodeAudioFrame(value) {
  const bytes=value instanceof ArrayBuffer?new Uint8Array(value):ArrayBuffer.isView(value)?new Uint8Array(value.buffer,value.byteOffset,value.byteLength):null;
  if(!bytes||bytes.byteLength<HEADER_BYTES)throw new ProtocolError('FORMAT_MISMATCH','Truncated frame');
  const v=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
  if(v.getUint32(0)!==0x43415631||v.getUint8(4)!==1||v.getUint8(5)!==0||v.getUint16(6)!==40||v.getUint32(36)!==0)throw new ProtocolError('FORMAT_MISMATCH','Unknown header');
  const count=v.getUint32(28), length=v.getUint32(32);
  if(count<1||count>MAX_SAMPLES||length!==count*2||bytes.byteLength!==40+length)throw new ProtocolError('FORMAT_MISMATCH','Inconsistent payload');
  if(v.getBigUint64(20)+BigInt(count)>MAX_U64)throw new ProtocolError('FORMAT_MISMATCH','pts_samples end overflows uint64');
  const samples=new Int16Array(count);for(let i=0;i<count;i++)samples[i]=v.getInt16(40+i*2,true);
  return {epoch:v.getUint32(8),seq:v.getBigUint64(12),ptsSamples:v.getBigUint64(20),sampleCount:count,samples};
}
export function streamUrl(base, path='/v1/streams') {
  const url=new URL(path,base);
  if(!['http:','https:','ws:','wss:'].includes(url.protocol)||url.username||url.password||url.search||url.hash)throw new ProtocolError('INVALID_ORIGIN','Invalid streaming origin');
  if(url.protocol==='http:')url.protocol='ws:';if(url.protocol==='https:')url.protocol='wss:';
  if(url.protocol==='ws:'&&!['localhost','127.0.0.1','[::1]'].includes(url.hostname))throw new ProtocolError('INVALID_ORIGIN','Remote audio requires WSS');return url.href;
}
export function validateSourceType(value) {if(!['mic','tab','system'].includes(value))throw new ProtocolError('NO_AUDIO_TRACK','Unsupported source type');return value;}
