"""Run with python -B -m unittest discover -s scripts -p test_inventory.py."""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import mock_open, patch

import inventory


class InventoryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        home_env = patch.dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        home_env.start()
        self.addCleanup(home_env.stop)
        self.project = self.home / "SynologyDrive" / "project"
        self.project.mkdir(parents=True)
        (self.project / "input.txt").write_text("test", encoding="utf-8")
        self.out = self.home / "reports"

    def preview(self, *args, root=None):
        argv = ["inventory.py", "--root", str(root or self.project), "--dry-run", *map(str, args)]
        output = io.StringIO()
        with patch.object(sys, "argv", argv), redirect_stdout(output), \
                patch("subprocess.Popen", side_effect=AssertionError("unexpected Git call")):
            self.assertEqual(inventory.main(), 0)
        return output.getvalue()

    def test_stdout_only_with_git_and_protected_stores(self):
        for name in (".git", "work/.venv", "work/sample.zarr", "dataset-1"):
            folder = self.project / name
            folder.mkdir(parents=True)
            (folder / "protected").touch()
        before = {p: p.stat().st_mtime_ns for p in self.home.rglob("*")}
        output = self.preview()
        self.assertIn("# Research Folder Organizer Inventory", output)
        self.assertIn("unknown generated-tool outputs", output)
        data = json.loads(self.preview("--format", "json"))
        self.assertFalse(data["git"]["checked"])
        self.assertEqual(data["scan"]["totals"]["files"], 1)
        self.assertEqual(data["scan"]["totals"]["bytes"], 4)
        self.assertEqual(len(data["scan"]["skipped"]), 4)
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.home.rglob("*")})

    def test_export_selected_formats_and_preflight_all_targets(self):
        self.preview("--out", self.out, "--format", "md")
        self.assertEqual({p.name for p in self.out.iterdir()}, {"inventory_report.md", "proposed_batches.md"})
        contents = {p: p.read_bytes() for p in self.out.iterdir()}
        with self.assertRaisesRegex(SystemExit, "overwrite"):
            self.preview("--out", self.out)
        self.assertEqual(contents, {p: p.read_bytes() for p in self.out.iterdir()})
        self.preview("--out", self.out, "--format", "json")
        data = json.loads((self.out / "inventory.json").read_text(encoding="utf-8"))
        self.assertEqual(data["scan"]["extension_counts"], {".txt": 1})

    def test_missing_root_creates_nothing(self):
        with self.assertRaisesRegex(SystemExit, "not a directory"):
            self.preview("--out", self.out, root=self.home / "missing")
        self.assertFalse(self.out.exists())

    def test_exclusive_create_survives_stale_preflight(self):
        self.out.mkdir()
        report = self.out / "inventory.json"
        report.write_bytes(b"original")
        with patch("os.path.lexists", return_value=False), self.assertRaises(SystemExit):
            self.preview("--out", self.out, "--format", "json")
        self.assertEqual(report.read_bytes(), b"original")

    def test_read_failure_stops_before_export(self):
        (self.project / "README.md").touch()
        with patch.object(inventory, "safe_read", side_effect=OSError("I/O error")) as read:
            with self.assertRaisesRegex(SystemExit, "I/O error"):
                self.preview("--out", self.out)
            read.assert_called_once()
        self.assertFalse(self.out.exists())

    @unittest.skipUnless(os.name == "posix", "uses local symlinks")
    def test_seadrive_and_chained_aliases_cannot_be_roots_or_destinations(self):
        sea = self.home / "SeaDrive"
        sea.mkdir()
        alias = self.home / "external"
        alias.symlink_to("SeaDrive")
        second = self.home / "second"
        second.symlink_to(alias)
        for path in (sea, alias, second / "nested"):
            with self.assertRaisesRegex(SystemExit, "SeaDrive"):
                self.preview(root=path)
            with self.assertRaisesRegex(SystemExit, "SeaDrive"):
                self.preview("--out", path)
        self.assertEqual(list(sea.iterdir()), [])

    @unittest.skipUnless(os.name == "posix", "uses local symlinks")
    def test_synology_alias_and_nested_links(self):
        alias = self.home / "Personal_Sync"
        alias.symlink_to(self.project)
        sea = self.home / "SeaDrive"
        sea.mkdir()
        (sea / "private").write_text("hidden", encoding="utf-8")
        task = self.project / "10_tasks" / "T001"
        task.mkdir(parents=True)
        for path in (self.project / "data", task / "runs", task.parent / "T002"):
            path.symlink_to(sea)
        for path in (self.project / "README.md", task / "README.md"):
            path.symlink_to(sea / "private")
        with patch.object(inventory, "safe_read", side_effect=AssertionError("followed a link")):
            data = json.loads(self.preview("--format", "json", root=alias))
        scan = data["scan"]
        self.assertEqual(scan["totals"]["files"], 1)
        self.assertEqual(len(scan["skipped"]), 5)
        self.assertEqual(len(scan["task_readme_audit"]), 1)
        self.assertEqual(scan["task_readme_audit"][0]["runs"], 0)
        self.out.mkdir()
        (self.out / "inventory.json").symlink_to(self.home / "missing")
        with self.assertRaisesRegex(SystemExit, "overwrite"):
            self.preview("--out", self.out)
        self.assertFalse((self.home / "missing").exists())

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux mountinfo")
    def test_mount_and_bind_alias_under_parent(self):
        mount = self.project / "network"
        alias = self.project / "work" / "alias"
        for path in (mount, alias):
            path.mkdir(parents=True)
            (path / "private").touch()
        mounts = (f"11 1 0:42 / {mount} rw - fuse.seadrive seadrive rw\n"
                  f"12 1 0:42 /sub {alias} rw - fuse other rw\n")
        with patch("builtins.open", mock_open(read_data=mounts)):
            scan = json.loads(self.preview("--format", "json"))["scan"]
            self.assertCountEqual(scan["skipped"], ["network", "work/alias"])
            self.assertEqual(scan["totals"]["files"], 1)
            with self.assertRaisesRegex(SystemExit, "SeaDrive"):
                self.preview(root=alias)


if __name__ == "__main__":
    unittest.main()
