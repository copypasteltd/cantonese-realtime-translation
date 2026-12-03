"""Finite pagination invariants; not SQL performance or real browser evidence."""
from copy import deepcopy
from pathlib import Path
import random
import sys
import unittest
HERE=Path(__file__).resolve().parent
if str(HERE)not in sys.path:sys.path.insert(0,str(HERE))
from management_directory_reference import DirectoryCard,page,pin

def rows(count):return[{"cursor":i*3+2,"key":("user"+str(i),"viewer"),"version":i+1}for i in range(count)]

class ManagementDirectoryReferenceTests(unittest.TestCase):
    def test_01_generated_forward_pages_are_partition_of_sparse_ordered_directory(self):
        rng=random.Random(2133)
        for _ in range(90):
            expected=rows(rng.randrange(0,450));rng.shuffle(expected);after=0;seen=[];size=rng.randrange(1,21)
            while True:
                selected,next_cursor,previous=page(expected,after,size);self.assertLessEqual(len(selected),size);self.assertEqual(previous is None,after==0);seen.extend(r["cursor"]for r in selected)
                if next_cursor is None:break
                self.assertGreater(next_cursor,after);after=next_cursor
            self.assertEqual(seen,sorted(r["cursor"]for r in expected));self.assertEqual(len(seen),len(set(seen)))
    def test_02_every_noninitial_page_has_exact_previous_roundtrip_including_partial_tail(self):
        for count in(1,20,21,39,40,41,205):
            values=rows(count);after=0;prior=None
            while True:
                current,next_cursor,previous=page(values,after,20)
                if previous is not None:self.assertEqual(page(values,previous,20)[0],prior)
                if next_cursor is None:break
                prior=current;after=next_cursor
    def test_03_pin_changes_for_insert_delete_and_edit_but_not_row_enumeration_order(self):
        values=rows(205);original=pin("members","tenant",values);self.assertEqual(original,pin("members","tenant",list(reversed(values))))
        edited=deepcopy(values);edited[0]["version"]+=1;self.assertNotEqual(original,pin("members","tenant",edited))
        self.assertNotEqual(original,pin("members","tenant",values[1:]));self.assertNotEqual(original,pin("members","tenant",values+[{"cursor":900,"key":("new","member"),"version":1}]))
        self.assertNotEqual(original,pin("roles","tenant",values));self.assertNotEqual(original,pin("members","other",values))
    def test_04_page_replaces_only_current_rows_and_preserves_typed_draft(self):
        card=DirectoryCard();card.draft={"user":"offpage","role":"controller","revoked":True};expected=deepcopy(card.draft);data=rows(205)
        for after in(0,59,119,179):
            selected,next_cursor,previous=page(data,after);ticket=card.begin();self.assertTrue(card.publish(ticket,selected,"a"*64,after,next_cursor,previous));card.settle(ticket);self.assertEqual(card.draft,expected);self.assertEqual(card.rows,selected);self.assertLessEqual(len(card.rows),20)
    def test_05_failed_read_keeps_last_valid_rows_and_draft_but_blocks_navigation_and_cas(self):
        card=DirectoryCard();ticket=card.begin();selected,n,p=page(rows(30));card.publish(ticket,selected,"a"*64,0,n,p);card.settle(ticket);card.draft={"user":"copyable"};ticket=card.begin();card.failed(ticket);card.settle(ticket)
        self.assertEqual(card.rows,selected);self.assertEqual(card.draft,{"user":"copyable"});self.assertIsNone(card.next);self.assertIsNone(card.previous)
        with self.assertRaises(ValueError):card.expected_version(selected[0]["key"])
    def test_06_save_invalidates_page_not_row_version_or_other_compound_role(self):
        card=DirectoryCard();ticket=card.begin();values=[{"cursor":1,"key":("user","viewer"),"version":3},{"cursor":2,"key":("user","collector"),"version":9}]
        card.publish(ticket,values,"a"*64,0,None,None);card.settle(ticket);self.assertEqual(card.expected_version(("user","viewer")),3);self.assertEqual(card.expected_version(("user","collector")),9);self.assertEqual(card.expected_version(("user","controller")),0)
        ticket=card.begin();card.saved(ticket,{"key":("user","viewer"),"version":4});card.settle(ticket);self.assertEqual(card.receipt["version"],4);self.assertEqual(card.rows,values)
        with self.assertRaises(ValueError):card.expected_version(("user","collector"))
    def test_07_old_identity_response_and_finally_never_publish_or_unlock_successor(self):
        card=DirectoryCard();old=card.begin();card.reset();current=card.begin();self.assertFalse(card.publish(old,rows(1),"a"*64,0,None,None));card.failed(old);card.settle(old);self.assertEqual(card.pending,current);self.assertEqual(card.rows,[])
        self.assertTrue(card.publish(current,rows(1),"b"*64,0,None,None));card.settle(current);self.assertTrue(card.valid)
    def test_08_anchor_validation_no_empty_nonnative_guess_and_returned_values_detached(self):
        for after,size in((1,20),(-1,20),(0,0),(0,21),(True,20)):
            with self.assertRaises(ValueError):page(rows(5),after,size)
        selected,_,_=page(rows(5));selected[0]["version"]=99;self.assertEqual(rows(5)[0]["version"],1)
        card=DirectoryCard();self.assertIsNotNone(card.begin());self.assertIsNone(card.begin())
if __name__=="__main__":unittest.main()
