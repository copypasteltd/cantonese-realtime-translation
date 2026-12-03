"""Finite event-change detector oracle; no native/SDK or event-to-caption merge implementation."""
from dataclasses import dataclass
import math
import re
MAX_CURSOR=9223372036854775807
MAX_SAFE=9007199254740991

def cursor(value):
    if type(value)is not str or re.fullmatch(r'0|[1-9][0-9]{0,18}',value,flags=re.ASCII)is None or int(value)>MAX_CURSOR:raise ValueError('cursor')
    return int(value)

def identifier(value):
    if type(value)is not str or re.fullmatch(r'[A-Za-z0-9_-]{1,128}',value,flags=re.ASCII)is None:raise ValueError('id')
    return value

def integer(value,minimum=0):
    if type(value)is not int or not minimum<=value<=MAX_SAFE:raise ValueError('integer')
    return value

def text(value,maximum,nonblank=False):
    if type(value)is not str or len(value)>maximum or nonblank and not value.strip()or any(0xD800<=ord(c)<=0xDFFF for c in value):raise ValueError('text')

def segment(row,sid,partial=False):
    if type(row)is not dict or row.get('session_id')!=sid:raise ValueError('segment')
    identifier(row.get('segment_id',row.get('id')));identifier(row.get('track_id'))
    revision=integer(row.get('revision'),1);source=integer(row.get('source_revision'),1)
    if source>revision or partial and source!=revision:raise ValueError('revision')
    if integer(row.get('end_ms'))<integer(row.get('start_ms')):raise ValueError('time')
    text(row.get('source_text'),2000,True)
    if partial:
        if row.get('is_final')is not False or row.get('translated_text')is not None or any(key in row for key in('cursor','event_id')):raise ValueError('partial')
        if row.get('type','asr.partial')!='asr.partial':raise ValueError('partial_type')
        if 'epoch'in row and not 0<=integer(row['epoch'])<=0xFFFFFFFF:raise ValueError('epoch')
    else:
        if row.get('is_final')is not True:raise ValueError('final')
        if row.get('translated_text')is not None:text(row['translated_text'],4000)
        identifier(row.get('model_profile_version'));identifier(row.get('translation_state'))

@dataclass(frozen=True)
class EventSummary:
    after:str
    cursor:str
    count:int
    resync:bool
    snapshot:bool
    volatile:bool


def page(value,sid,after):
    identifier(sid);previous=cursor(after)
    if type(value)is not dict or type(value.get('resync_required'))is not bool:raise ValueError('page')
    final=cursor(value.get('cursor'));events=value.get('events')
    if type(events)is not list or len(events)>100:raise ValueError('events')
    has_snapshot='snapshot'in value;resync=value['resync_required']
    if has_snapshot:
        snapshot=value['snapshot']
        if type(snapshot)is not dict or snapshot.get('id')!=sid or events:raise ValueError('snapshot')
        if snapshot.get('permissions',{}).get('read')is not True:raise ValueError('forbidden')
    elif resync or after=='0':raise ValueError('snapshot_required')
    if final<previous and not(has_snapshot and resync):raise ValueError('backward')
    if not has_snapshot:
        for event in events:
            if type(event)is not dict or event.get('session_id')!=sid:raise ValueError('scope')
            current=cursor(event.get('cursor'))
            if not previous<current<=final or event.get('event_id')!='evt_'+event['cursor']:raise ValueError('order')
            created=event.get('created')
            if type(created)not in(int,float)or not math.isfinite(created)or not 0<=created<=253402300799:raise ValueError('created')
            kind=event.get('type')
            if kind=='session.state':
                if event.get('state')not in('idle','live','draining')or type(event.get('completed'))is not bool:raise ValueError('state')
                integer(event.get('version'),1)
            elif kind in('asr.final','translation.final','warning'):
                segment(event,sid)
                if kind=='warning'and(event.get('code')not in('translation_failed','translation_queue_full')or event.get('retryable')is not True):raise ValueError('warning')
            else:raise ValueError('type')
            previous=current
        if previous!=final:raise ValueError('cursor_jump')
    partials=value.get('partial_segments',[]);drafts=value.get('translation_drafts',[])
    if type(partials)is not list or len(partials)>64 or type(drafts)is not list or len(drafts)>64:raise ValueError('volatile')
    tracks=set()
    for row in partials:
        segment(row,sid,True)
        if row['track_id']in tracks:raise ValueError('duplicate_partial')
        tracks.add(row['track_id'])
    return EventSummary(after,value['cursor'],len(events),resync,has_snapshot,bool(partials or drafts))

@dataclass(frozen=True)
class Proposal:
    generation:int
    serial:int
    summary:EventSummary
    needs_snapshot:bool
    now:float

class ChangeDetector:
    def __init__(self):self.generation=0;self.serial=0;self.reset()
    def reset(self):
        self.generation+=1;self.serial+=1;self.cursor='0';self.initialized=False;self.had_volatile=False;self.metadata_at=None;self.pending=None;self.clock=None
    def prepare(self,value,sid='session',now=0):
        if type(now)not in(int,float)or not math.isfinite(now)or now<0 or self.clock is not None and now<self.clock:raise ValueError('clock')
        summary=page(value,sid,self.cursor)
        due=self.metadata_at is None or now-self.metadata_at>=15
        needed=not self.initialized or summary.snapshot or summary.resync or summary.count>0 or summary.volatile or self.had_volatile or due
        self.serial+=1;proposal=Proposal(self.generation,self.serial,summary,needed,now);self.pending=proposal;self.clock=now;return proposal
    def commit(self,proposal,snapshot_accepted=False,snapshot_volatile=False):
        if proposal is not self.pending or proposal.generation!=self.generation:raise ValueError('stale')
        if proposal.needs_snapshot and snapshot_accepted is not True:raise ValueError('snapshot_not_accepted')
        if type(snapshot_volatile)is not bool or snapshot_volatile and not snapshot_accepted:raise ValueError("snapshot_not_accepted")
        self.cursor=proposal.summary.cursor;self.had_volatile=proposal.summary.volatile or(snapshot_accepted and snapshot_volatile);self.initialized=True
        if snapshot_accepted:self.metadata_at=proposal.now
        self.pending=None
    def remember_snapshot(self,now,volatile=False):
        if type(now)not in(int,float)or not math.isfinite(now)or now<0 or self.clock is not None and now<self.clock or type(volatile)is not bool:raise ValueError("snapshot")
        self.metadata_at=now;self.clock=now;self.had_volatile=volatile
    def abort(self,proposal):
        if self.pending is proposal:self.pending=None
