"""Only temporary packaging paths; no real archives/services are started."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from tooling.supply_chain.source_files import SourceInputError
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('package_guard_fixture',ROOT/'tooling/package_sources.py')
packaging=importlib.util.module_from_spec(spec);spec.loader.exec_module(packaging)


class PackagingGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'product';self.root.mkdir()
        self.out=self.root/'artifacts/packages'
        self.summary=self.root/'artifacts/code-check/summary.json';self.summary.parent.mkdir(parents=True)
        self.summary.write_text(json.dumps({'passed':True,'service_start_allowed':False}),encoding='utf-8')
        self.patchers=[patch.object(packaging,'ROOT',self.root),patch.object(packaging,'OUT',self.out)]
        for value in self.patchers:value.start();self.addCleanup(value.stop)

    def symlink(self,path,target,*,directory=False):
        try:path.symlink_to(target,target_is_directory=directory)
        except(OSError,NotImplementedError):self.skipTest('Host cannot create temporary symlinks')

    def test_summary_uses_checked_binary_reader_not_unbounded_path_read_text(self):
        with patch.object(Path,'read_text',side_effect=AssertionError('Unbounded read forbidden')):
            paths=list(packaging.sources())
        self.assertIn(self.summary,paths)

    def test_linked_summary_is_rejected_before_any_descriptor_is_opened(self):
        outside=Path(self.temp.name)/'outside.json';outside.write_text('{}',encoding='utf-8')
        self.summary.unlink();self.symlink(self.summary,outside)
        with patch('tooling.supply_chain.source_files.os.open')as opened:
            with self.assertRaises(SourceInputError):list(packaging.sources())
            opened.assert_not_called()

    def test_oversize_summary_is_rejected_before_any_content_read(self):
        with self.summary.open('wb')as output:output.truncate(8*1024*1024+1)
        with patch('tooling.supply_chain.source_files.os.open')as opened:
            with self.assertRaises(SourceInputError)as raised:list(packaging.sources())
            self.assertEqual(raised.exception.code,'source_input_budget');opened.assert_not_called()

    def test_linked_output_ancestor_cannot_create_external_packages_directory(self):
        self.summary.unlink();self.summary.parent.rmdir();(self.root/'artifacts').rmdir()
        outside=Path(self.temp.name)/'outside';outside.mkdir()
        self.symlink(self.root/'artifacts',outside,directory=True)
        with self.assertRaises(SourceInputError):packaging._publish('fixture.zip',b'fixture')
        self.assertFalse((outside/'packages').exists())
        self.assertEqual(list(outside.iterdir()),[])

    def test_publish_is_atomic_per_file_and_rejects_linked_target(self):
        packaging._publish('fixture.zip',b'first');path=self.out/'fixture.zip'
        self.assertEqual(path.read_bytes(),b'first')
        packaging._publish('fixture.zip',b'second');self.assertEqual(path.read_bytes(),b'second')
        self.assertEqual([p.name for p in self.out.iterdir()],['fixture.zip'])
        outside=Path(self.temp.name)/'outside.zip';outside.write_bytes(b'do not modify')
        path.unlink();self.symlink(path,outside)
        with self.assertRaises(SourceInputError):packaging._publish('fixture.zip',b'replacement')
        self.assertEqual(outside.read_bytes(),b'do not modify')

    def test_invalid_output_basename_rejects_without_creating_directories(self):
        for name in ('../private.zip','private/fixture.zip','private\\fixture.zip','x:stream','.','..',''):
            with self.subTest(name=name),self.assertRaises(SourceInputError):packaging._publish(name,b'fixture')
        self.assertFalse(self.out.exists())


if __name__=='__main__':unittest.main()
