"""Finite native-page protocol/capability oracle, not C#/Swift/Kotlin/framework execution."""
from copy import deepcopy
from dataclasses import dataclass
import re
MAX=9007199254740991
META={'kind','tenant_id','session_id','version','page_size','after','next','previous','row_cursors'}

def cursor(value):
    if type(value)is not str or re.fullmatch(r'0|[1-9][0-9]{0,15}',value,flags=re.ASCII)is None or int(value)>MAX:raise ValueError('cursor')
    return int(value)
def identifier(value):
    if type(value)is not str or re.fullmatch(r'[A-Za-z0-9_-]{1,128}',value,flags=re.ASCII)is None:raise ValueError('identifier')
    return value
def version(value):
    if type(value)is not str or re.fullmatch(r'[a-f0-9]{64}',value,flags=re.ASCII)is None:raise ValueError('version')
    return value

def read_page(document,tenant='team',session='session',after='0',pin=None):
    identifier(tenant);identifier(session);anchor=cursor(after)
    if pin is not None:version(pin)
    if anchor and pin is None:raise ValueError('pin_required')
    if type(document)is not dict or 'roles'not in document or 'directory_page'not in document:raise ValueError('document')
    rows=document['roles'];meta=document['directory_page']
    if type(meta)is not dict or set(meta)!=META or meta['kind']!='roles'or meta['tenant_id']!=tenant or meta['session_id']!=session or type(meta['page_size'])is not int or meta['page_size']!=20 or meta['after']!=after:raise ValueError('scope')
    actual=version(meta['version'])
    if pin is not None and actual!=pin:raise ValueError('changed')
    if type(rows)is not list or len(rows)>20 or type(meta['row_cursors'])is not list or len(rows)!=len(meta['row_cursors']):raise ValueError('rows')
    seen=set();checked=[];last=anchor
    for row,raw in zip(rows,meta['row_cursors']):
        pos=cursor(raw)
        if pos<=last:raise ValueError('order')
        last=pos
        if type(row)is not dict:raise ValueError('row')
        user=identifier(row.get('user_id'));role=row.get('role');revoked=row.get('revoked');v=row.get('version')
        if role not in('viewer','collector','controller')or type(revoked)is not int or revoked not in(0,1)or type(v)is not int or not 1<=v<=MAX or(user,role)in seen:raise ValueError('row')
        seen.add((user,role));checked.append({'user_id':user,'role':role,'revoked':bool(revoked),'version':v})
    if after=='0':
        if meta['previous']is not None:raise ValueError('previous')
    elif cursor(meta['previous'])>=anchor:raise ValueError('previous')
    if meta['next']is not None and(len(rows)!=20 or meta['next']!=meta['row_cursors'][-1]or cursor(meta['next'])<=anchor):raise ValueError('next')
    return {'rows':checked,'page':deepcopy(meta)}

@dataclass(frozen=True)
class Loaded:
    generation:int
    deadline:int
    document:dict
@dataclass(frozen=True)
class Operation:
    generation:int
    request:int
    loaded:Loaded
    after:str
class NativeRolePages:
    def __init__(self):
        self.generation=0;self.request=0;self.loaded=None;self.pending=None;self.blocked=False;self.draft={};self.confirm=False
    def reset(self):
        self.generation+=1;self.loaded=None;self.pending=None;self.blocked=False;self.draft={};self.confirm=False
    def initial(self,document,now,content=None):
        value=read_page(document);deadline=now+300000 if content is None else min(now+300000,content)
        if deadline<=now:raise ValueError('expired')
        self.loaded=Loaded(self.generation,deadline,value);self.blocked=False;return self.loaded
    def begin(self,loaded,direction,now):
        if loaded is not self.loaded or self.pending is not None or self.blocked or loaded.generation!=self.generation or now>=loaded.deadline or direction not in('next','previous'):raise ValueError('reload')
        after=loaded.document['page'][direction]
        if after is None:raise ValueError('edge')
        self.request+=1;op=Operation(self.generation,self.request,loaded,after);self.pending=op;self.blocked=True;return op
    def current(self,op):return self.pending is op and self.loaded is op.loaded and self.generation==op.generation
    def publish(self,op,document,now,content=None):
        if not self.current(op):return False
        value=read_page(document,after=op.after,pin=op.loaded.document['page']['version']);deadline=op.loaded.deadline if content is None else min(op.loaded.deadline,content)
        if now>=deadline:raise ValueError('expired')
        self.loaded=Loaded(self.generation,deadline,value);self.pending=None;self.blocked=False;self.confirm=False;return True
    def fail(self,op):
        if self.current(op):self.pending=None;self.blocked=True
    def expected(self,user,role,now):
        if self.loaded is None or self.blocked or now>=self.loaded.deadline:raise ValueError('reload')
        return next((r['version']for r in self.loaded.document['rows']if r['user_id']==user and r['role']==role),0)
