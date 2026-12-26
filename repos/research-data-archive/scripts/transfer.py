"""Resume an archive file using caller-owned, seekable binary streams."""

import hashlib
import io
import os
from typing import BinaryIO, Iterator, Optional, Tuple


def _source_stamp(source: BinaryIO) -> Optional[Tuple[int, int, int]]:
    # Real local files also expose in-place changes that leave the size intact.
    try:
        fd = source.fileno()
    except (AttributeError, io.UnsupportedOperation):
        return None
    stat = os.fstat(fd)
    return stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _blocks(stream: BinaryIO, length: int, chunk_size: int, role: str) -> Iterator[bytes]:
    while length:
        requested = min(length, chunk_size)
        block = stream.read(requested)
        if not block or len(block) > requested:
            raise OSError(f"{role} returned an invalid read or ended early")
        length -= len(block)
        yield block


def copy_verified(
    source: BinaryIO, target: BinaryIO, size: int, chunk_size: int = 1024 * 1024
) -> Tuple[str, int]:
    """Return (SHA-256 hex digest, original target length) after full readback.

    Supply a stable source and an exclusively held x+b or r+b destination.
    A failed transfer leaves any partial file for inspection or a verified retry.
    The caller owns both handles, any locking, and final publication.
    """
    if type(size) is not int or size < 0:
        raise ValueError("size must be a nonnegative integer")
    if type(chunk_size) is not int or chunk_size <= 0:
        raise ValueError("chunk_size must be a positive integer")
    if source is target:
        raise ValueError("source and target must be distinct streams")

    stamp = _source_stamp(source)
    if source.seek(0, os.SEEK_END) != size:
        raise OSError("source size differs from expected size")
    resumed = target.seek(0, os.SEEK_END)
    if not 0 <= resumed <= size:
        raise OSError("target length conflicts with expected size")

    source.seek(0)
    target.seek(0)
    expected = hashlib.sha256()
    for block in _blocks(source, resumed, chunk_size, "source"):
        offset = 0
        for part in _blocks(target, len(block), chunk_size, "target prefix"):
            if part != block[offset:offset + len(part)]:
                raise OSError("target prefix conflicts with source")
            offset += len(part)
        expected.update(block)

    # Never write into the verified prefix, even if the destination grew or shrank.
    if target.seek(0, os.SEEK_END) != resumed:
        raise OSError("target length changed during prefix verification")
    for block in _blocks(source, size - resumed, chunk_size, "source"):
        pending = memoryview(block)
        while pending:
            written = target.write(pending)
            if type(written) is not int or not 0 < written <= len(pending):
                raise OSError("target write made no progress or reported an invalid count")
            pending = pending[written:]
        expected.update(block)

    target.flush()
    target.seek(0)
    observed = hashlib.sha256()
    for block in _blocks(target, size, chunk_size, "target readback"):
        observed.update(block)
    if target.read(1) != b"" or target.seek(0, os.SEEK_END) != size:
        raise OSError("target length changed during transfer")
    if source.seek(0, os.SEEK_END) != size or _source_stamp(source) != stamp:
        raise OSError("source changed during transfer")
    if observed.digest() != expected.digest():
        raise OSError("target SHA-256 readback mismatch")
    return expected.hexdigest(), resumed
