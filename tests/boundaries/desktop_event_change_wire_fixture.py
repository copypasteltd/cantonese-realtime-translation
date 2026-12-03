"""Actual ASGI event pages plus independent change-detection summary, no sockets/native/provider."""
import importlib.util
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests/native'))
from desktop_event_reference import ChangeDetector,page
spec=importlib.util.spec_from_file_location('desktop_event_wire_api',ROOT/'tests/api/test_desktop_events_contract.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
case=fixture.DesktopEventContractTests();case.setUp()
try:
    detector=ChangeDetector();steps=[]
    def take(after,now,actual_snapshot_volatile=False):
        reply=case.events(after);assert reply.status_code==200,reply.text
        value=reply.json();summary=page(value,case.sid,after)
        proposal=detector.prepare(value,case.sid,now=now)
        detector.commit(proposal,snapshot_accepted=proposal.needs_snapshot,snapshot_volatile=actual_snapshot_volatile)
        steps.append({'after':after,'page':value,'needs_snapshot':proposal.needs_snapshot,'has_volatile':summary.volatile,'committed_cursor':detector.cursor})
    baseline=case.state_event('live');take('0',0)
    take(detector.cursor,1)
    case.segment();take(detector.cursor,2)
    live={'type':'asr.partial','session_id':case.sid,'track_id':'event-track','segment_id':'live-segment','revision':1,'source_revision':1,'start_ms':100,'end_ms':200,'source_text':'synthetic live only','translated_text':None,'is_final':False}
    case.app.state.live_partial_segments=lambda sid:[dict(live)]
    take(detector.cursor,3,True)
    case.app.state.live_partial_segments=lambda sid:[]
    take(detector.cursor,4)
    take(detector.cursor,5)
    take(detector.cursor,20)
    future='9223372036854775807';reply=case.events(future);assert reply.status_code==200,reply.text
    resync=reply.json();summary=page(resync,case.sid,future);assert summary.resync and summary.snapshot
    output={'session_id':case.sid,'steps':steps,'resync_after':future,'resync':resync,'retained_segments':case.store.one('SELECT COUNT(*)AS n FROM segments')['n'],'readiness_calls':case.capabilities.calls}
    raw=json.dumps(output,ensure_ascii=False,separators=(',',':'))
    for secret in('bearer-controller','cookie-controller','csrf-controller'):assert secret not in raw
    print(raw)
finally:case.doCleanups()
