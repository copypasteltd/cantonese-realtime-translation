// Read-only request tickets cannot cross an auth, backend, workspace or caption-session boundary.
export function createCaptionState(clear) {
  let generation=0,scope=null;
  const invalidate=()=>{generation++;clear();};
  return {
    invalidate,
    observe(state){
      // Keep legacy status fixtures (without workspace/selectedSession) valid. A stopped
      // run can still be read via selectedSession or LAST, without reusing another scope.
      const sessionId=state.run?.id||state.selectedSession?.id||state.lastSessionId||null;
      const next=JSON.stringify([state.base,!!state.authenticated,state.authGeneration??null,state.workspace?.id??null,sessionId]);
      const changed=next!==scope;
      if(changed){scope=next;invalidate();}
      if(!state.authenticated)clear();
      return changed;
    },
    ticket:()=>({generation,scope}),
    accepts:ticket=>!!ticket&&ticket.generation===generation&&ticket.scope===scope
  };
}
