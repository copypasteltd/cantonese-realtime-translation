"""Independent finite draft projection oracle. Not a native decoder or rendering implementation."""
from copy import deepcopy
import re
import unicodedata
FIELDS={'session_id','track_id','segment_id','source_revision','revision','start_ms','end_ms','source_text','translated_text','is_final','kind','source_basis','model_profile_version'}
MAX_SAFE=9007199254740991

def identifier(value):
    if type(value)is not str or re.fullmatch(r'[A-Za-z0-9_-]{1,128}',value,flags=re.ASCII)is None:raise ValueError('id')
    return value

def integer(value,minimum=0,maximum=MAX_SAFE):
    if type(value)is not int or not minimum<=value<=maximum:raise ValueError('integer')
    return value

def whitespace(c):
    code=ord(c)
    return 9<=code<=13 or code in(0x20,0x85,0xA0,0x1680,0x2028,0x2029,0x202F,0x205F,0x3000)or 0x2000<=code<=0x200A

def draft_text(value):
    if type(value)is not str or not any(not whitespace(c)for c in value)or len(value)>2000:raise ValueError('text')
    if any(unicodedata.category(c)in{'Cs','Cf'}or(unicodedata.category(c)=='Cc'and not whitespace(c))for c in value):raise ValueError('text')
    value.encode('utf-8','strict');return value

def draft(value,sid,tracks):
    if type(value)is not dict or not FIELDS<=set(value)or set(value)-FIELDS-{'type'}:raise ValueError('fields')
    if identifier(value['session_id'])!=identifier(sid)or identifier(value['track_id'])not in tracks:raise ValueError('scope')
    identifier(value['segment_id']);identifier(value['model_profile_version'])
    integer(value['source_revision'],1);integer(value['revision'],1)
    if integer(value['end_ms'],maximum=7200000)<integer(value['start_ms'],maximum=7200000):raise ValueError('time')
    if value['is_final']is not False or value['kind']!='translation-draft'or value['source_basis']not in('observed-prefix','max-wait'):raise ValueError('kind')
    if 'type'in value and value['type']!='translation.partial':raise ValueError('type')
    draft_text(value['source_text']);draft_text(value['translated_text']);return deepcopy(value)

def project(snapshot):
    sid=identifier(snapshot['id']);track_ids=[identifier(t['id'])for t in snapshot['tracks']]
    if len(track_ids)>100 or len(set(track_ids))!=len(track_ids):raise ValueError('tracks')
    rows=snapshot.get('translation_drafts',[])
    if type(rows)is not list or len(rows)>64:raise ValueError('array')
    seen=set();checked=[]
    for raw in rows:
        value=draft(raw,sid,set(track_ids))
        if value['track_id']in seen:raise ValueError('duplicate')
        seen.add(value['track_id']);checked.append(value)
    if "completed"in snapshot and type(snapshot["completed"])is not bool:raise ValueError("completed")
    if "state"in snapshot and type(snapshot["state"])is not str:raise ValueError("state")
    allowed=snapshot.get("completed")is not True and("state"not in snapshot or snapshot["state"]in("idle","live"))
    # The caller separately validates all durable/partial rows before publication.
    live={(r['track_id'],r.get('segment_id',r.get('id'))):r for r in snapshot.get('partial_segments',[])}
    finals={(r['track_id'],r.get('segment_id',r.get('id')))for r in snapshot['segments']}
    accepted=[]
    for value in checked:
        key=(value['track_id'],value['segment_id']);source=live.get(key)
        if source is None or key in finals or source.get('is_final')is not False or source.get('session_id')!=sid:continue
        if any(source.get(k)!=value[k]for k in('source_revision','start_ms','end_ms')):continue
        if type(source.get('source_text'))is not str or not source['source_text'].startswith(value['source_text']):continue
        accepted.append(value)
    return accepted if allowed else []

class DraftProjectionReference:
    def __init__(self):self.account=0;self.resource=0;self.durable=[];self.partials=[];self.drafts=[]
    def ticket(self):return self.account,self.resource
    def replace(self):self.account+=1;self.resource+=1;self.clear()
    def clear(self):self.durable=[];self.partials=[];self.drafts=[]
    def drop_live(self):self.partials=[];self.drafts=[]
    def accept(self,ticket,snapshot):
        if ticket!=self.ticket():return False
        next_drafts=project(snapshot)
        self.durable=deepcopy(snapshot['segments']);self.partials=deepcopy(snapshot.get('partial_segments',[]));self.drafts=next_drafts
        return True
    def volatile(self):return bool(self.partials or self.drafts)
