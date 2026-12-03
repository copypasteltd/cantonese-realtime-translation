import {captureStream} from './shared/audio.mjs';
import {AudioStreamClient} from './shared/stream-client.mjs';
import {createCaptureEngine} from './offscreen-core.mjs';
import {fail} from './config.mjs';
import {message,installMessageHandler} from './messages.mjs';
// Session bearer remains in trusted SW session storage; only stream tokens cross here.
const renewToken=async fields=>{
  const response=await chrome.runtime.sendMessage(message('worker','track.renew',fields));
  if(!response?.ok)throw fail(response?.error||'token_renewal_failed');
  return response.data;
};
const engine=createCaptureEngine({captureStream,AudioStreamClient,renewToken,mediaDevices:navigator.mediaDevices,AudioContext:globalThis.AudioContext});
installMessageHandler(chrome.runtime,'offscreen','service-worker.mjs',value=>{
  if(value.type==='offscreen.status')return engine.snapshot();
  if(value.type==='offscreen.prepare')return engine.prepare(value.source,value.streamId,{authExpiresAt:value.authExpiresAt});
  if(value.type==='offscreen.attach')return engine.attach(value);
  return engine.stopAll();
});
