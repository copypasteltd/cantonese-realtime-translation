"""Real authorized snapshot/draft wire; synthetic projection, no model/listener/native execution."""
import importlib.util
import json
from pathlib import Path
import socket
import time
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('native_draft_contract_fixture',ROOT/'tests/api/test_draft_translation.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
FIELDS={'session_id','track_id','segment_id','source_revision','revision','start_ms','end_ms','source_text','translated_text','is_final','kind','source_basis','model_profile_version'}

class NativeTranslationDraftContractTests(unittest.TestCase):
    run_async=fixture.DraftTranslationTests.run_async
    request=fixture.DraftTranslationTests.request
    def setUp(self):
        for name in('bind','listen','connect','connect_ex'):
            guard=patch.object(socket.socket,name,side_effect=AssertionError('no sockets allowed'));guard.start();self.addCleanup(guard.stop)
        fixture.DraftTranslationTests.setUp(self)
    def seed_draft(self,basis='observed-prefix',source_revision=7,revision=2):
        source=fixture.partial(source_revision)
        row={key:source[key]for key in('session_id','track_id','segment_id','source_revision','start_ms','end_ms')}
        row.update(revision=revision,source_text=source['source_text'][:8],translated_text='synthetic native draft',is_final=False,kind='translation-draft',source_basis=basis,model_profile_version=fixture.PROFILE)
        self.context.online_partial=source;self.context.online_draft=row;return row
    def test_01_authorized_snapshot_exposes_exact_separate_row_with_independent_revisions(self):
        async def exercise():
            for basis in('observed-prefix','max-wait'):
                expected=self.seed_draft(basis)
                reply=await self.request('/v1/sessions/session');self.assertEqual(reply.status_code,200,reply.text);body=reply.json();row=body['translation_drafts'][0]
                self.assertEqual(set(row),FIELDS);self.assertEqual(row,expected);self.assertIs(row['is_final'],False)
                self.assertNotEqual(row['revision'],row['source_revision']);self.assertIsNone(body['partial_segments'][0]['translated_text']);self.assertEqual(body['segments'],[])
                self.assertEqual(self.provider.calls,[])
        self.run_async(exercise)
    def test_02_current_source_revision_time_prefix_or_ending_loss_clears_server_projection(self):
        for mutation in(lambda source:source.update(source_revision=8),lambda source:source.update(start_ms=1),lambda source:source.update(end_ms=2001),lambda source:source.update(source_text='rewritten unrelated source')):
            self.seed_draft();mutation(self.context.online_partial);self.assertEqual(self.manager.translation_drafts('session'),[])
        self.seed_draft();self.context.ending=True;self.assertEqual(self.manager.translation_drafts('session'),[])
    def test_03_drafts_do_not_move_durable_cursor_or_history_usage_and_have_no_private_terms(self):
        async def exercise():
            before=(await self.request('/v1/sessions/session/events?after=0')).json()['cursor'];row=self.seed_draft()
            reply=await self.request('/v1/sessions/session/events?after='+before);self.assertEqual(reply.status_code,200,reply.text);body=reply.json()
            self.assertEqual(body['cursor'],before);self.assertEqual(body['events'],[]);self.assertEqual(body['translation_drafts'],[row])
            for table in('segments','transcript_history','human_edits','session_events'):self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM '+table)['n'],0)
            self.assertEqual(self.store.one("SELECT sample_count FROM usage WHERE session_id='session'")['sample_count'],0)
            for key in('owner_id','tenant_id','terminology','epoch','cursor','event_id','client_instance'):self.assertNotIn(key,row)
        self.run_async(exercise)
    def test_04_owner_and_invite_viewer_can_read_but_revocation_prevents_late_snapshot(self):
        async def exercise():
            self.seed_draft();self.store.execute("INSERT INTO invites VALUES('native-invite','session','native-invite-hash',?,0)",(time.time()+600,))
            self.store.execute("INSERT INTO viewer_grants VALUES(?,'native-invite',?)",(fixture.digest('fixture-viewer'),time.time()+600))
            viewed=await self.request('/v1/sessions/session',viewer=True);self.assertEqual(viewed.status_code,200,viewed.text);self.assertEqual(len(viewed.json()['translation_drafts']),1)
            self.assertNotIn('owner_id',viewed.json());self.assertNotIn('tenant_id',viewed.json())
            self.store.execute("UPDATE invites SET revoked=1 WHERE id='native-invite'")
            denied=await self.request('/v1/sessions/session',viewer=True);self.assertNotEqual(denied.status_code,200);self.assertNotIn('synthetic native draft',denied.text)
            self.store.execute('DELETE FROM auth_tokens');denied=await self.request('/v1/sessions/session');self.assertEqual(denied.status_code,401);self.assertNotIn('synthetic native draft',denied.text)
        self.run_async(exercise)
    def test_05_legacy_and_versioned_export_history_search_cannot_include_draft_candidate(self):
        async def exercise():
            self.seed_draft()
            for path in('/v1/sessions/session/export?format=json','/v1/sessions/session/transcript/export?format=json&edition=machine','/v1/sessions/session/transcript/export?format=txt&edition=reviewed','/v1/sessions/session/search?q=synthetic'):
                reply=await self.request(path);self.assertEqual(reply.status_code,200,reply.text)
                self.assertNotIn('synthetic native draft',reply.text);self.assertNotIn('translation_drafts',reply.text)
            history=await self.request('/v1/sessions/session/segments/native/history');self.assertEqual(history.status_code,404)
        self.run_async(exercise)
    def test_06_begin_drain_and_final_processing_clear_drafts_before_durable_commit(self):
        async def exercise():
            self.seed_draft();self.manager.begin_drain(self.context)
            self.assertIsNone(self.context.online_draft);self.assertEqual(self.manager.translation_drafts('session'),[])
            self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM segments')['n'],0)
        self.run_async(exercise)
if __name__=='__main__':unittest.main()
