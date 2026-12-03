"""Finite requirements oracle only; never executes native JSON/UI/HTTP code."""
from copy import deepcopy
from dataclasses import dataclass
import unicodedata


class ContentReferenceError(ValueError):
    pass


def _text(value,maximum):
    if type(value)is not str or len(value)>maximum:
        raise ContentReferenceError('invalid_text')
    try:value.encode('utf-8','strict')
    except UnicodeError:raise ContentReferenceError('invalid_text')from None
    if any(unicodedata.category(c)=='Cc'and c not in '\t\r\n'for c in value):
        raise ContentReferenceError('invalid_text')
    if not any(not c.isspace()and unicodedata.category(c)[0]not in 'CZ'for c in value):
        raise ContentReferenceError('invalid_text')
    return value


def effective_baseline(history):
    machine=history['machine'];edits=history['human_edits'];latest=edits[-1]if edits else{}
    return {'edit_version':history['edit_version'],
            'source_text':latest.get('source_text')if latest.get('source_text')is not None else machine['source_text'],
            'translated_text':latest.get('translated_text')if latest.get('translated_text')is not None else(machine.get('translated_text')or'')}


def edit_patch(baseline,source,translation,reason=''):
    version=baseline.get('edit_version')
    if type(version)is not int or not 0<=version<=2147483646:
        raise ContentReferenceError('invalid_version')
    payload={'expected_edit_version':version}
    for key,next_value in (('source_text',source),('translated_text',translation)):
        if next_value!=baseline.get(key):payload[key]=_text(next_value,20000)
    if len(payload)==1:raise ContentReferenceError('no_changed_text')
    if reason!='':payload['reason']=_text(reason,1000)
    return payload


@dataclass(frozen=True)
class Ticket:
    identity:int
    serial:int
    workspace:str
    session:str
    segment:str


class TranscriptContentReference:
    def __init__(self):
        self.identity=0;self.serial=0;self.workspace=None;self.session=None;self.segment=None
        self.history=None;self.baseline=None;self.draft=None;self.conflict=False
        self.rows=[];self.query='';self.offset=0;self.busy_owner=None;self.posts=[]

    def replace(self,workspace,session):
        self.identity+=1;self.workspace=workspace;self.session=session;self.clear()

    def clear(self):
        self.serial+=1;self.segment=None;self.history=None;self.baseline=None;self.draft=None
        self.conflict=False;self.rows=[];self.query='';self.offset=0;self.busy_owner=None

    def select(self,segment):
        self.serial+=1;self.segment=segment;self.history=None;self.baseline=None;self.draft=None;self.conflict=False
        ticket=self.ticket();self.busy_owner=ticket;return ticket

    def ticket(self):return Ticket(self.identity,self.serial,self.workspace,self.session,self.segment)
    def current(self,ticket):return ticket==self.ticket()

    def load(self,ticket,history):
        if not self.current(ticket):return False
        if history.get('session_id')!=self.session or history.get('segment_id')!=self.segment:return False
        self.history=deepcopy(history);self.baseline=effective_baseline(history)
        self.draft={'source_text':self.baseline['source_text'],'translated_text':self.baseline['translated_text'],'reason':''}
        self.conflict=False;return True

    def update_metadata(self):
        # Ordinary caption polling is not an explicit history reload.
        return None

    def submit(self,ticket,*,allowed=True,active=False,expired=False):
        if not self.current(ticket)or not allowed or active or expired or self.conflict or self.baseline is None:
            raise ContentReferenceError('write_unavailable')
        payload=edit_patch(self.baseline,self.draft['source_text'],self.draft['translated_text'],self.draft['reason'])
        self.posts.append(deepcopy(payload));return payload

    def rejected(self,ticket,status):
        same_identity=(ticket.identity,ticket.workspace,ticket.session)==(self.identity,self.workspace,self.session)
        if status==401 and same_identity:
            self.replace(None,None);return True
        if not self.current(ticket):return False
        if status==409:
            self.conflict=True;return True
        if status in(403,404,410):self.clear();return True
        return False

    def searched(self,ticket,query,offset,rows):
        if not self.current(ticket):return False
        if type(query)is not str or not query.strip()or len(query)>500 or type(offset)is not int or not 0<=offset<=1000000 or len(rows)>50:
            raise ContentReferenceError('invalid_search')
        self.rows=deepcopy(rows);self.query=query;self.offset=offset
        return True

    def release(self,ticket):
        if self.busy_owner==ticket:self.busy_owner=None
