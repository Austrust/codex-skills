"""Exercise whole batches on a temporary filesystem without network I/O."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import archive


class LocalStore(archive.Store):
    def path(self, *parts):
        return self.root.joinpath(*(archive.component(p) for p in parts))


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / 'source'
        self.dst = Path(tmp.name) / 'share'
        self.src.mkdir()
        self.dst.mkdir()
        (self.src / 'sample').write_bytes(b'0123456789')
        io = SimpleNamespace(lstat=os.lstat, mkdir=os.mkdir, listdir=os.listdir,
                             open_file=lambda p, m, **kw: open(p, m), rename=os.rename,
                             stat_volume=lambda _: SimpleNamespace(caller_available_size=2**30))
        self.store = LocalStore(io, self.dst, 'area')
        self.args = [self.src, 'project', '批次']
        self.final = self.dst / 'area' / 'project' / '批次'

    def test_preview_never_creates_target(self):
        self.assertEqual(self.store.archive(*self.args)['bytes'], 10)
        self.assertEqual(list(self.dst.iterdir()), [])

    def test_complete_and_refuse_overwrite(self):
        (self.src / 'nested').mkdir()
        (self.src / 'nested' / '空文件').touch()
        receipt = self.store.archive(*self.args, apply=True)
        self.assertEqual(receipt['files'], 2)
        self.assertEqual(receipt, self.store.verify(*self.args[1:]))
        with self.assertRaises(FileExistsError):
            self.store.archive(*self.args, apply=True)
        (self.final / 'data' / 'sample').write_bytes(b'abcdefghij')
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            self.store.verify(*self.args[1:])

    def test_interrupted_batch(self):
        def interrupt(src, dst, size):
            dst.write(src.read(4))
            raise InterruptedError
        with patch.object(archive, 'copy_verified', interrupt), self.assertRaises(InterruptedError):
            self.store.archive(*self.args, apply=True)
        self.assertFalse(self.final.exists())
        with self.assertRaises(ValueError):
            self.store.archive(*self.args, apply=True)
        self.assertEqual(self.store.archive(*self.args, resume=True)['existing_bytes'], 4)
        receipt = self.store.archive(*self.args, apply=True, resume=True)
        self.assertEqual(receipt, self.store.verify(*self.args[1:]))

    def test_changed_source_rejected(self):
        with patch.object(archive, 'copy_verified', side_effect=InterruptedError), self.assertRaises(InterruptedError):
            self.store.archive(*self.args, apply=True)
        (self.src / 'sample').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.store.archive(*self.args, resume=True, apply=True)

    def test_symlinks_and_case_collisions(self):
        (self.src / 'zz-link').symlink_to(self.dst)
        with self.assertRaises(ValueError):
            archive.inventory(self.src)
        (self.src / 'Sample').touch()
        with self.assertRaisesRegex(ValueError, 'Conflict'):
            archive.inventory(self.src)

    def test_unsafe_paths(self):
        for name in ['x/y', '..', 'x\\y', 'AUX.txt', 'x:', '', 'ab.', 'foo\nbar']:
            with self.subTest(name=name), self.assertRaises(ValueError):
                archive.component(name)
        with self.assertRaises(ValueError):
            archive.inventory(self.src / 'SeaDrive')

    def test_space_check(self):
        self.store.io.stat_volume = lambda _: SimpleNamespace(caller_available_size=1)
        with self.assertRaisesRegex(OSError, 'space'):
            self.store.archive(*self.args, apply=True)
        self.assertEqual(list(self.dst.iterdir()), [])

    def test_no_downgrade(self):
        for info in [dict(encrypted=False), dict(encrypted=True, dialect='0x210')]:
            with self.assertRaisesRegex(ValueError, 'Encrypted'):
                archive.run(['status'], self.store, info)


if __name__ == '__main__':
    unittest.main()
