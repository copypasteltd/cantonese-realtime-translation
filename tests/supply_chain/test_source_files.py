"""Temporary regular-source reads only; no dependency restore or product runtime."""
import io
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
from tooling.supply_chain import source_files as source
from tooling.supply_chain.archive import zip_bytes,PackageBuildError


class SourceReadTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.path=self.root/'fixture.txt';self.path.write_bytes(b'fixture')

    def test_regular_byte_snapshot_is_read_only(self):
        before=self.path.stat()
        self.assertEqual(source.read_regular_bytes(self.root,'fixture.txt'),b'fixture')
        self.assertEqual(self.path.stat().st_mtime_ns,before.st_mtime_ns)

    def test_unsafe_relative_paths_never_open(self):
        with patch.object(source.os,'open')as opened:
            for path in ('../fixture.txt','/fixture.txt','x\\file','x:stream','a//b','./a','a/../b','a.','a ','bad\nname','NUL','CON.txt','folder/COM1.txt','x?y'):
                with self.assertRaises(source.SourceInputError):source.read_regular_bytes(self.root,path)
            opened.assert_not_called()

    def test_byte_budget_is_actual_integer_and_checked_before_open(self):
        for budget in (True,0,-1,1.0,8*1024*1024+1):
            with self.assertRaises(source.SourceInputError):source.read_regular_bytes(self.root,'fixture.txt',max_bytes=budget)
        with patch.object(source.os,'open')as opened:
            with self.assertRaises(source.SourceInputError)as rejected:source.read_regular_bytes(self.root,'fixture.txt',max_bytes=6)
            self.assertEqual(rejected.exception.code,'source_input_budget');opened.assert_not_called()

    def test_missing_nonregular_and_linked_sources_have_fixed_errors(self):
        with self.assertRaises(source.SourceInputError)as failure:source.read_regular_bytes(self.root,'private-missing.txt')
        self.assertNotIn('private',str(failure.exception));self.assertNotIn(str(self.root),str(failure.exception))
        (self.root/'directory').mkdir()
        with self.assertRaises(source.SourceInputError):source.read_regular_bytes(self.root,'directory')
        link=self.root/'link.txt'
        try:link.symlink_to(self.path)
        except(OSError,NotImplementedError):self.skipTest('Host cannot create temporary symlink')
        with self.assertRaises(source.SourceInputError):source.read_regular_bytes(self.root,'link.txt')

    def test_changed_descriptor_and_changed_path_are_rejected(self):
        real=source.os.fstat;calls=0
        def changed(fd):
            nonlocal calls
            value=real(fd);calls+=1
            if calls==2:
                fields=list(value);fields[6]+=1;return os.stat_result(fields)
            return value
        with patch.object(source.os,'fstat',side_effect=changed):
            with self.assertRaises(source.SourceInputError)as failure:source.read_regular_bytes(self.root,'fixture.txt')
        self.assertEqual(failure.exception.code,'source_input_changed')

    def test_reparse_flag_is_rejected_independently_from_regular_mode(self):
        from types import SimpleNamespace
        self.assertTrue(source._linked(SimpleNamespace(st_mode=stat.S_IFREG|0o644,st_file_attributes=0x400)))
        self.assertFalse(source._linked(self.path.stat()))


class DeterministicZipTests(unittest.TestCase):
    def test_same_bytes_are_identical_regardless_of_mapping_order(self):
        import zipfile
        data={'alpha.txt':b'one','目录/beta.txt':b'two'}
        left=zip_bytes(data);right=zip_bytes(dict(reversed(list(data.items()))))
        self.assertEqual(left,right)
        with zipfile.ZipFile(io.BytesIO(left))as archive:
            self.assertEqual(archive.namelist(),sorted(data))
            for info in archive.infolist():
                self.assertEqual(info.date_time,(1980,1,1,0,0,0))
                self.assertEqual(info.external_attr>>16,stat.S_IFREG|0o644)
                self.assertEqual(archive.read(info.filename),data[info.filename])

    def test_unsafe_aliases_devices_and_unicode_casefold_collisions_reject(self):
        for name in ('../a','/a','a\\b','a:stream','a//b','a/./b','CON.txt','folder/NUL','x.','x ','x?y','a\u200bb','e\u0301.txt'):
            with self.subTest(name=name),self.assertRaises(PackageBuildError):zip_bytes({name:b''})
        with self.assertRaises(PackageBuildError):zip_bytes({'One.txt':b'a','one.txt':b'b'})
        with self.assertRaises(PackageBuildError):zip_bytes({'Straße.txt':b'a','STRASSE.txt':b'b'})

    def test_types_and_per_member_budgets_are_enforced_before_compression(self):
        for value in ([],{}, {'one':'text'}, {'one':bytearray(b'x')}):
            with self.assertRaises(PackageBuildError):zip_bytes(value)
        with self.assertRaises(PackageBuildError):zip_bytes({'one':b'x'*(8*1024*1024+1)})


if __name__=='__main__':unittest.main()
