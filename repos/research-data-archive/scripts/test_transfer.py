"""Offline tests for prefix validation, interruption and full readback."""

import hashlib
import io
import os
import tempfile
import unittest
from unittest.mock import patch

from transfer import copy_verified


DATA = bytes(range(251)) * 3
SHA = hashlib.sha256(DATA).hexdigest()


class Fragmented(io.BytesIO):
    def read(self, n=-1):
        if not 0 < n <= 37:
            raise AssertionError(f"unexpected request size {n}")
        return super().read(min(7, n))

    def write(self, block):
        if self.tell() != len(self.getvalue()):
            raise AssertionError("write into existing data")
        return super().write(block[:3])


class TransferTests(unittest.TestCase):
    def test_empty_new_partial_and_complete(self):
        for n in (0, 1, 36, 37, 38, len(DATA) - 1, len(DATA)):
            with self.subTest(resumed=n):
                source, target = io.BytesIO(DATA), Fragmented(DATA[:n])
                source.seek(12)
                target.seek(n // 2)
                result = copy_verified(source, target, len(DATA), 37)
                self.assertEqual(result, (SHA, n))
                self.assertEqual(target.getvalue(), DATA)
                self.assertEqual(source.getvalue(), DATA)

    def test_zero_bytes(self):
        self.assertEqual(copy_verified(io.BytesIO(), io.BytesIO(), 0),
                         (hashlib.sha256(b"").hexdigest(), 0))

    def test_local_file_and_buffered_random(self):
        with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as target:
            source.write(DATA)
            source.flush()
            target.write(DATA[:51])
            self.assertEqual(copy_verified(source, target, len(DATA)), (SHA, 51))
            for stream in (source, target):
                stream.seek(0)
                self.assertEqual(stream.read(), DATA)

    def test_conflicting_targets_are_unchanged(self):
        for original in (b"X", DATA[:72] + b"X", DATA[:-1] + b"X", DATA + b"!"):
            target = io.BytesIO(original)
            with self.subTest(size=len(original)), self.assertRaises(OSError):
                copy_verified(io.BytesIO(DATA), target, len(DATA), 37)
            self.assertEqual(target.getvalue(), original)

    def test_source_size_preflight(self):
        for size in (0, len(DATA) - 1, len(DATA) + 1):
            target = io.BytesIO(DATA[:3])
            with self.assertRaises(OSError):
                copy_verified(io.BytesIO(DATA), target, size)
            self.assertEqual(target.getvalue(), DATA[:3])

    def test_invalid_arguments(self):
        for size, chunk in ((-1, 1), (False, 1), (0, 0), (0, -1), (0, 1.5), (0, True)):
            with self.assertRaises(ValueError):
                copy_verified(io.BytesIO(), io.BytesIO(), size, chunk)
        stream = io.BytesIO()
        with self.assertRaises(ValueError):
            copy_verified(stream, stream, 0)

    def test_interruption_then_resume(self):
        source, target = io.BytesIO(DATA), io.BytesIO(DATA[:8])
        write = target.write

        def interrupt(block):
            write(block[:11])
            raise ConnectionError("connection lost")

        with patch.object(target, "write", interrupt), self.assertRaises(ConnectionError):
            copy_verified(source, target, len(DATA))
        self.assertEqual(target.getvalue(), DATA[:19])
        self.assertEqual(copy_verified(source, target, len(DATA)), (SHA, 19))

    def test_invalid_write_counts(self):
        for count in (0, -1, None, True, 5):
            target = io.BytesIO(DATA[:10])
            with patch.object(target, "write", return_value=count), self.assertRaises(OSError):
                copy_verified(io.BytesIO(DATA), target, len(DATA), 4)
            self.assertEqual(target.getvalue(), DATA[:10])

    def test_short_source_reads(self):
        source = Fragmented(DATA)
        self.assertEqual(copy_verified(source, io.BytesIO(DATA[:26]), len(DATA), 37), (SHA, 26))

    def test_premature_eof(self):
        for stream in ("source", "target"):
            source, target = io.BytesIO(DATA), io.BytesIO(DATA[:8])
            broken = source if stream == "source" else target
            with patch.object(broken, "read", return_value=b""), self.assertRaises(OSError):
                copy_verified(source, target, len(DATA))
            self.assertEqual(target.getvalue(), DATA[:8])

    def test_growing_prefix_is_never_overwritten(self):
        target = io.BytesIO(DATA[:8])
        read = target.read

        def append_during_check(n):
            block = read(n)
            target.write(b"other upload")
            return block

        with patch.object(target, "read", append_during_check), self.assertRaises(OSError):
            copy_verified(io.BytesIO(DATA), target, len(DATA))
        self.assertEqual(target.getvalue(), DATA[:8] + b"other upload")

    def test_flush_failure_propagates(self):
        target = io.BytesIO()
        with patch.object(target, "flush", side_effect=OSError("flush failed")):
            with self.assertRaisesRegex(OSError, "flush failed"):
                copy_verified(io.BytesIO(DATA), target, len(DATA))
        self.assertFalse(target.closed)

    def test_readback_detects_corruption_truncation_and_growth(self):
        for change in ("prefix", "suffix", "short", "long"):
            target = io.BytesIO(DATA[:21])

            def corrupt():
                if change == "short":
                    target.truncate(22)
                else:
                    target.seek({"prefix": 0, "suffix": len(DATA) - 1, "long": len(DATA)}[change])
                    target.write(b"!")

            with self.subTest(change=change), patch.object(target, "flush", corrupt):
                with self.assertRaises(OSError):
                    copy_verified(io.BytesIO(DATA), target, len(DATA), 37)

    def test_source_size_change_during_readback(self):
        source = io.BytesIO(DATA)
        target = io.BytesIO()
        with patch.object(target, "flush", lambda: source.write(b"new")):
            with self.assertRaisesRegex(OSError, "source changed"):
                copy_verified(source, target, len(DATA))

    def test_same_size_local_source_change(self):
        with tempfile.TemporaryFile() as source:
            source.write(DATA)
            source.flush()
            target = io.BytesIO()

            def touch():
                stamp = os.fstat(source.fileno()).st_mtime_ns
                os.utime(source.fileno(), ns=(stamp, stamp + 10_000_000_000))

            if os.utime not in os.supports_fd:
                self.skipTest("file descriptor timestamps unsupported")
            with patch.object(target, "flush", touch), self.assertRaisesRegex(OSError, "source changed"):
                copy_verified(source, target, len(DATA))


if __name__ == "__main__":
    unittest.main()
