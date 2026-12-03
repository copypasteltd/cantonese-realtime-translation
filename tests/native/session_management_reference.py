"""Finite session-management requirements oracle, not native/DOM/HTTP execution."""
from copy import deepcopy
from dataclasses import dataclass
import re
import unicodedata
MAX_SAFE=9007199254740991
NEEDS={'database_backups','exported_files','object_storage','physical_sqlite_erasure'}

def identifier(value):
    if type(value)is not str or re.fullmatch(r'[A-Za-z0-9_-]{1,128}',value,flags=re.ASCII)is None:raise ValueError('id')
    return value

def version(value,minimum=0,writable=False):
    if type(value)is not int or not minimum<=value<=MAX_SAFE-(1 if writable else 0):raise ValueError('version')
    return value

def roles(value,saved=False):
    rows=[value['role']]if saved else value['roles']
    if type(rows)is not list or len(rows)>200:raise ValueError('rows')
    seen=set();result=[]
    for row in rows:
        user=identifier(row['user_id']);role=row['role'];flag=row['revoked']
        if role not in('viewer','collector','controller')or(user,role)in seen:raise ValueError('role')
        if saved:
            if type(flag)is not bool:raise ValueError('revoked')
        elif type(flag)is not int or flag not in(0,1):raise ValueError('revoked')
        version(row['version'],1);seen.add((user,role));result.append({'user_id':user,'role':role,'revoked':bool(flag),'version':row['version']})
    return {'roles':result}

def terms(entries):
    if entries is None:return None
    if type(entries)is not list or len(entries)>50:raise ValueError('terms')
    result=[];seen=set();total=0
    for row in entries:
        if type(row)is not dict or set(row)!={'source','target'}:raise ValueError('term')
        for text in row.values():
            if type(text)is not str or not 1<=len(text)<=80:raise ValueError('text')
            normalized=unicodedata.normalize('NFKC',text)
            if not normalized.strip()or len(normalized)>80 or any(unicodedata.category(c)in{'Cc','Cf','Cs','Zl','Zp'}for c in text):raise ValueError('text')
        key=unicodedata.normalize('NFKC',row['source']).strip().casefold()
        if key in seen:raise ValueError('duplicate')
        seen.add(key);total+=sum(len(x)for x in row.values())
        if total>4000:raise ValueError('total')
        result.append(dict(row))
    return result

def role_patch(document,user,role,revoked,confirmed):
    identifier(user)
    if role not in('viewer','collector','controller')or type(revoked)is not bool or confirmed is not True:raise ValueError('role')
    row=next((r for r in document['roles']if(r['user_id'],r['role'])==(user,role)),None)
    return {'user_id':user,'role':role,'revoked':revoked,'expected_version':version(row['version']if row else 0,writable=True)}

def glossary_patch(document,entries):return {'expected_version':version(document['version'],writable=True),'entries':terms(entries),'allow_active':False}

def retention_patch(document,days):
    if type(days)is not int or not 0<=days<=365 or document['expired']or not document['accessible']:raise ValueError('policy')
    return {'retention_days':days,'expected_version':version(document['version'],1,writable=True)}

@dataclass(frozen=True)
class Ticket:
    identity:int
    serial:int
    tenant:str
    session:str
    card:str

class SessionManagementReference:
    def __init__(self):
        self.identity=0;self.serial=0;self.tenant=None;self.session=None;self.card=None;self.document=None;self.draft=None;self.needs_reload=False;self.busy=None;self.posts=[]
    def select(self,tenant,session):
        self.identity+=1;self.serial+=1;self.tenant=tenant;self.session=session;self.clear()
    def clear(self):
        self.serial+=1;self.card=None;self.document=None;self.draft=None;self.needs_reload=False;self.busy=None
    def begin(self,card):
        if card not in('roles','glossary','retention'):raise ValueError('card')
        self.serial+=1;self.card=card;self.busy=self.ticket();return self.busy
    def ticket(self):return Ticket(self.identity,self.serial,self.tenant,self.session,self.card)
    def loaded(self,ticket,document):
        if ticket!=self.ticket():return False
        self.document=deepcopy(document);self.draft=deepcopy(document);self.needs_reload=False;return True
    def metadata(self):pass # Polling does not reload forms.
    def submit(self,payload,allowed=True,idle=True):
        if self.document is None or self.needs_reload or not allowed or not idle:raise ValueError('unavailable')
        self.posts.append(deepcopy(payload));self.needs_reload=True;return deepcopy(payload)
    def rejected(self,ticket,status):
        same=(ticket.identity,ticket.tenant,ticket.session)==(self.identity,self.tenant,self.session)
        if status==401 and same:self.select(None,None);return True
        if not same:return False
        if status in(403,404,410):self.clear();return True
        if ticket!=self.ticket():return False
        if status==409:self.needs_reload=True;return True
        return False
    def release(self,ticket):
        if self.busy==ticket:self.busy=None
