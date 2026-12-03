"""Tiny temporary JSON only. Never read actual corpus/audio/models or start a service."""
import copy
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
from tooling.offline_evaluation import input_files as inputs


class InputFileTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.path=self.root/'fixture.json'
        self.path.write_bytes(b'{"fixture":1}')

    def error(self,code,callback):
        with self.assertRaises(inputs.EvaluationInputError)as raised:callback()
        self.assertEqual(raised.exception.code,code)
        self.assertEqual(str(raised.exception),code)
        self.assertNotIn(str(self.root),repr(raised.exception))

    def test_explicit_absolute_regular_json_is_read_only_and_raw_digest_matches(self):
        raw=self.path.read_bytes();before=self.path.stat()
        value,digest=inputs.read_document(str(self.path))
        self.assertEqual(value,{'fixture':1});self.assertEqual(digest,hashlib.sha256(raw).hexdigest())
        self.assertEqual(self.path.read_bytes(),raw);self.assertEqual(self.path.stat().st_mtime_ns,before.st_mtime_ns)

    def test_relative_nonjson_traversal_device_unc_ads_and_control_reject_before_open(self):
        examples=['fixture.json',str(self.root/'model.onnx'),str(self.root/'audio.wav'),str(self.root/'..'/'fixture.json'),
                  r'\\server\share\fixture.json',r'\\?\C:\fixture.json',str(self.path)+':stream',str(self.root/'bad\n.json')]
        with patch.object(inputs.os,'open')as opened:
            for value in examples:
                with self.subTest(value=value):self.error('eval_input_unsafe',lambda:inputs.read_document(value))
            opened.assert_not_called()

    def test_missing_and_directory_paths_fail_with_fixed_path_free_error(self):
        self.error('eval_input_invalid',lambda:inputs.read_document(self.root/'missing.json'))
        directory=self.root/'directory.json';directory.mkdir()
        self.error('eval_input_unsafe',lambda:inputs.read_document(directory))

    def test_size_cap_rejects_before_open_and_exact_boundary_is_allowed(self):
        with patch.object(inputs,'MAX_DOCUMENT_BYTES',12),patch.object(inputs.os,'open')as opened:
            self.path.write_bytes(b' '*13)
            self.error('eval_input_too_large',lambda:inputs.read_document(self.path));opened.assert_not_called()
        self.path.write_bytes(b'{"a":1}'+b' '*5)
        with patch.object(inputs,'MAX_DOCUMENT_BYTES',12):self.assertEqual(inputs.read_document(self.path)[0],{'a':1})

    def test_strict_utf8_duplicate_keys_nonfinite_bom_and_top_array_reject(self):
        for raw in (b'\xff',b'\xef\xbb\xbf{}',b'{"a":1,"a":2}',b'{"a":NaN}',b'{"a":Infinity}',b'[]',b'null',b'{"a":'):
            self.path.write_bytes(raw)
            with self.subTest(raw=raw):self.error('eval_input_invalid',lambda:inputs.read_document(self.path))

    def test_depth_guard_handles_escaped_quotes_and_brackets_inside_text(self):
        value={'quote':'" [ ] { } \\ \n'};self.path.write_text(json.dumps(value),encoding='utf-8')
        self.assertEqual(inputs.read_document(self.path)[0],value)
        self.path.write_text('{"x":'+ '['*33+'0'+']'*33+'}',encoding='utf-8')
        self.error('eval_input_invalid',lambda:inputs.read_document(self.path))

    def test_symlink_file_and_parent_are_refused_without_following(self):
        target=self.root/'target.json';target.write_text('{"private":"fixture"}',encoding='utf-8')
        linked=self.root/'linked.json';folder=self.root/'linked-folder'
        try:
            linked.symlink_to(target);folder.symlink_to(self.root,target_is_directory=True)
        except (OSError,NotImplementedError):self.skipTest('Temporary symlink creation is unavailable on this host')
        with patch.object(inputs.os,'open')as opened:
            self.error('eval_input_unsafe',lambda:inputs.read_document(linked))
            self.error('eval_input_unsafe',lambda:inputs.read_document(folder/'target.json'))
            opened.assert_not_called()

    def test_reparse_attributes_are_rejected_even_when_mode_is_regular(self):
        info=self.path.stat()
        self.assertFalse(inputs._linked(info))
        class Reparse:
            st_mode=stat.S_IFREG|0o600
            st_file_attributes=inputs.REPARSE_POINT
        self.assertTrue(inputs._linked(Reparse()))

    def test_observed_file_descriptor_change_is_rejected_and_descriptor_closed(self):
        real_fstat=inputs.os.fstat;real_close=inputs.os.close;calls=0;closed=[]
        def changing(fd):
            nonlocal calls
            value=real_fstat(fd);calls+=1
            if calls==2:
                values=list(value);values[6]+=1
                return os.stat_result(values)
            return value
        def close(fd):closed.append(fd);return real_close(fd)
        with patch.object(inputs.os,'fstat',side_effect=changing),patch.object(inputs.os,'close',side_effect=close):
            self.error('eval_input_changed',lambda:inputs.read_document(self.path))
        self.assertEqual(len(closed),1)

    def test_observed_path_replacement_after_read_is_rejected(self):
        real_chain=inputs._chain;count=0
        def changed(path):
            nonlocal count
            count+=1
            values=real_chain(path)
            if count==2:
                info=list(values[-1]);info[1]+=1;values[-1]=os.stat_result(info)
            return values
        with patch.object(inputs,'_chain',side_effect=changed):
            self.error('eval_input_changed',lambda:inputs.read_document(self.path))

    def test_windows_cross_api_exception_does_not_weaken_same_source_identity_checks(self):
        from types import SimpleNamespace
        base=dict(st_dev=1,st_ino=7,st_mode=stat.S_IFREG|0o777,st_nlink=1,st_size=12,st_mtime_ns=10,st_ctime_ns=20,st_file_attributes=0)
        path=SimpleNamespace(**base);fd=SimpleNamespace(**{**base,'st_mode':stat.S_IFREG|0o666,'st_ctime_ns':30})
        with patch.object(inputs.os,'name','nt'):
            self.assertTrue(inputs._same_handle(path,fd))
            for field in ('st_dev','st_ino','st_nlink','st_size','st_mtime_ns','st_file_attributes'):
                changed=SimpleNamespace(**{**fd.__dict__,field:getattr(fd,field)+1})
                self.assertFalse(inputs._same_handle(path,changed),field)
            self.assertNotEqual(inputs._metadata(path),inputs._metadata(fd))


if __name__=='__main__':unittest.main()
