"""Mobile-facing real event GETs with no-Origin bearer and no sockets/native decoders."""
import importlib.util
from pathlib import Path
import time
import unittest
from services.api.store import digest
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('mobile_event_api_fixture',ROOT/'tests/api/test_desktop_events_contract.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)

class MobileEventContractTests(unittest.TestCase):
    setUp=fixture.DesktopEventContractTests.setUp
    send=fixture.DesktopEventContractTests.send
    req=fixture.DesktopEventContractTests.req
    session=fixture.DesktopEventContractTests.session
    events=fixture.DesktopEventContractTests.events
    head=fixture.DesktopEventContractTests.head
    state_event=fixture.DesktopEventContractTests.state_event
    segment=fixture.DesktopEventContractTests.segment
    def test_01_read_only_viewer_bearer_can_read_events_without_capture_or_control(self):
        after=self.state_event();self.segment();reply=self.events(after,user='viewer')
        self.assertEqual(reply.status_code,200,reply.text);self.assertNotIn('snapshot',reply.json());self.assertEqual(reply.json()['events'][0]['source_text'],'synthetic source')
        initial=self.events(user='viewer').json()['snapshot'];self.assertTrue(initial['permissions']['read']);self.assertFalse(initial['permissions']['capture']);self.assertFalse(initial['permissions']['control'])
        self.assertNotIn('tenant_id',initial);self.assertEqual(reply.headers['Cache-Control'],'no-store')
    def test_02_capture_gate_change_is_not_a_fake_durable_event_or_permission_refresh(self):
        after=self.state_event('live');self.state_event('idle');after=self.head()
        paused=self.req('POST',body={'expected_version':0,'paused':True,'confirmed':True});self.assertEqual(paused.status_code,200,paused.text)
        before=self.capabilities.calls;delta=self.events(after,user='collector');self.assertEqual(delta.status_code,200,delta.text)
        self.assertEqual(delta.json()['events'],[]);self.assertEqual(delta.json()['cursor'],after);self.assertNotIn('snapshot',delta.json());self.assertEqual(self.capabilities.calls,before)
        actual=self.req('GET','/v1/sessions/'+self.sid,user='collector',bearer=True,headers={'Origin':None}).json()
        self.assertTrue(actual['capture_paused']);self.assertFalse(actual['permissions']['capture']);self.assertTrue(actual['permissions']['read'])
    def test_03_explicit_final_snapshot_reads_durable_commit_not_only_quiet_event_hint(self):
        after=self.state_event();self.segment();self.store.execute("UPDATE segments SET revision=2,translated_text='final translation',translation_state='complete'WHERE id='event-segment'")
        page=self.events(after,user='collector');self.assertEqual(page.status_code,200,page.text)
        actual=self.req('GET','/v1/sessions/'+self.sid,user='collector',bearer=True,headers={'Origin':None});self.assertEqual(actual.status_code,200,actual.text)
        self.assertEqual(actual.json()['segments'][0]['revision'],2);self.assertEqual(actual.json()['segments'][0]['translated_text'],'final translation')
        quiet=self.events(page.json()['cursor'],user='collector').json();self.assertEqual(quiet['events'],[]);self.assertNotIn('snapshot',quiet)
    def test_04_current_bearer_expiry_and_replacement_login_are_independent_records(self):
        after=self.state_event();self.store.execute('UPDATE auth_tokens SET expires=? WHERE hash=?',(time.time()-1,digest('bearer-controller')))
        denied=self.events(after);self.assertEqual(denied.status_code,401,denied.text);self.assertNotIn('Set-Cookie',denied.headers)
        self.assertEqual(self.events(after,user='owner').status_code,200)
        self.assertIsNotNone(self.store.one('SELECT hash FROM auth_tokens WHERE hash=?',(digest('bearer-owner'),)))
    def test_05_workspace_drift_never_reuses_old_session_event_cursor_to_read_foreign_content(self):
        after=self.state_event();self.segment();self.store.execute('UPDATE auth_tokens SET active_tenant_id=? WHERE hash=?',('tenant-b',digest('bearer-controller')))
        result=self.events(after);self.assertNotEqual(result.status_code,200);self.assertNotIn('synthetic source',result.text)
        self.store.execute('UPDATE auth_tokens SET active_tenant_id=? WHERE hash=?',('tenant-a',digest('bearer-controller')))
        recovered=self.events(after);self.assertEqual(recovered.status_code,200,recovered.text);self.assertEqual(recovered.json()['events'][0]['session_id'],self.sid)
    def test_06_volatile_clear_uses_same_cursor_and_drafts_remain_refresh_only_no_usage(self):
        after=self.state_event();row={'session_id':self.sid,'track_id':'temporary','segment_id':'partial','revision':1,'source_revision':1,'start_ms':0,'end_ms':10,'source_text':'synthetic','is_final':False,'translated_text':None}
        self.app.state.live_partial_segments=lambda sid:[dict(row)];first=self.events(after).json()
        self.app.state.live_partial_segments=lambda sid:[];second=self.events(after).json()
        self.assertEqual(first['cursor'],second['cursor']);self.assertEqual(second['events'],[]);self.assertEqual(second['partial_segments'],[])
        self.assertEqual(self.store.one('SELECT sample_count FROM usage WHERE session_id=?',(self.sid,))['sample_count'],0)
        self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM segments')['n'],0)
if __name__=='__main__':unittest.main()
