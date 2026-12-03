"""Real native-bearer event wire under no-socket ASGI. No desktop/framework/provider execution."""
import importlib.util
from pathlib import Path
import time
import unittest
from services.api.store import digest
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('desktop_event_api_fixture',ROOT/'tests/api/test_capture_gate.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)

class DesktopEventContractTests(unittest.TestCase):
    setUp=fixture.CaptureGateTests.setUp
    send=fixture.CaptureGateTests.send
    req=fixture.CaptureGateTests.req
    session=fixture.CaptureGateTests.session
    def events(self,after='0',user='controller',sid=None):
        return self.req('GET',f'/v1/sessions/{sid or self.sid}/events?after={after}&limit=100',user=user,bearer=True,headers={'Origin':None})
    def head(self,sid=None):return str(self.store.one('SELECT latest_cursor FROM session_event_heads WHERE session_id=?',(sid or self.sid,))['latest_cursor'])
    def state_event(self,state='live',sid=None):
        self.store.execute('UPDATE sessions SET state=?,version=version+1 WHERE id=?',(state,sid or self.sid));return self.head(sid)
    def segment(self,key='event-segment',revision=1):
        if not self.store.one("SELECT id FROM tracks WHERE id='event-track'"):
            self.store.execute("INSERT INTO tracks(id,session_id,source_type,client_instance,state,epoch,last_seen,token_hash,token_expires,origin_scope,auth_hash)VALUES('event-track',?,'mic','synthetic','ended',1,?,'not-live',?,'client',?)",(self.sid,time.time(),time.time()+600,digest('bearer-owner')))
        self.store.execute("INSERT INTO segments VALUES(?,?,'event-track',0,100,'synthetic source',NULL,?,1,1,'fixture-profile','pending')",(key,self.sid,revision))
        return self.head()
    def test_01_initial_zero_includes_authorized_redacted_snapshot_and_head_zero_repeats(self):
        self.assertEqual(self.head(),'0')
        first=self.events();second=self.events();self.assertEqual(first.status_code,200,first.text)
        for reply in(first,second):
            value=reply.json();self.assertEqual(value['cursor'],'0');self.assertEqual(value['events'],[]);self.assertIs(value['resync_required'],False)
            self.assertEqual(value['snapshot']['id'],self.sid);self.assertNotIn('tenant_id',value['snapshot']);self.assertTrue(value['snapshot']['permissions']['control']);self.assertTrue(value['snapshot']['permissions']['read'])
            self.assertEqual(reply.headers['Cache-Control'],'no-store');self.assertNotIn('Set-Cookie',reply.headers)
        self.assertEqual(self.capabilities.calls,2) # No unsupported claim that zero-head polls avoid snapshots.
    def test_02_current_empty_delta_has_no_snapshot_and_does_not_call_provider_readiness(self):
        after=self.state_event();calls=self.capabilities.calls;before=self.store.one('SELECT * FROM sessions WHERE id=?',(self.sid,))
        reply=self.events(after);self.assertEqual(reply.status_code,200,reply.text);value=reply.json()
        self.assertEqual(value['events'],[]);self.assertEqual(value['cursor'],after);self.assertFalse(value['resync_required']);self.assertNotIn('snapshot',value);self.assertEqual(value['partial_segments'],[])
        self.assertEqual(self.capabilities.calls,calls);self.assertEqual(self.store.one('SELECT * FROM sessions WHERE id=?',(self.sid,)),before)
    def test_03_durable_revision_payloads_are_immutable_with_exact_decimal_cursor_identity(self):
        after=self.state_event();first=self.segment();self.store.execute("UPDATE segments SET revision=2,translated_text='synthetic translation',translation_state='complete'WHERE id='event-segment'")
        reply=self.events(after);self.assertEqual(reply.status_code,200,reply.text);events=reply.json()['events'];self.assertEqual(len(events),2)
        self.assertEqual([e['type']for e in events],['asr.final','translation.final']);self.assertEqual([e['revision']for e in events],[1,2]);self.assertIsNone(events[0]['translated_text']);self.assertEqual(events[1]['translated_text'],'synthetic translation')
        self.assertEqual(events[0]['cursor'],first);self.assertEqual(reply.json()['cursor'],events[-1]['cursor'])
        for e in events:
            self.assertIs(type(e['cursor']),str);self.assertEqual(e['event_id'],'evt_'+e['cursor']);self.assertEqual(e['session_id'],self.sid);self.assertIs(type(e['is_final']),bool);self.assertGreaterEqual(e['created'],0)
    def test_04_page_limit_100_and_global_interleaving_do_not_require_contiguous_session_ids(self):
        after=self.state_event();other=self.session('event-other')
        for i in range(121):
            self.state_event('idle'if i%2==0 else'live');self.state_event('live'if i%2==0 else'idle',other)
        first=self.events(after).json();self.assertEqual(len(first['events']),100);self.assertEqual(first['cursor'],first['events'][-1]['cursor'])
        self.assertTrue(all(e['session_id']==self.sid for e in first['events']));self.assertTrue(any(int(b['cursor'])-int(a['cursor'])>1 for a,b in zip(first['events'],first['events'][1:])))
        next_page=self.events(first['cursor']).json();self.assertEqual(len(next_page['events']),21);self.assertGreater(int(next_page['cursor']),int(first['cursor']));self.assertNotIn('snapshot',next_page)
    def test_05_unknown_future_or_trimmed_cursor_requires_snapshot_and_can_return_a_lower_head(self):
        old=self.state_event();self.state_event('idle');self.store.execute('DELETE FROM session_events WHERE session_id=? AND event_cursor<=?',(self.sid,int(old)))
        for after in(old,'9223372036854775807'):
            reply=self.events(after);self.assertEqual(reply.status_code,200,reply.text);value=reply.json();self.assertTrue(value['resync_required']);self.assertEqual(value['events'],[]);self.assertEqual(value['cursor'],self.head());self.assertIn('snapshot',value)
        for invalid in('01','-1','1.0','9223372036854775808'):
            self.assertEqual(self.events(invalid).status_code,400)
    def test_06_each_native_delta_rechecks_read_authority_and_retention_without_leaking_content(self):
        after=self.state_event();self.segment()
        self.store.execute("UPDATE session_roles SET revoked=1 WHERE session_id=? AND user_id='user-controller'",(self.sid,))
        denied=self.events(after);self.assertEqual(denied.status_code,404,denied.text);self.assertNotIn('synthetic source',denied.text)
        self.store.execute("UPDATE session_roles SET revoked=0 WHERE session_id=? AND user_id='user-controller'",(self.sid,));self.store.execute('UPDATE sessions SET expires_at=? WHERE id=?',(time.time()-1,self.sid))
        self.assertEqual(self.events(after).status_code,410)
        self.store.execute('DELETE FROM auth_tokens WHERE hash=?',(digest('bearer-controller'),));self.assertEqual(self.events(after).status_code,401)
    def test_07_same_cursor_partials_are_current_replace_only_hints_and_never_durable_events(self):
        after=self.state_event();row={'type':'asr.partial','session_id':self.sid,'track_id':'temporary-track','segment_id':'temporary','revision':1,'source_revision':1,'start_ms':0,'end_ms':100,'source_text':'synthetic live','is_final':False,'translated_text':None}
        self.app.state.live_partial_segments=lambda sid:[dict(row)]
        first=self.events(after).json();self.assertEqual(first['cursor'],after);self.assertEqual(first['events'],[]);self.assertEqual(first['partial_segments'][0]['source_text'],'synthetic live')
        row['source_text']='synthetic next';row['revision']=row['source_revision']=2
        second=self.events(after).json();self.assertEqual(second['cursor'],after);self.assertEqual(second['partial_segments'][0]['revision'],2)
        self.app.state.live_partial_segments=lambda sid:[];third=self.events(after).json();self.assertEqual(third['partial_segments'],[]);self.assertEqual(self.head(),after)
        self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM segments')['n'],0);self.assertEqual(self.store.one('SELECT sample_count FROM usage WHERE session_id=?',(self.sid,))['sample_count'],0)
    def test_08_initial_cursor_is_captured_before_snapshot_await_and_cannot_skip_a_later_revision(self):
        async def later():self.segment('during-snapshot')
        self.capabilities.action=later
        first=self.events();self.assertEqual(first.status_code,200,first.text);self.assertEqual(first.json()['cursor'],'0');self.assertEqual(first.json()['snapshot']['segments'],[])
        self.capabilities.action=None
        # after=0 remains snapshot by protocol; a nonzero captured baseline repeats, never skips.
        baseline=self.head();self.store.execute("UPDATE segments SET revision=2,source_revision=2,source_text='newer source'WHERE id='during-snapshot'")
        next_page=self.events(baseline).json();self.assertEqual(next_page['events'][0]['revision'],2);self.assertEqual(next_page['events'][0]['source_text'],'newer source')
if __name__=='__main__':unittest.main()
