"""Finite stop-first new-track-admission oracle; no native, ASGI or capture execution."""
from copy import deepcopy
import re
MAX_SAFE=9007199254740991

def identifier(value):
    if type(value)is not str or re.fullmatch(r'[A-Za-z0-9_-]{1,128}',value,flags=re.ASCII)is None:raise ValueError('scope')
    return value

def capture_paused(value):
    if 'capture_paused'not in value:return False
    if type(value['capture_paused'])is not bool:raise ValueError('capture_paused')
    return value['capture_paused']

def document(value,session_id):
    if type(value)is not dict or set(value)!={'session_id','paused','version','scope','requires_explicit_start','applies_after_all_tracks_ended'}:raise ValueError('document')
    if value['session_id']!=identifier(session_id)or type(value['paused'])is not bool or type(value['version'])is not int or not 0<=value['version']<=MAX_SAFE:raise ValueError('value')
    if value['scope']!='new_tracks_only'or value['requires_explicit_start']is not True or value['applies_after_all_tracks_ended']is not True:raise ValueError('guarantee')
    return deepcopy(value)

def can_capture(snapshot,now=1000):
    paused=capture_paused(snapshot)
    return not paused and snapshot['permissions']['read']is True and snapshot['permissions']['capture']is True and snapshot['completed']is False and snapshot['state']in('idle','live')and(snapshot['expires_at']is None or now<snapshot['expires_at'])

class CaptureGateReference:
    def __init__(self):
        self.paused=False;self.version=0;self.account=0;self.serial=0;self.loaded=None;self.confirmed=False;self.blocked=False;self.posts=[];self.started=0
    def policy(self):return {'session_id':'session','paused':self.paused,'version':self.version,'scope':'new_tracks_only','requires_explicit_start':True,'applies_after_all_tracks_ended':True}
    def load(self):
        self.serial+=1;self.loaded=document(self.policy(),'session');self.confirmed=False;self.blocked=False;return deepcopy(self.loaded)
    def submit(self,paused,*,control=True,idle=True,ended=True,completed=False,expired=False):
        if self.loaded is None or self.blocked or not self.confirmed or not control:raise ValueError('reload_required')
        if type(paused)is not bool:raise ValueError('invalid')
        if not idle or not ended:raise ValueError('stop_required')
        if completed or expired:raise ValueError('unavailable')
        if self.loaded['version']>=MAX_SAFE:raise ValueError('version_overflow')
        self.blocked=True;self.posts.append({'paused':paused,'expected_version':self.loaded['version'],'confirmed':True})
        if self.loaded['version']!=self.version:raise ValueError('version_conflict')
        if paused==self.paused:raise ValueError('already_set')
        self.version+=1;self.paused=paused;return self.policy()
    def start(self):
        if self.paused:raise ValueError('session_capture_paused')
        self.started+=1
    def clear(self):
        self.serial+=1;self.loaded=None;self.confirmed=False;self.blocked=False
    def replace(self):self.account+=1;self.clear()
