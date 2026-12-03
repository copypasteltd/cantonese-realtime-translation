"""Native-facing no-Origin bearer contract fixtures; no native HTTP/parser/SDK execution.

Uses the real gate/app routes with no-socket ASGI and fake readiness only. Server
implementation is unchanged. These checks exercise the wire native clients consume.
"""
import importlib.util
import json
from pathlib import Path
import time
import unittest
from services.api.store import digest
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('native_gate_contract_fixture',ROOT/'tests/api/test_capture_gate.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)

class NativeCaptureGateContractTests(unittest.TestCase):
    setUp=fixture.CaptureGateTests.setUp
    send=fixture.CaptureGateTests.send
    req=fixture.CaptureGateTests.req
    session=fixture.CaptureGateTests.session
    actor=fixture.CaptureGateTests.actor
    body=fixture.CaptureGateTests.body
    def native(self,method='GET',user='controller',body=fixture.ABSENT):
        return self.req(method,user=user,bearer=True,headers={'Origin':None},body=body)
    def test_native_bearer_controller_redacted_snapshot_controls_without_owner_or_provider(self):
        read=self.native();self.assertEqual(read.status_code,200,read.text)
        value=read.json();self.assertEqual(value,{'session_id':self.sid,'paused':False,'version':0,'scope':'new_tracks_only','requires_explicit_start':True,'applies_after_all_tracks_ended':True})
        changed=self.native('POST',body=self.body(True,0));self.assertEqual(changed.status_code,200,changed.text)
        self.assertTrue(changed.json()['paused']);self.assertEqual(self.capabilities.calls,0)
        snapshot=self.req('GET','/v1/sessions/'+self.sid,user='controller',bearer=True,headers={'Origin':None}).json()
        self.assertNotIn('tenant_id',snapshot);self.assertNotIn('owner_id',snapshot);self.assertTrue(snapshot['permissions']['control']);self.assertFalse(snapshot['permissions']['owner'])
        self.assertTrue(snapshot['capture_paused']);self.assertTrue(snapshot['permissions']['read']);self.assertFalse(snapshot['permissions']['capture'])
    def test_native_wire_is_small_closed_no_store_and_contains_no_auth_or_content(self):
        for reply in(self.native(),self.native('POST',body=self.body(True,0))):
            self.assertEqual(reply.status_code,200,reply.text);self.assertLess(len(reply.content),4096)
            self.assertTrue(reply.headers['Content-Type'].startswith('application/json'));self.assertEqual(reply.headers['Cache-Control'],'no-store');self.assertNotIn('Set-Cookie',reply.headers)
            self.assertEqual(set(reply.json()),{'session_id','paused','version','scope','requires_explicit_start','applies_after_all_tracks_ended'})
            for secret in('private fixture title','bearer-controller',digest('bearer-controller'),'user-controller','tenant-a','segments','stream_token'):self.assertNotIn(secret,reply.text)
    def test_native_selected_tenant_drift_cannot_apply_an_old_loaded_gate(self):
        loaded=self.native().json();self.store.execute('UPDATE auth_tokens SET active_tenant_id=? WHERE hash=?',('tenant-b',digest('bearer-controller')))
        result=self.native('POST',body=self.body(True,loaded['version']));self.assertNotEqual(result.status_code,200);self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM session_capture_gates')['n'],0)
        self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM capture_gate_audit')['n'],0)
    def test_native_current_credential401_precedes_resource_hint_and_never_rotates_cookies(self):
        loaded=self.native().json();self.store.execute('DELETE FROM auth_tokens WHERE hash=?',(digest('bearer-controller'),))
        result=self.native('POST',body=self.body(True,loaded['version']));self.assertEqual(result.status_code,401,result.text);self.assertNotIn('Set-Cookie',result.headers)
        self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM session_capture_gates')['n'],0)
        self.assertIsNotNone(self.store.one('SELECT hash FROM auth_tokens WHERE hash=?',(digest('bearer-owner'),)))
    def test_native_resume_response_is_not_capture_authority_for_controller_or_new_track(self):
        self.assertEqual(self.native('POST',body=self.body(True,0)).status_code,200)
        result=self.native('POST',body=self.body(False,1));self.assertEqual(result.status_code,200,result.text);self.assertFalse(result.json()['paused'])
        snapshot=self.req('GET','/v1/sessions/'+self.sid,user='controller',bearer=True,headers={'Origin':None}).json()
        self.assertTrue(snapshot['permissions']['control']);self.assertFalse(snapshot['permissions']['capture']);self.assertFalse(snapshot['capture_paused'])
        denied=self.req('POST','/v1/sessions/'+self.sid+'/tracks',user='controller',bearer=True,headers={'Origin':None},body={'source_type':'mic','client_instance':'native-contract'})
        self.assertEqual(denied.status_code,404,denied.text);self.assertEqual(self.capabilities.calls,1) # The authorized snapshot, not gate commands or denied creation.
        self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM tracks')['n'],0)
    def test_native_gate_version_survives_unrelated_caption_metadata_version_and_expires_failclosed(self):
        loaded=self.native().json();self.store.execute('UPDATE sessions SET version=version+5 WHERE id=?',(self.sid,))
        reply=self.native('POST',body=self.body(True,loaded['version']));self.assertEqual(reply.status_code,200,reply.text);self.assertEqual(reply.json()['version'],1)
        self.store.execute('UPDATE sessions SET expires_at=? WHERE id=?',(time.time()-1,self.sid))
        before=self.store.one('SELECT * FROM sessions WHERE id=?',(self.sid,));denied=self.native('POST',body=self.body(False,1));self.assertEqual(denied.status_code,410,denied.text)
        self.assertEqual(self.store.one('SELECT * FROM sessions WHERE id=?',(self.sid,)),before);self.assertEqual(self.store.one('SELECT version FROM session_capture_gates WHERE session_id=?',(self.sid,))['version'],1)
if __name__=='__main__':unittest.main()
