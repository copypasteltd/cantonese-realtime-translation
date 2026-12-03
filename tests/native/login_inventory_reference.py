"""Finite login-inventory requirements oracle, NOT client/native/HTTP execution."""
from copy import deepcopy
from dataclasses import dataclass
import re
import unicodedata
MAX_SAFE=9007199254740991
MAX_TIME=253402300799


def identifier(value):
    if type(value)is not str or re.fullmatch(r'[A-Za-z0-9_-]{1,128}',value,flags=re.ASCII)is None:raise ValueError('id')
    return value


def password(value):
    if type(value)is not str or not 1<=len(value)<=1024 or not value.strip()or any(unicodedata.category(c)in{'Cc','Cs'}for c in value):raise ValueError('password')
    if len(value.encode('utf-8','strict'))>4096:raise ValueError('password')
    return value


def login_page(value,after=None):
    if type(value)is not dict or set(value)!={'logins','limit','next_after','scope','device_identity'}:raise ValueError('page')
    if value['scope']!='account_credentials'or value['device_identity']!='not_attested'or type(value['limit'])is not int or value['limit']!=50:raise ValueError('scope')
    rows=value['logins']
    if type(rows)is not list or len(rows)>50:raise ValueError('rows')
    seen=set();current=0;last=after
    if after is not None:identifier(after)
    result=[]
    for row in rows:
        if type(row)is not dict or set(row)!={'login_id','kind','created_at','expires_at','is_current'}:raise ValueError('row')
        key=identifier(row['login_id']);kind=row['kind'];expires=row['expires_at'];created=row['created_at']
        if key in seen or last is not None and key<=last or kind not in('cookie','bearer'):raise ValueError('order')
        if type(expires)not in(int,float)or not 0<expires<=MAX_TIME:raise ValueError('expiry')
        if created is not None and(type(created)not in(int,float)or not 0<=created<=expires):raise ValueError('created')
        if type(row['is_current'])is not bool:raise ValueError('current')
        current+=int(row['is_current']);seen.add(key);last=key;result.append(dict(row))
    if current>1:raise ValueError('current')
    next_after=value['next_after']
    if next_after is not None and(len(rows)!=50 or identifier(next_after)!=last):raise ValueError('next')
    return {**value,'logins':result}


def revocation(value,login_id,is_current):
    if type(value)is not dict or set(value)!={'ok','revoked_login_id','requires_login','revoked_tracks','scope'}:raise ValueError('receipt')
    if value['ok']is not True or value['scope']!='selected_credential_only'or value['revoked_login_id']!=identifier(login_id)or type(value['requires_login'])is not bool or value['requires_login']!=is_current:raise ValueError('receipt')
    if type(value['revoked_tracks'])is not int or not 0<=value['revoked_tracks']<=MAX_SAFE:raise ValueError('count')
    return deepcopy(value)


@dataclass(frozen=True)
class Ticket:
    account:int
    serial:int


class LoginInventoryReference:
    def __init__(self):
        self.account=0;self.serial=0;self.page=None;self.selected=None;self.confirmed=False;self.password_text='';self.busy_owner=None;self.needs_refresh=False;self.posts=[]
    def replace(self):
        self.account+=1;self.clear()
    def clear(self):
        self.serial+=1;self.page=None;self.selected=None;self.confirmed=False;self.password_text='';self.busy_owner=None;self.needs_refresh=False
    def begin_load(self):
        self.serial+=1;self.busy_owner=Ticket(self.account,self.serial);return self.busy_owner
    def accept(self,ticket,value,after=None):
        if ticket!=Ticket(self.account,self.serial):return False
        parsed=login_page(value,after);self.page=parsed;self.selected=None;self.confirmed=False;self.needs_refresh=False;return True
    def select(self,login_id):
        if self.page is None:raise ValueError('load')
        found=next((row for row in self.page['logins']if row['login_id']==login_id),None)
        if found is None:raise ValueError('not_loaded')
        self.selected=deepcopy(found);self.confirmed=False;self.password_text=''
    def submit(self,allowed=True,idle=True):
        if not allowed or not idle or self.selected is None or not self.confirmed or self.needs_refresh:raise ValueError('unavailable')
        secret=self.password_text;self.password_text=''
        password(secret)
        self.serial+=1;ticket=Ticket(self.account,self.serial);self.busy_owner=ticket;self.needs_refresh=True
        # The model records no secret or request body; transport-only secret lifetime is outside this oracle.
        self.posts.append({'login_id':self.selected['login_id'],'confirmed':True})
        return ticket,deepcopy(self.selected)
    def cancel(self):
        self.serial+=1;self.busy_owner=None;self.password_text='';self.confirmed=False;self.needs_refresh=True
    def completed(self,ticket,row,value):
        if ticket.account!=self.account:return False
        confirmed=revocation(value,row['login_id'],row['is_current'])
        if confirmed['requires_login']:
            self.replace();return True # Current-account authority wins local cancel/serial.
        if ticket!=Ticket(self.account,self.serial):return False
        self.page=None;self.selected=None;self.confirmed=False;self.password_text='';return True
    def rejected(self,ticket,status):
        if ticket.account!=self.account:return False
        if status==401:self.replace();return True
        if ticket!=Ticket(self.account,self.serial):return False
        self.password_text='';self.confirmed=False;self.needs_refresh=True
        return True # 403 wrong password and 404 target loss never remove the account.
    def release(self,ticket):
        if self.busy_owner==ticket:self.busy_owner=None
