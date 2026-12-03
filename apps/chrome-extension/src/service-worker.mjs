import {createWorkerController} from './worker-core.mjs';
import {installMessageHandler} from './messages.mjs';
import {CreationOperation} from './shared/creation-key.mjs';
const controller=createWorkerController(chrome,fetch,{CreationOperation});
// Chrome 116+ provides getContexts; offscreen outlives a sleeping/restarted worker.
const trusted=chrome.storage.session.setAccessLevel({accessLevel:'TRUSTED_CONTEXTS'});
let reconciliationError=null;
const ready=trusted.then(()=>controller.reconcile()).catch(error=>{reconciliationError=error;});
// Renewal is NOT a UI/content-script capability. Exact offscreen page + own id only.
// Do not wait on reconcile for renewal: reconcile may itself be awaiting an end drain.
installMessageHandler(chrome.runtime,'worker',value=>value.type==='track.renew'?'offscreen.html':'sidepanel.html',async value=>{const account=['login.list','login.revoke','login.cancel'].includes(value.type);await (value.type==='track.renew'||account?trusted:ready);if(reconciliationError&&!account&&!['track.renew','stop.all','login','logout','configure'].includes(value.type))throw reconciliationError;const result=await controller.handle(value);if(value.type!=='track.renew'&&!account)reconciliationError=null;return result;});
chrome.action.onClicked.addListener(tab=>{
  // Invoke sidePanel.open synchronously inside the toolbar's user gesture.
  const opened=chrome.sidePanel.open({tabId:tab.id});
  void Promise.all([opened,controller.selectTab(tab)]).catch(()=>{});
});
chrome.permissions.onRemoved.addListener(()=>{void controller.stopAll().catch(()=>{});});
chrome.tabs.onRemoved.addListener(tabId=>{void chrome.storage.session.get('captionSelectedTab').then(data=>{if(data.captionSelectedTab?.id===tabId)return controller.stopAll();}).catch(()=>{});});
