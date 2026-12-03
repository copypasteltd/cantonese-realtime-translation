"""Drive real metadata gate/SQLite admission with synthetic JS frames; no transport I/O."""
import base64
import importlib.util
import json
from pathlib import Path
import sys
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
spec=importlib.util.spec_from_file_location('gap_wire_no_socket_memory',ROOT/'tests/api/test_gap_replay_integration.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
value=json.loads(sys.stdin.read(131072))
case=fixture.GapReplayIntegrationTests()
# Child-process scheduling is outside the synthetic repair's monotonic clock.
with patch('services.api.same_lease_replay.secrets.token_hex',return_value='f'*32):
    case.setUp()
    case.ctx.gap_replay=fixture.ReplayWindow('tr',3,1,clock=lambda:0.0)
try:
    initial=value['initial']
    case.manager.accept_frame(case.ctx,base64.b64decode(initial[0],validate=True))
    try:case.manager.accept_frame(case.ctx,base64.b64decode(initial[2],validate=True))
    except fixture.ReplayDeferred as deferred:request=deferred.event
    else:raise AssertionError('Synthetic omitted frame did not request repair')
    events=[]
    if 'begin'in value:
        case.ctx.gap_replay.begin(value['begin'])
        for raw in value['replayed']:
            frame,duplicate,seq,pts=case.manager.accept_frame(case.ctx,base64.b64decode(raw,validate=True))
            events.append({'type':'audio.ack','highest_contiguous_seq':str(seq),'accepted_pts_end':str(pts),'epoch':frame.epoch,'credit_ms':(32000-case.ctx.queued_samples)//16,'durability':'volatile-realtime-buffer','duplicate':duplicate})
            if case.ctx.replay_complete:
                events.append(case.ctx.replay_complete);case.ctx.replay_complete=None
        if value.get('duplicate'):
            frame,duplicate,seq,pts=case.manager.accept_frame(case.ctx,base64.b64decode(value['replayed'][0],validate=True))
            assert duplicate
    print(json.dumps({'request':request,'events':events,'usage':case.usage(),
                      'frames':case.store.all('SELECT seq,pts,sample_count AS samples FROM frames ORDER BY CAST(seq AS INTEGER)'),
                      'queue_count':case.ctx.queue.qsize(),'same_handle':case.ctx.online_handle is case.provider.handle,
                      'generation':case.ctx.generation,'epoch':case.ctx.track['epoch']},ensure_ascii=False))
finally:case.doCleanups()
