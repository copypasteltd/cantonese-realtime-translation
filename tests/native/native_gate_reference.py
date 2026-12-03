"""Account/resource/operation lifetime oracle; not any native client implementation."""
from dataclasses import dataclass
from copy import deepcopy
from capture_gate_reference import document,MAX_SAFE

@dataclass(frozen=True)
class GateTicket:
    account:int
    resource:int
    operation:int
    tenant:str
    sid:str

class NativeGateLifecycle:
    def __init__(self):
        self.account=0;self.resource=0;self.operation=0;self.tenant=None;self.sid=None;self.loaded=None;self.confirmed=False;self.busy=None;self.capture_fresh=False;self.posts=[]
    def select(self,tenant='tenant',sid='session'):
        self.resource+=1;self.tenant=tenant;self.sid=sid;self.clear();self.capture_fresh=False
    def login(self):
        self.account+=1;self.select()
    def clear(self):
        self.operation+=1;self.loaded=None;self.confirmed=False;self.busy=None
    def begin(self):
        self.operation+=1;ticket=GateTicket(self.account,self.resource,self.operation,self.tenant,self.sid);self.busy=ticket;return ticket
    def same_account(self,t):return t.account==self.account
    def same_resource(self,t):return self.same_account(t)and(t.resource,t.tenant,t.sid)==(self.resource,self.tenant,self.sid)
    def current(self,t):return self.same_resource(t)and t==self.busy
    def accept(self,t,payload,now=1000,deadline=1300):
        if not self.current(t):return False
        parsed=document(payload,self.sid)
        if now>=deadline:raise ValueError('expired')
        self.loaded={'ticket':t,'document':parsed,'deadline':min(now+300,deadline),'consumed':False};return True
    def finish(self,t):
        if self.busy==t:self.busy=None
    def submit(self,loaded,paused,*,now=1001,read=True,control=True,idle=True,all_ended=True,completed=False):
        if self.loaded is not loaded or loaded is None or loaded['consumed']or not self.same_resource(loaded['ticket']):raise ValueError('reload_required')
        if now>=loaded['deadline']or type(paused)is not bool or paused==loaded['document']['paused']or not self.confirmed:raise ValueError('invalid')
        if not read or not control:raise ValueError('forbidden')
        if not idle or not all_ended or completed:raise ValueError('stop_required')
        if loaded['document']['version']>=MAX_SAFE:raise ValueError('version_overflow')
        t=self.begin();loaded['consumed']=True;self.confirmed=False
        self.posts.append({'expected_version':loaded['document']['version'],'paused':paused,'confirmed':True})
        return t
    def saved(self,t,loaded,paused,payload):
        # Cache update/publication requires current operation and full resource identity.
        if not self.current(t):return False
        parsed=document(payload,t.sid)
        if parsed['version']!=loaded['document']['version']+1 or parsed['paused']is not paused:raise ValueError('receipt')
        self.capture_fresh=False;self.loaded=None;self.confirmed=False;return True
    def denied(self,t,status):
        # Producer authority intentionally precedes ordinary operation cancellation.
        if status==401 and self.same_account(t):self.account+=1;self.select(None,None);return True
        if status in(403,404,410)and self.same_resource(t):self.clear();self.capture_fresh=False;return True
        return False
    def observe(self,*,read=True,control=True,expired=False):
        if not read or not control or expired:self.clear();self.capture_fresh=False
    def refresh_capture(self,allowed):self.capture_fresh=allowed is True
