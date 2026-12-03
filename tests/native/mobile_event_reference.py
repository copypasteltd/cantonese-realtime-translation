"""Finite mobile request/publication model, not Android/Swift/HTTP/SDK execution."""
from dataclasses import dataclass
from desktop_event_reference import ChangeDetector

@dataclass(frozen=True)
class MobileRead:
    account:int
    resource:int
    run:int
    request:int
    kind:str

class MobileEventFlow:
    def __init__(self):
        self.account=0;self.resource=0;self.run=0;self.request=0;self.active=False;self.stopping=False
        self.detector=ChangeDetector();self.slot=None;self.final_waiting=False;self.rendered_partial=False
        self.metadata_publications=0;self.capture_fresh=False;self.actual_gets=0;self.events_gets=0;self.final_gets=0
    def replace(self):
        self.account+=1;self.resource+=1;self.run+=1;self.active=False;self.stopping=False;self.slot=None;self.final_waiting=False;self.detector.reset();self.rendered_partial=False;self.capture_fresh=False
    def select(self):
        self.resource+=1;self.run+=1;self.active=False;self.stopping=False;self.slot=None;self.final_waiting=False;self.detector.reset();self.rendered_partial=False;self.capture_fresh=False
    def start(self):
        self.run+=1;self.active=True;self.stopping=False;self.detector.reset()
    def begin(self,kind='automatic'):
        if self.slot is not None:return None
        if kind=='automatic'and(not self.active or self.stopping):return None
        self.request+=1;ticket=MobileRead(self.account,self.resource,self.run,self.request,kind);self.slot=ticket
        if kind=='automatic':self.events_gets+=1
        else:
            self.actual_gets+=1
            if kind=='final':self.final_gets+=1
        return ticket
    def same_account(self,ticket):return ticket.account==self.account
    def same_resource(self,ticket):return self.same_account(ticket)and ticket.resource==self.resource
    def current(self,ticket):return self.same_resource(ticket)and ticket.run==self.run and self.slot==ticket
    def event_page(self,ticket,payload,now):
        if not self.current(ticket)or self.stopping:return None
        proposal=self.detector.prepare(payload,now=now)
        if proposal.needs_snapshot:self.actual_gets+=1
        else:self.detector.commit(proposal)
        return proposal
    def publish(self,ticket,proposal=None,volatile=False,now=0):
        if not self.current(ticket):return False
        if proposal is not None and not proposal.needs_snapshot:raise ValueError('quiet_not_snapshot')
        self.rendered_partial=volatile and not self.stopping;self.metadata_publications+=1;self.capture_fresh=True
        if proposal is not None:self.detector.commit(proposal,True,snapshot_volatile=self.rendered_partial)
        else:self.detector.remember_snapshot(now,self.rendered_partial)
        return True
    def stop(self):
        self.run+=1;self.stopping=True;self.rendered_partial=False;self.detector.reset()
    def request_final(self):
        self.final_waiting=True
        if self.slot is not None:return None
        self.final_waiting=False;return self.begin('final')
    def settle(self,ticket):
        if self.slot!=ticket:return None
        self.slot=None
        if self.final_waiting:
            self.final_waiting=False;return self.begin('final')
        return None
    def fail_snapshot(self,ticket,proposal=None):
        if self.current(ticket):
            if proposal is not None:self.detector.abort(proposal)
            self.rendered_partial=False
    def denied(self,ticket,status):
        if status==401 and self.same_account(ticket):self.replace();return True
        if status in(403,404,410)and self.same_resource(ticket):self.select();return True
        return False
