"""Finite output-format profile oracle. Does not execute a client, converter or device."""
from copy import deepcopy
PROFILE_ID='cav1-pcm16le-mono16k-v1'
PROFILE={'id':PROFILE_ID,'schema_version':1,'sample_rate':16000,'channels':1,'sample_format':'s16le','max_frame_samples':3200,'scope':'output_format_only_not_capture_attestation'}


def descriptor():return deepcopy(PROFILE)


def ready_profile(ready,requested=None):
    if type(ready)is not dict or requested not in(None,PROFILE_ID):raise ValueError('audio_profile_mismatch')
    if requested is None:
        if 'audio_profile'in ready:raise ValueError('audio_profile_mismatch')
        return None
    value=ready.get('audio_profile')
    if type(value)is not dict or set(value)!=set(PROFILE):raise ValueError('audio_profile_mismatch')
    for key,expected in PROFILE.items():
        if type(value[key])is not type(expected)or value[key]!=expected:raise ValueError('audio_profile_mismatch')
    return descriptor()


class AudioProfileReference:
    def __init__(self,requested=PROFILE_ID):
        if requested not in(None,PROFILE_ID):raise ValueError('audio_profile_mismatch')
        self.requested=requested;self.ready=False;self.failed=False;self.queue=[];self.sent=[];self.profile=None;self.epoch=None
    def authenticate(self):
        result={'type':'authenticate','token':'fixture-stream-token','protocol':1}
        if self.requested is not None:result['audio_profile']=self.requested
        return result
    def enqueue(self,pcm_marker):
        if self.failed:return False
        self.queue.append(pcm_marker)
        if self.ready:self.pump()
        return True
    def accept(self,value):
        if self.failed or self.ready:raise ValueError('terminal')
        try:profile=ready_profile(value,self.requested)
        except ValueError:
            self.failed=True;self.queue=[];self.profile=None;raise
        self.profile=profile;self.epoch=value.get('epoch');self.ready=True;self.pump()
    def pump(self):
        if self.ready and not self.failed:self.sent+=self.queue;self.queue=[]
    def close(self):self.failed=True;self.ready=False;self.profile=None;self.queue=[]
