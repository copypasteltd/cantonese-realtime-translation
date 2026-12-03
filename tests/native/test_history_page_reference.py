"""Finite independent keyset/identity/draft properties; no native code executes."""
from copy import deepcopy
from pathlib import Path
import random
import sys
import unittest
HERE=Path(__file__).resolve().parent
if str(HERE)not in sys.path:sys.path.insert(0,str(HERE))
from history_page_reference import cursor,effective_baseline,keyset_page,validate_page,HistoryPageReference


def fixture_page(machine_after='0',human_after='0',size=20,total=251):
    machines=[{'id':3*i+2,'session_id':'s1','segment_id':'seg','revision':i+1}for i in range(total)]
    humans=[{'id':5*i+1,'session_id':'s1','segment_id':'seg','edit_version':i+1,'source_text':'human-'+str(i+1),'translated_text':None}for i in range(total)]
    mr,mn,mp=keyset_page(machines,machine_after,size);hr,hn,hp=keyset_page(humans,human_after,size)
    return {'session_id':'s1','segment_id':'seg','machine':{'id':'seg','segment_id':'seg','source_text':'machine source','translated_text':'machine translation'},
            'history':mr,'human_edits':hr,'edit_version':total,'latest_human_edit':humans[-1]if humans else None,
            'history_page':{'version':'b'*64,'page_size':size,'machine_after':machine_after,'human_after':human_after,'machine_next':mn,'human_next':hn,'machine_previous':mp,'human_previous':hp}}


class HistoryPageReferenceTests(unittest.TestCase):
    def test_generated_sparse_row_pages_cover_all_ids_without_duplicates_and_roundtrip_previous(self):
        rng=random.Random(923)
        for _ in range(70):
            count=rng.randrange(201,560);size=rng.randrange(1,21);ids=sorted(rng.sample(range(1,count*9+1),count));rows=[{'id':i}for i in ids];after='0';seen=[]
            while True:
                page,following,previous=keyset_page(rows,after,size);seen.extend(r['id']for r in page)
                if previous is not None:
                    before,before_next,_=keyset_page(rows,previous,size)
                    self.assertEqual(str(before[-1]['id']),after);self.assertEqual(before_next,after)
                if following is None:break
                after=following
            self.assertEqual(seen,ids)

    def test_latest_baseline_is_not_the_last_row_of_the_visible_first_or_middle_page(self):
        first=fixture_page();middle=fixture_page(human_after=first['history_page']['human_next'])
        self.assertEqual(first['human_edits'][-1]['edit_version'],20)
        self.assertEqual(middle['human_edits'][-1]['edit_version'],40)
        self.assertEqual(effective_baseline(first),effective_baseline(middle))
        self.assertEqual(effective_baseline(first),{'edit_version':251,'source_text':'human-251','translated_text':'machine translation'})

    def test_navigation_replaces_page_and_preserves_literal_draft_fields_and_cas_baseline(self):
        model=HistoryPageReference();model.select('s1','seg');first=fixture_page();model.load(first)
        model.draft.update({'source_text':'未保存\n𠮷 e\u0301','translated_text':'draft %_!+','reason':'literal reason'})
        draft=deepcopy(model.draft);baseline=deepcopy(model.baseline);p=first['history_page'];next_page=fixture_page(machine_after=p['machine_next'])
        request={'page_size':20,'machine_after':p['machine_next'],'human_after':'0','history_version':p['version']}
        self.assertTrue(model.navigate(next_page,request,model.ticket()))
        self.assertEqual(model.draft,draft);self.assertEqual(model.baseline,baseline);self.assertEqual(len(model.page['history']),20)
        self.assertNotEqual(model.page['history'],first['history']);self.assertEqual(model.page['human_edits'],first['human_edits'])

    def test_conflict_preserves_draft_page_and_loaded_version_blocks_navigation_until_explicit_load(self):
        model=HistoryPageReference();model.select('s1','seg');first=fixture_page();model.load(first);model.draft['source_text']='copy me'
        before=deepcopy((model.page,model.baseline,model.draft));self.assertTrue(model.rejected(409,model.ticket()))
        self.assertEqual((model.page,model.baseline,model.draft),before)
        with self.assertRaises(ValueError):model.navigate(first,{'history_version':'b'*64})
        refreshed=fixture_page(total=252);refreshed['history_page']['version']='c'*64;model.load(refreshed)
        self.assertFalse(model.requires_reload);self.assertEqual(model.baseline['edit_version'],252)

    def test_scope_selection_replacement_suppresses_old_page_success_and_denial(self):
        model=HistoryPageReference();model.select('s1','seg');first=fixture_page();model.load(first);old=model.ticket()
        model.select('s2','other');self.assertFalse(model.navigate(first,{},old));self.assertFalse(model.rejected(403,old))
        self.assertEqual(model.session,'s2');self.assertIsNone(model.page);self.assertIsNone(model.draft)

    def test_cursor_and_whole_metadata_reject_numeric_aliases_mismatched_pin_or_bad_neighbors(self):
        for value in(0,True,'00','01','+1','-1','1.0','1\n','１２','9007199254740992'):
            with self.assertRaises(ValueError):cursor(value)
        for change in({'page_size':True},{'page_size':21},{'machine_next':'2'},{'human_previous':'0'},{'machine_after':'01'},{'version':'B'*64},{'unknown':1}):
            value=fixture_page();value['history_page'].update(change)
            with self.assertRaises(ValueError):validate_page(value,'s1','seg')
        with self.assertRaises(ValueError):validate_page(fixture_page(),'s1','seg',{'history_version':'c'*64})

    def test_human_page_can_start_above_version_one_but_must_remain_contiguous_and_scoped(self):
        first=fixture_page();middle=fixture_page(human_after=first['history_page']['human_next'])
        self.assertEqual(validate_page(middle,'s1','seg')['human_edits'][0]['edit_version'],21)
        for mutation in('gap','scope','duplicate','latest'):
            value=deepcopy(middle)
            if mutation=='gap':value['human_edits'][1]['edit_version']+=1
            if mutation=='scope':value['human_edits'][1]['segment_id']='other'
            if mutation=='duplicate':value['human_edits'][1]['id']=value['human_edits'][0]['id']
            if mutation=='latest':value['latest_human_edit']['edit_version']-=1
            with self.assertRaises(ValueError):validate_page(value,'s1','seg')

    def test_reference_values_are_detached_and_bounded_while_current_authority_clears_private_state(self):
        source=fixture_page();parsed=validate_page(source,'s1','seg');source['history'][0]['id']=999999
        self.assertNotEqual(parsed['history'][0]['id'],999999)
        model=HistoryPageReference();model.select('s1','seg');model.load(parsed);self.assertTrue(model.rejected(410,model.ticket()))
        self.assertIsNone(model.page);self.assertIsNone(model.baseline);self.assertIsNone(model.draft)
        too_many=fixture_page();too_many['history'].append(deepcopy(too_many['history'][-1]))
        with self.assertRaises(ValueError):validate_page(too_many,'s1','seg')


if __name__=='__main__':unittest.main()
