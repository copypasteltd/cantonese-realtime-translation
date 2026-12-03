"""Finite memory-capability model. Not a Chrome worker, timer or HTTP implementation."""
from copy import deepcopy
from dataclasses import dataclass

@dataclass(frozen=True)
class PageCap:
    token:str
    request:str
    scope:int
    expires:int
    pin:str
    after:str
    next:str|None
    previous:str|None
    rows:tuple

@dataclass(frozen=True)
class PageOp:
    request:str
    scope:int
    old:PageCap
    after:str

class RolePageReference:
    def __init__(self):
        self.scope=0;self.cap=None;self.pending=None;self.blocked=False;self.serial=0;self.draft={};self.confirm=False
    def reset(self):
        self.scope+=1;self.cap=None;self.pending=None;self.blocked=False;self.draft={};self.confirm=False
    def initial(self,now,*,auth=900000,content=900000):
        self.serial+=1;self.cap=PageCap('token'+str(self.serial),'request'+str(self.serial),self.scope,min(now+300000,auth,content),'a'*64,'0','20',None,tuple());self.blocked=False
        return self.cap
    def begin(self,token,pin,after,request,now):
        old=self.cap
        if old is None or self.pending is not None or self.blocked or old.expires<=now or old.scope!=self.scope:raise ValueError('reload')
        if token!=old.token or pin!=old.pin or after not in(old.next,old.previous)or after is None:raise ValueError('invalid_cap')
        op=PageOp(request,self.scope,old,after);self.pending=op;self.blocked=True;return op
    def current(self,op):return self.pending is op and self.cap is op.old and self.scope==op.scope
    def publish(self,op,now,*,rows=(),next_cursor=None,previous='0',auth=900000,content=900000):
        if not self.current(op):return False
        expires=min(op.old.expires,auth,content)
        if expires<=now:raise ValueError('expired')
        self.serial+=1;self.cap=PageCap('token'+str(self.serial),op.request,self.scope,expires,op.old.pin,op.after,next_cursor,previous,tuple(deepcopy(rows)))
        self.pending=None;self.blocked=False;self.confirm=False;return True
    def failed(self,op):
        if self.current(op):self.cap=None;self.pending=None;self.blocked=True
    def cancel(self,request,token):
        if self.pending is not None:
            if self.pending.request==request and self.pending.old.token==token:self.failed(self.pending);return True
            return False
        if self.cap is not None and self.cap.request==request and self.cap.token==token:self.cap=None;self.blocked=True;return True
        return False
    def expected(self,user,role,now):
        if self.cap is None or self.blocked or self.cap.expires<=now:raise ValueError('reload')
        return next((r['version']for r in self.cap.rows if r['user_id']==user and r['role']==role),0)
    def saved(self,now):
        if self.cap is None or self.blocked or self.cap.expires<=now:raise ValueError('reload')
        self.blocked=True;self.confirm=False
