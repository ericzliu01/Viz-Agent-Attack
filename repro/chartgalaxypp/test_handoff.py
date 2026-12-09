"""Offline integrity/export regression checks; no Ollama or cluster calls."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import handoff


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'source'
        self.name = 'fixture'
        self.package = self.root / self.name
        self.package.mkdir(parents=True)
        (self.package / 'runner.py').write_text('print("fixture")\n')
        hashes = {'runner.py': handoff.sha(self.package / 'runner.py')}
        self.digest = handoff.digest(hashes)
        (self.package / 'package.json').write_text(json.dumps({'hashes': hashes, 'package_digest': self.digest}))
        self.expected = {self.name: {'package_digest': self.digest}}
        self.patcher = patch.object(handoff, 'EXPECTED', self.expected)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.output = contextlib.redirect_stdout(io.StringIO())
        self.output.__enter__()
        self.addCleanup(self.output.__exit__, None, None, None)

    def test_export_excludes_old_outputs_and_preserves_bytes(self):
        old = self.package / 'results/model/record.json'
        old.parent.mkdir(parents=True)
        old.write_text('{"completed": true}')
        dest = Path(self.tmp.name) / 'export'
        handoff.export(self.root, dest, [self.name])
        self.assertFalse((dest / self.name / 'results').exists())
        self.assertEqual((dest / self.name / 'runner.py').read_bytes(), (self.package / 'runner.py').read_bytes())

    def test_missing_input_prevents_export_creation(self):
        (self.package / 'runner.py').unlink()
        dest = Path(self.tmp.name) / 'export'
        with self.assertRaises(ValueError):
            handoff.export(self.root, dest, [self.name])
        self.assertFalse(dest.exists())

    def test_changed_frozen_file_fails(self):
        (self.package / 'runner.py').write_text('tampered')
        with self.assertRaises(ValueError):
            handoff.audit(self.root, [self.name])

    def test_manifest_tampering_fails_pinned_digest(self):
        meta = json.loads((self.package / 'package.json').read_text())
        meta['hashes'] = {}
        meta['package_digest'] = handoff.digest({})
        (self.package / 'package.json').write_text(json.dumps(meta))
        with self.assertRaises(ValueError):
            handoff.inventory(self.root, self.name)

    def test_generated_file_checked(self):
        p = self.package / 'generated'
        p.mkdir()
        image = p / 'image.png'
        image.write_bytes(b'fixture image bytes')
        manifest = {'recipe_digest': self.digest, 'hashes': {'generated/image.png': handoff.sha(image)}}
        self.expected[self.name]['artifact_digest'] = handoff.digest(manifest)
        manifest['artifact_digest'] = self.expected[self.name]['artifact_digest']
        (p / 'manifest.json').write_text(json.dumps(manifest))
        handoff.audit(self.root, [self.name])
        image.unlink()
        with self.assertRaises(ValueError):
            handoff.audit(self.root, [self.name])

    def test_no_overwrite_existing_destination(self):
        dest = Path(self.tmp.name) / 'export'
        dest.mkdir()
        with self.assertRaises(FileExistsError):
            handoff.export(self.root, dest, [self.name])

    def test_path_traversal_and_external_symlink_rejected(self):
        with self.assertRaises(ValueError):
            handoff.safe_file(self.package, '../escape')
        (self.package / 'link').symlink_to(Path(self.tmp.name))
        with self.assertRaises(ValueError):
            handoff.safe_file(self.package, 'link/outside')


if __name__ == '__main__':
    unittest.main()
