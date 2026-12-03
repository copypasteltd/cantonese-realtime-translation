"""JS-auth -> real manager/mock WebSocket -> ready pack. No sockets or PCM/provider feeds."""
from dataclasses import replace
import importlib.util
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
spec=importlib.util.spec_from_file_location('audio_profile_wire_no_socket',ROOT/'tests/api/test_audio_profiles.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
requests=json.loads(sys.stdin.read())
if type(requests)is not list or len(requests)>8:raise ValueError('invalid_fixture_input')
results=[]
for auth in requests:
    case=fixture.AudioProfileTests();case.setUp()
    try:
        case.manager.settings=replace(case.manager.settings,audio_gap_replay=True)
        async def exercise():
            wire=fixture.Socket();task=case.manager.spawn(case.manager.serve(wire))
            await wire.text(auth);ready=await wire.until('stream.ready')
            await case.end(wire,task)
            return {'ready':ready,'events':wire.events,'provider_opens':len(case.provider.opens),
                    'provider_feeds':case.provider.handle.feeds,
                    'frames':case.store.one('SELECT COUNT(*)AS n FROM frames')['n'],
                    'unique_samples':case.store.one("SELECT sample_count FROM usage WHERE session_id='s'")['sample_count']}
        results.append(case.run_async(exercise))
    finally:case.doCleanups()
print(json.dumps(results,separators=(',',':'),ensure_ascii=False))
