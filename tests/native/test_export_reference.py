"""Synthetic finite lifecycle examples; no native UI/network/filesystem execution."""
import hashlib
from pathlib import Path
import random
import sys
import unittest
HERE=Path(__file__).resolve().parent
if str(HERE)not in sys.path:sys.path.insert(0,str(HERE))
from export_reference import ExportReference,MIMES


class ExportReferenceTests(unittest.TestCase):
    def ready(self):
        value=ExportReference();value.replace('workspace','session',{'read':True,'export':True,'expires_at':100})
        return value
    def received(self,value,ticket):
        return value.response(ticket,200,b'synthetic transcript',mime='text/plain',version='a'*64,now=1,format='txt')

    def test_download_and_save_requires_explicit_choice_current_scope_and_new_local_path(self):
        value=self.ready();ticket=value.begin('txt','machine',1);self.assertTrue(self.received(value,ticket))
        for options in ({'confirmed':False,'exists':False,'local_regular_path':True},
                        {'confirmed':True,'exists':True,'local_regular_path':True},
                        {'confirmed':True,'exists':False,'local_regular_path':False}):
            self.assertFalse(value.commit(ticket,now=1,**options));self.assertEqual(value.saved,[])
        self.assertTrue(value.commit(ticket,confirmed=True,exists=False,local_regular_path=True,now=1))
        self.assertEqual(len(value.saved),1);self.assertIsNone(value.payload)

    def test_generated_identity_or_session_replacement_never_saves_old_export(self):
        rng=random.Random(16001)
        for _ in range(120):
            value=self.ready();ticket=value.begin('txt','reviewed',1);self.assertTrue(self.received(value,ticket))
            for __ in range(rng.randrange(1,7)):value.replace('other','another',{'read':True,'export':True,'expires_at':100})
            self.assertFalse(self.received(value,ticket));self.assertFalse(value.commit(ticket,confirmed=True,exists=False,local_regular_path=True,now=1))
            self.assertEqual(value.saved,[]);self.assertIsNone(value.payload)

    def test_cancel_and_late_release_cannot_unlock_new_export(self):
        value=self.ready();old=value.begin('txt','machine',1);value.cancel();new=value.begin('txt','reviewed',1)
        value.release(old);self.assertEqual(value.busy_owner,new)
        self.assertFalse(self.received(value,old));self.assertTrue(self.received(value,new))

    def test_current_401_wins_over_render_cancel_but_old_identity_cannot_clear_new(self):
        value=self.ready();ticket=value.begin('txt','machine',1);value.cancel()
        self.assertFalse(value.response(ticket,401,b'',mime='text/plain',version='a'*64,now=1,format='txt'))
        self.assertIsNone(value.workspace);self.assertIsNone(value.payload)
        value=self.ready();ticket=value.begin('txt','machine',1);value.replace('new','new',{'read':True,'export':True,'expires_at':100})
        self.assertFalse(value.response(ticket,401,b'',mime='text/plain',version='a'*64,now=1,format='txt'))
        self.assertEqual(value.workspace,'new')

    def test_read_only_scope_or_changed_export_rights_never_grants_save(self):
        value=self.ready();value.authority['export']=False
        with self.assertRaises(ValueError):value.begin('txt','machine',1)
        value=self.ready();ticket=value.begin('txt','machine',1);self.assertTrue(self.received(value,ticket))
        value.authority['export']=False
        self.assertFalse(value.commit(ticket,confirmed=True,exists=False,local_regular_path=True,now=1))
        self.assertEqual(value.saved,[])

    def test_expiry_before_download_or_commit_does_not_create_output(self):
        value=self.ready();ticket=value.begin('txt','machine',1)
        self.assertFalse(value.response(ticket,200,b'text',mime='text/plain',version='a'*64,now=101,format='txt'))
        value=self.ready();ticket=value.begin('txt','machine',1);self.assertTrue(self.received(value,ticket))
        self.assertFalse(value.commit(ticket,confirmed=True,exists=False,local_regular_path=True,now=101))
        self.assertEqual(value.saved,[])

    def test_headers_mime_versions_utf8_and_byte_budget_are_explicit(self):
        for mime,version,body in [('text/html','a'*64,b'x'),('text/plain','A'*64,b'x'),('text/plain','a'*63,b'x'),('text/plain','a'*64,b'x'*(8*1024*1024+1))]:
            value=self.ready();ticket=value.begin('txt','machine',1)
            self.assertFalse(value.response(ticket,200,body,mime=mime,version=version,now=1,format='txt'))
        value=self.ready();ticket=value.begin('txt','machine',1)
        with self.assertRaises(UnicodeError):value.response(ticket,200,b'\xff',mime='text/plain',version='a'*64,now=1,format='txt')
        self.assertIsNone(value.payload)

    def test_format_edition_validation_and_server_version_is_not_local_content_hash(self):
        value=self.ready()
        for format,edition in [('pdf','machine'),('txt','all'),('txt?token=secret','machine')]:
            with self.assertRaises(ValueError):value.begin(format,edition,1)
        ticket=value.begin('txt','machine',1);self.assertTrue(self.received(value,ticket))
        self.assertEqual(value.local_hash,hashlib.sha256(b'synthetic transcript').hexdigest())
        self.assertNotEqual(value.local_hash,value.result_version)
        self.assertEqual(len(MIMES),4)


if __name__=='__main__':unittest.main()
