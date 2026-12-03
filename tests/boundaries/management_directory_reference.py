"""Finite keyset/publication model, independent of SQL and Web DOM implementations."""
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json

def pin(kind,scope,rows):
    data=json.dumps(["directory-reference-v1",kind,scope,sorted(rows,key=lambda r:r["cursor"])],sort_keys=True,ensure_ascii=True,separators=(",",":"))
    return hashlib.sha256(data.encode()).hexdigest()

def page(rows,after=0,size=20):
    ordered=sorted(rows,key=lambda row:row["cursor"])
    if not 1<=size<=20 or type(after)is not int or after<0:raise ValueError("invalid")
    if after and not any(row["cursor"]==after for row in ordered):raise ValueError("anchor")
    following=[r for r in ordered if r["cursor"]>after]
    selected=deepcopy(following[:size])
    next_cursor=selected[-1]["cursor"]if len(following)>size else None
    preceding=[r for r in ordered if r["cursor"]<=after]
    previous=preceding[-size-1]["cursor"]if len(preceding)>size else(0 if after else None)
    return selected,next_cursor,previous

@dataclass(frozen=True)
class Ticket:
    generation:int
    request:int

class DirectoryCard:
    def __init__(self):
        self.generation=0;self.request=0;self.rows=[];self.version=None;self.after=0;self.next=None;self.previous=None;self.valid=False;self.pending=None;self.draft={};self.receipt=None
    def reset(self):
        self.generation+=1;self.rows=[];self.version=None;self.after=0;self.next=None;self.previous=None;self.valid=False;self.pending=None;self.draft={};self.receipt=None
    def begin(self):
        if self.pending is not None:return None
        self.request+=1;ticket=Ticket(self.generation,self.request);self.pending=ticket;return ticket
    def current(self,ticket):return ticket.generation==self.generation and self.pending==ticket
    def publish(self,ticket,rows,version,after,next_cursor,previous):
        if not self.current(ticket):return False
        if len(rows)>20:raise ValueError("page")
        self.rows=deepcopy(rows);self.version=version;self.after=after;self.next=next_cursor;self.previous=previous;self.valid=True;return True
    def invalidate(self):self.valid=False;self.version=None;self.next=None;self.previous=None
    def failed(self,ticket):
        if self.current(ticket):self.invalidate()
    def saved(self,ticket,receipt):
        if not self.current(ticket):return False
        self.invalidate();self.receipt=deepcopy(receipt);return True
    def settle(self,ticket):
        if self.current(ticket):self.pending=None
    def expected_version(self,key):
        if not self.valid:raise ValueError("reload_required")
        return next((row["version"]for row in self.rows if row["key"]==key),0)
