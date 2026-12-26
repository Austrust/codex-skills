"""Linux client for a preauthenticated, encrypted SMB 3 session."""
import argparse
import datetime as dt
import errno
import hashlib
import json
import ntpath
import os
from pathlib import Path
import re
import stat
import unicodedata

from transfer import copy_verified


def component(name):
    if (not name or name[-1] in ' .' or re.search(r'[<>:"/\\|?*\x00-\x1f`]', name)
            or re.match(r'^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)', name, re.I)
            or len(name.encode()) > 240):
        raise ValueError(f'Unsafe or ambiguous file name: {name!r}')
    return name


def components(path):
    return [component(s) for s in path.split('/')]


def inventory(source):
    """Only accept explicit local directories, with no links or nested mounts."""
    source = Path(source)
    if not source.is_absolute() or source == Path('/') or '..' in source.parts:
        raise ValueError('Choose a specific absolute source directory')
    mounts = {}
    for line in Path('/proc/self/mountinfo').read_text().splitlines():
        mount, fs = line.split(' - ', 1)
        name = re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), mount.split()[4])
        mounts[Path(name)] = fs.split()[0]
    for path in (*reversed(source.parents), source):
        if path == Path('/dev') and Path('/dev/shm') in source.parents and mounts.get(Path('/dev/shm')) == 'tmpfs':
            continue
        if (path.name.casefold() in {'seadrive','synologydrive','drivemounts'} or
                mounts.get(path, 'ext4') not in {'ext4','btrfs','xfs','zfs','tmpfs','overlay','ext3'}
                or path.is_symlink()):
            raise ValueError('Use a local, non-synchronized source without links')
    if source in mounts or source == Path.home() or not source.is_dir():
        raise ValueError('Select a batch below a local filesystem root')
    rows = []

    def walk(folder):
        seen = set()
        for path in sorted(folder.iterdir()):
            name = unicodedata.normalize('NFC', component(path.name)).casefold()
            if name in seen or path in mounts or name in {'.git','seadrive','synologydrive','drivemounts'}:
                raise ValueError(f'Conflict, mount or reserved directory: {path}')
            seen.add(name)
            meta = path.lstat()
            if stat.S_ISDIR(meta.st_mode):
                walk(path)
            elif stat.S_ISREG(meta.st_mode):
                rows.append(dict(path=path.relative_to(source).as_posix(), size=meta.st_size,
                                 mtime_ns=meta.st_mtime_ns, ctime_ns=meta.st_ctime_ns))
            else:
                raise ValueError(f'Link or special file: {path}')
    walk(source)
    if not rows:
        raise ValueError('No regular files to archive')
    return rows


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'))+'\n').encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Store:
    def __init__(self, smb, root, area):
        self.io = smb
        self.root = root
        self.area = component(area)

    def path(self, *names):
        return ntpath.join(self.root, *(component(x) for x in names))

    def exists(self, path, directory):
        try:
            info = self.io.lstat(path)
        except OSError as exc:
            if exc.errno == errno.ENOENT:
                return False
            raise
        check = stat.S_ISDIR if directory else stat.S_ISREG
        if not check(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('Unexpected target type or reparse point')
        return True

    def ensure(self, parts, create=False):
        for end in range(1, len(parts)+1):
            path = self.path(*parts[:end])
            if not self.exists(path, True):
                if not create:
                    return False
                self.io.mkdir(path)
        return True

    def read(self, path, limit=64*1024*1024):
        if not self.exists(path, False):
            raise FileNotFoundError(path)
        with self.io.open_file(path, 'rb') as f:
            data = f.read(limit+1)
        if len(data) > limit:
            raise ValueError('Metadata size limit exceeded')
        return data

    def metadata(self, path, data):
        if not self.exists(path, False):
            with self.io.open_file(path, 'xb') as f:
                if f.write(data) != len(data):
                    raise OSError('Short metadata write')
        if self.read(path, len(data)) != data:
            raise ValueError('Metadata conflict')

    def check_tree(self, parts, rows):
        tree = {(): set()}
        for row in rows:
            names = tuple(components(row['path']))
            for i, name in enumerate(names):
                tree.setdefault(names[:i], set()).add(name)
        for folder, expected in tree.items():
            path = self.path(*parts, 'data', *folder)
            if not self.exists(path, True) or set(self.io.listdir(path)) != expected:
                raise ValueError('Unexpected or missing data entries')

    def archive(self, source, project, batch, apply=False, resume=False):
        source = Path(source)
        rows = inventory(source)
        prefix = [self.area, component(project)]
        final = prefix + [component(batch)]
        if batch.startswith('.') or project.startswith('.'):
            raise ValueError('Hidden project or batch')
        stage = prefix + [component('.partial-'+batch)]
        if self.ensure(final):
            raise FileExistsError('Batch exists. Verify it or select a new batch.')
        exists = self.ensure(stage)
        if resume != exists:
            raise ValueError('Resume requires an existing matching partial batch')
        plan = encode(dict(source=str(source), destination='/'.join(final), files=rows))
        if len(plan) + 100*len(rows) > 63*1024**2:
            raise ValueError('Split large manifests into smaller batches')
        if resume and self.read(self.path(*stage, 'plan.json')) != plan:
            raise ValueError('Source or destination changed since the interrupted upload')
        total = sum(r['size'] for r in rows)
        free = self.io.stat_volume(self.root).caller_available_size
        existing = 0
        if resume:
            for row in rows:
                parts = stage + ['data'] + components(row['path'])
                path = self.path(*parts)
                if self.ensure(parts[:-1]) and self.exists(path, False):
                    size = self.io.lstat(path).st_size
                    if size > row['size']:
                        raise ValueError('Oversized partial file')
                    existing += size
        summary = dict(destination='/'.join(final), files=len(rows), bytes=total,
                       available=free, existing_bytes=existing, plan_sha256=digest(plan))
        if free < total-existing+2*len(plan)+100*len(rows)+1048576:
            raise OSError('Insufficient space')
        if not apply:
            return dict(summary, state='preview')
        if not resume:
            self.ensure(prefix, True)
            self.io.mkdir(self.path(*stage))
            self.metadata(self.path(*stage,'plan.json'), plan)
        manifest = []
        # Hold a share-exclusive SMB handle so competing writers cannot resume this batch.
        with self.io.open_file(self.path(*stage, 'plan.json'), 'rb', share_access=None) as lock:
            if lock.read(len(plan)+1) != plan:
                raise ValueError('Plan changed')
            for row in rows:
                parts = stage + ['data'] + components(row['path'])
                self.ensure(parts[:-1], True)
                target = self.path(*parts)
                mode = 'r+b' if resume and self.exists(target, False) else 'x+b'
                with open(source/row['path'], 'rb', opener=no_follow) as src, self.io.open_file(target, mode) as dst:
                    checksum, _ = copy_verified(src, dst, row['size'])
                manifest.append(dict(row, sha256=checksum))
            if rows != inventory(source):
                raise ValueError('Source changed during archive')
            self.check_tree(stage, rows)
            data = encode(manifest)
            self.metadata(self.path(*stage, 'manifest.json'), data)
            receipt = dict(destination='/'.join(final), files=len(rows), bytes=total,
                           state='verified', plan_sha256=digest(plan), manifest_sha256=digest(data))
            receipt_path = self.path(*stage,'receipt.json')
            if self.exists(receipt_path, False):
                receipt['verified_at'] = json.loads(self.read(receipt_path, 8192))['verified_at']
            else:
                receipt['verified_at'] = dt.datetime.now(dt.timezone.utc).isoformat()
            self.metadata(receipt_path, encode(receipt))
            if set(self.io.listdir(self.path(*stage))) != {'plan.json','manifest.json','receipt.json','data'}:
                raise ValueError('Unexpected staging entries')
        self.io.rename(self.path(*stage), self.path(*final))
        if self.read(self.path(*final,'receipt.json'),8192) != encode(receipt):
            raise ValueError('Final receipt mismatch')
        return receipt

    def verify(self, project, batch):
        parts = [self.area, component(project), component(batch)]
        if project.startswith('.') or batch.startswith('.') or not self.ensure(parts):
            raise ValueError('Select a committed batch')
        receipt = json.loads(self.read(self.path(*parts,'receipt.json'),8192))
        data = self.read(self.path(*parts,'manifest.json'))
        plan = self.read(self.path(*parts,'plan.json'))
        rows = json.loads(data)
        if (receipt['state'] != 'verified' or receipt['destination'] != '/'.join(parts)
                or digest(data) != receipt['manifest_sha256'] or digest(plan) != receipt['plan_sha256']
                or not rows or len(rows) != receipt['files'] or sum(r['size'] for r in rows) != receipt['bytes']
                or len(set(r['path'] for r in rows)) != len(rows)):
            raise ValueError('Invalid receipt or inventory')
        self.check_tree(parts, rows)
        for row in rows:
            target = self.path(*parts, 'data', *components(row['path']))
            if not self.exists(target, False) or self.io.lstat(target).st_size != row['size']:
                raise ValueError('Missing file or size mismatch')
            with self.io.open_file(target, 'rb') as f:
                if hashlib.file_digest(f,'sha256').hexdigest() != row['sha256']:
                    raise ValueError('SHA-256 mismatch')
        return receipt


def no_follow(path, flags):
    parts = Path(path).parts
    directory = os.open('/', os.O_DIRECTORY)
    try:
        for part in parts[1:-1]:
            child = os.open(part, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
        return os.open(parts[-1], flags | os.O_NOFOLLOW, dir_fd=directory)
    finally:
        os.close(directory)


def run(args, store, info):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('status')
    ls = commands.add_parser('list')
    ls.add_argument('path', nargs='?', default='')
    for verb in ('plan','archive','verify'):
        cmd = commands.add_parser(verb)
        cmd.add_argument('project')
        cmd.add_argument('batch')
        if verb != 'verify':
            cmd.add_argument('source')
            cmd.add_argument('--resume',action='store_true')
        if verb == 'archive':
            cmd.add_argument('--apply',action='store_true',required=True)
    a = parser.parse_args(args)
    if not info.get('encrypted') or int(info['dialect'],16) < 0x300:
        raise ValueError('Encrypted SMB 3 required')
    if a.command == 'status':
        volume = store.io.stat_volume(store.root)
        return dict(info, total=volume.total_size, available=volume.caller_available_size)
    if a.command == 'list':
        names = components(a.path) if a.path else []
        if not store.ensure(names):
            raise FileNotFoundError(a.path)
        entries = []
        with store.io.scandir(store.path(*names)) as it:
            for entry in it:
                if len(entries) == 100:
                    return dict(entries=entries, truncated=True)
                entries.append(entry.name)
        return dict(entries=entries, truncated=False)
    if a.command == 'verify':
        return store.verify(a.project,a.batch)
    return store.archive(a.source,a.project,a.batch, a.command=='archive', a.resume)
