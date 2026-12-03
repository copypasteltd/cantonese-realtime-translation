"""Version-bound SQL keyset pages in memory/no-socket ASGI, no model/listener."""
import importlib.util
import json
from pathlib import Path
import time
import unittest
from services.api.store import digest

spec=importlib.util.spec_from_file_location('history_pages_memory_fixture',Path(__file__).with_name('test_desktop_content_contract.py'))
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)


class HistoryPagesTests(unittest.TestCase):
    setUp=fixture.DesktopContentContractTests.setUp
    send=fixture.DesktopContentContractTests.send
    request=fixture.DesktopContentContractTests.request
    edit=fixture.DesktopContentContractTests.edit

    def page(self,**params):return self.request('GET',self.base+'/segments/one/history',params={'page_size':'20','machine_after':'0','human_after':'0',**params})
    def many(self,n=237):
        with self.store.transaction()as db:
            for revision in range(3,n+3):
                db.execute("UPDATE segments SET revision=?,translated_text=? WHERE id='one'",(revision,'machine-'+str(revision)))
            for version in range(1,n+1):
                db.execute("INSERT INTO human_edits(session_id,segment_id,edit_version,machine_revision,source_revision,source_text,translated_text,author_id,reason)VALUES('session','one',?,?,1,?,NULL,'owner',NULL)",(version,n+2,'human-'+str(version)))

    def test_01_legacy_shape_is_unchanged_and_paged_shape_is_explicit(self):
        old=self.request('GET',self.base+'/segments/one/history');self.assertEqual(old.status_code,200)
        self.assertNotIn('history_page',old.json());self.assertNotIn('latest_human_edit',old.json())
        reply=self.page();self.assertEqual(reply.status_code,200,reply.text)
        body=reply.json();self.assertEqual(body['history'],old.json()['history'])
        self.assertEqual(body['history_page']['page_size'],20);self.assertIsNone(body['latest_human_edit'])
        self.assertRegex(body['history_page']['version'],r'^[a-f0-9]{64}$')
        self.assertEqual(set(body['history_page']),{'version','page_size','machine_after','human_after','machine_next','human_next','machine_previous','human_previous'})

    def test_02_more_than_200_machine_and_human_rows_can_be_read_once_in_order(self):
        self.many();first=self.page().json();pin=first['history_page']['version'];m=h='0';machine=[];human=[]
        while True:
            reply=self.page(machine_after=m,human_after=h,history_version=pin);self.assertEqual(reply.status_code,200,reply.text)
            body=reply.json();machine.extend(r['id']for r in body['history']);human.extend(r['id']for r in body['human_edits'])
            self.assertLessEqual(len(body['history']),20);self.assertLessEqual(len(body['human_edits']),20)
            self.assertEqual(body['history_page']['version'],pin);self.assertEqual(body['latest_human_edit']['edit_version'],237)
            if body['history_page']['machine_next']is None and body['history_page']['human_next']is None:break
            # Exhausted collections use their last row as cursor rather than refetching page zero.
            m=body['history_page']['machine_next']or(str(body['history'][-1]['id'])if body['history']else m)
            h=body['history_page']['human_next']or(str(body['human_edits'][-1]['id'])if body['human_edits']else h)
        self.assertEqual(len(machine),238);self.assertEqual(len(human),237)
        self.assertEqual(machine,sorted(set(machine)));self.assertEqual(human,sorted(set(human)))

    def test_03_latest_edit_is_separate_from_early_page_and_partial_override_follows_machine(self):
        self.many(45);body=self.page().json();self.assertEqual(body['human_edits'][-1]['edit_version'],20)
        self.assertEqual(body['edit_version'],45);self.assertEqual(body['latest_human_edit']['source_text'],'human-45')
        self.assertIsNone(body['latest_human_edit']['translated_text']);self.assertEqual(body['machine']['translated_text'],'machine-47')

    def test_04_machine_and_human_pages_move_independently_and_previous_roundtrips(self):
        self.many(65);first=self.page().json();p=first['history_page'];pin=p['version']
        second=self.page(machine_after=p['machine_next'],history_version=pin).json()
        self.assertEqual(second['human_edits'],first['human_edits']);self.assertNotEqual(second['history'],first['history'])
        back=self.page(machine_after=second['history_page']['machine_previous'],history_version=pin).json()
        self.assertEqual(back['history'],first['history'])
        human_second=self.page(human_after=p['human_next'],history_version=pin).json()
        self.assertEqual(human_second['history'],first['history']);self.assertEqual(human_second['human_edits'][0]['edit_version'],21)

    def test_05_sparse_interleaved_global_row_ids_do_not_turn_into_offsets(self):
        self.many(45)
        with self.store.transaction()as db:
            for version in range(46,73):
                db.execute("INSERT INTO human_edits(session_id,segment_id,edit_version,machine_revision,source_revision,source_text,author_id)VALUES('session','two',?,2,1,'other','owner')",(version-45,))
                db.execute("INSERT INTO human_edits(session_id,segment_id,edit_version,machine_revision,source_revision,source_text,author_id)VALUES('session','one',?,47,1,?,'owner')",(version,'sparse-'+str(version)))
        first=self.page().json();pin=first['history_page']['version'];after='0';seen=[]
        while True:
            body=self.page(human_after=after,history_version=pin).json();seen.extend(r['edit_version']for r in body['human_edits'])
            if body['history_page']['human_next']is None:break
            after=body['history_page']['human_next']
        self.assertEqual(seen,list(range(1,73)))

    def test_06_same_segment_machine_append_invalidates_old_pin_without_rows(self):
        self.many(23);pin=self.page().json()['history_page']['version']
        self.store.execute("UPDATE segments SET revision=26,translated_text='changed'WHERE id='one'")
        reply=self.page(history_version=pin);self.assertEqual(reply.status_code,409,reply.text)
        self.assertEqual(reply.json()['error']['code'],'history_version_conflict');self.assertNotIn('history_page',reply.json())

    def test_07_human_append_invalidates_pin_and_fresh_reload_exposes_latest(self):
        self.many(23);pin=self.page().json()['history_page']['version']
        reply=self.edit({'expected_edit_version':23,'translated_text':'new human'})
        self.assertEqual(reply.status_code,201,reply.text)
        self.assertEqual(self.page(history_version=pin).status_code,409)
        fresh=self.page().json();self.assertEqual(fresh['edit_version'],24);self.assertEqual(fresh['latest_human_edit']['translated_text'],'new human')

    def test_08_unrelated_segment_changes_do_not_invalidate_current_segment_pin(self):
        self.many(23);pin=self.page().json()['history_page']['version']
        self.store.execute("UPDATE segments SET revision=3,translated_text='other'WHERE id='two'")
        reply=self.request('POST',self.base+'/segments/two/edits',json={'expected_edit_version':0,'source_text':'other human'})
        self.assertEqual(reply.status_code,201);self.assertEqual(self.page(history_version=pin).status_code,200)

    def test_09_all_noncanonical_cursor_tokens_are_rejected(self):
        pin=self.page().json()['history_page']['version']
        for value in ('','00','01','+1','-1','1.0','1e2',' 1','1\n','１２','9007199254740992','9'*100):
            for field in('machine_after','human_after'):
                reply=self.page(**{field:value,'history_version':pin});self.assertEqual(reply.status_code,422,(field,value,reply.text))

    def test_10_page_size_requires_canonical_bounded_positive_integer(self):
        for value in('','0','21','01','+1','1.0',' 2','true','２','9'*100):self.assertEqual(self.page(page_size=value).status_code,422,value)
        for value in('1','7','20'):
            body=self.page(page_size=value).json();self.assertEqual(body['history_page']['page_size'],int(value))

    def test_11_version_is_strict_and_required_for_nonzero_cursors(self):
        row=self.page().json()['history'][0]['id']
        self.assertEqual(self.page(machine_after=str(row)).status_code,422)
        for value in('','a'*63,'a'*65,'A'*64,'g'*64,'a'*64+'\n'):
            self.assertEqual(self.page(history_version=value).status_code,422,value)
        self.assertEqual(self.page(history_version='0'*64).status_code,409)

    def test_12_paging_fields_without_size_reject_and_cursor_must_belong_to_collection_and_segment(self):
        for params in({'machine_after':'0'},{'human_after':'0'},{'history_version':'a'*64}):self.assertEqual(self.request('GET',self.base+'/segments/one/history',params=params).status_code,422)
        body=self.page().json();pin=body['history_page']['version']
        foreign=self.store.one("SELECT id FROM transcript_history WHERE segment_id='two'")['id']
        for params in({'machine_after':str(foreign)},{'human_after':str(body['history'][0]['id'])},{'machine_after':'9007199254740991'}):
            self.assertEqual(self.page(history_version=pin,**params).status_code,422)

    def test_13_owner_role_tenant_and_expiry_are_rechecked_before_every_page(self):
        self.many(23);body=self.page().json();params={'page_size':20,'machine_after':body['history_page']['machine_next'],'human_after':'0','history_version':body['history_page']['version']}
        for user in('viewer','collector','controller','foreign'):
            reply=self.request('GET',self.base+'/segments/one/history',user=user,params=params);self.assertEqual(reply.status_code,404,reply.text)
        self.store.execute("UPDATE sessions SET expires_at=?WHERE id='session'",(time.time()-1,))
        self.assertEqual(self.page(history_version=params['history_version']).status_code,410)

    def test_14_current_credential_revocation_is_not_a_page_snapshot_capability(self):
        pin=self.page().json()['history_page']['version'];self.store.execute('DELETE FROM auth_tokens WHERE hash=?',(digest('fixture-owner'),))
        reply=self.page(history_version=pin);self.assertEqual(reply.status_code,401)

    def test_15_empty_collections_and_cursor_at_final_row_return_explicit_terminal_pages(self):
        body=self.page().json();p=body['history_page'];self.assertEqual(body['human_edits'],[])
        self.assertIsNone(p['human_next']);self.assertIsNone(p['human_previous']);self.assertIsNone(p['machine_next'])
        end=self.page(machine_after=str(body['history'][-1]['id']),history_version=p['version']).json()
        self.assertEqual(end['history'],[]);self.assertIsNone(end['history_page']['machine_next']);self.assertEqual(end['history_page']['machine_previous'],'0')

    def test_16_page_requests_do_not_modify_source_history_usage_or_create_background_work(self):
        self.many(23);before=self.store.all('SELECT * FROM segments ORDER BY id');counts={table:self.store.one('SELECT COUNT(*)AS n FROM '+table)['n']for table in('transcript_history','human_edits','usage','frames')}
        first=self.page().json();self.page(history_version=first['history_page']['version'],human_after=first['history_page']['human_next'])
        self.assertEqual(self.store.all('SELECT * FROM segments ORDER BY id'),before)
        self.assertEqual(counts,{table:self.store.one('SELECT COUNT(*)AS n FROM '+table)['n']for table in counts})
        self.assertIsNone(self.app.state.streams.reaper);self.assertFalse(self.store.db.in_transaction)

    def test_17_paged_query_reads_have_lookahead_limits_and_keyset_indexes(self):
        self.many(37);statements=[];self.store.db.set_trace_callback(statements.append)
        try:reply=self.page()
        finally:self.store.db.set_trace_callback(None)
        self.assertEqual(reply.status_code,200)
        selected=[s for s in statements if('SELECT * FROM transcript_history'in s or'SELECT * FROM human_edits'in s)]
        self.assertTrue(selected);self.assertTrue(all('LIMIT'in s for s in selected),selected)
        self.assertTrue(any('id>0 ORDER BY id LIMIT 21'in s for s in selected),selected)
        indexes={r['name']for r in self.store.all("PRAGMA index_list('human_edits')")};self.assertIn('content_edit_page',indexes)

    def test_18_pin_is_deterministic_for_same_snapshot_and_metadata_contains_no_credentials(self):
        self.many(27);first=self.page().json();second=self.page().json();self.assertEqual(first,second)
        self.assertNotIn('fixture-owner',json.dumps(first['history_page']));self.assertNotIn('author_id',first['history_page'])
        self.assertLess(len(json.dumps(first,ensure_ascii=False).encode('utf-8')),8*1024*1024)

    def test_19_large_row_ids_fail_closed_instead_of_rounding_a_json_number(self):
        self.store.execute("INSERT INTO human_edits(id,session_id,segment_id,edit_version,machine_revision,source_revision,source_text,author_id)VALUES(9007199254740992,'session','one',1,2,1,'huge','owner')")
        reply=self.page();self.assertEqual(reply.status_code,413,reply.text)
        self.assertEqual(reply.json()['error']['code'],'history_identifier_range')

    def test_20_page_validation_failure_releases_sql_snapshot_for_next_authorized_read(self):
        pin=self.page().json()['history_page']['version'];self.assertEqual(self.page(machine_after='999',history_version=pin).status_code,422)
        self.assertFalse(self.store.db.in_transaction);self.assertEqual(self.page().status_code,200)


if __name__=='__main__':unittest.main()
