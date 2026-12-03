"""Actual gate/snapshot outputs over no-socket ASGI, synthetic accounts/clock/state only."""
import importlib.util
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
spec=importlib.util.spec_from_file_location('capture_gate_wire_no_socket',ROOT/'tests/api/test_capture_gate.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
case=fixture.CaptureGateTests();case.setUp()
try:
    before=case.store.one('SELECT * FROM sessions WHERE id=?',(case.sid,))
    initial=case.req(user='controller');assert initial.status_code==200,initial.text
    paused=case.gate(True,0,user='controller');assert paused.status_code==200,paused.text
    gate_health_calls=case.capabilities.calls
    controller=case.req('GET','/v1/sessions/'+case.sid,user='controller');assert controller.status_code==200,controller.text
    collector=case.req('GET','/v1/sessions/'+case.sid,user='collector');assert collector.status_code==200,collector.text
    viewer=case.req('GET','/v1/sessions/'+case.sid,user='invite');assert viewer.status_code==200,viewer.text
    before_denied=case.capabilities.calls
    denied=case.track(user='collector');assert denied.status_code==409,denied.text
    denied_health_calls=case.capabilities.calls-before_denied
    before_stale=case.capabilities.calls
    stale=case.gate(False,0,user='controller');assert stale.status_code==409,stale.text
    gate_health_calls+=case.capabilities.calls-before_stale
    no_tracks_before_resume=case.count('tracks')==0
    before_resume=case.capabilities.calls
    resumed=case.gate(False,1,user='controller');assert resumed.status_code==200,resumed.text
    gate_health_calls+=case.capabilities.calls-before_resume
    after=case.store.one('SELECT * FROM sessions WHERE id=?',(case.sid,))
    no_auto_track=case.count('tracks')==0
    refreshed=case.req('GET','/v1/sessions/'+case.sid,user='collector');assert refreshed.status_code==200,refreshed.text
    started=case.track(user='collector');assert started.status_code==201,started.text
    active_pause=case.gate(True,2,user='controller');assert active_pause.status_code==409,active_pause.text
    def public_snapshot(reply):
        value=reply.json();return {key:value[key]for key in('id','state','completed','version','capture_paused','permissions','tracks')}
    result={'initial':initial.json(),'paused':paused.json(),'resumed':resumed.json(),
            'controller_snapshot':public_snapshot(controller),'collector_snapshot':public_snapshot(collector),
            'viewer_snapshot':public_snapshot(viewer),'refreshed_collector':public_snapshot(refreshed),
            'denied_code':denied.json()['error']['code'],'stale_code':stale.json()['error']['code'],
            'active_pause_code':active_pause.json()['error']['code'],'no_tracks_before_resume':no_tracks_before_resume,
            'no_auto_track':no_auto_track,'unchanged_session_before_explicit_start':before==after,
            'provider_health_from_gate_commands':gate_health_calls,'provider_health_from_paused_start':denied_health_calls,
            'explicit_start_status':started.status_code,
            'track_count_after_explicit_start':case.count('tracks')}
    print(json.dumps(result,ensure_ascii=False,separators=(',',':')))
finally:case.doCleanups()
