"""Focused offline CLI regressions. All state lives under a disposable home."""

import csv
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


SCRIPTS = Path(__file__).resolve().parent


class KnowledgeBaseSafety(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.config = self.home / "config.json"
        self.root = self.home / "SynologyDrive" / "示例 库"

    def cli(self, script, *args, expected=0):
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", SCRIPTS / script, *args],
            cwd=self.home,
            env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                     CODEX_HOME=str(self.home / "codex"), MAINTAIN_KB_CONFIG=str(self.config)),
            capture_output=True, encoding="utf-8", check=False,
        )
        self.assertEqual(result.returncode, expected, result.stderr or result.stdout)
        return result.stdout

    def test_first_registration_does_not_select_a_default(self):
        self.root.mkdir(parents=True)
        self.cli("configure_kb.py", "set", "demo", self.root)
        before = self.config.read_bytes()
        self.assertIsNone(json.loads(before)["default"])
        missing = self.cli("configure_kb.py", "resolve", "--json", expected=3)
        self.assertEqual(json.loads(missing)["reason"], "no-default-knowledge-base")
        named = self.cli("configure_kb.py", "resolve", "--name", "demo", "--json")
        self.assertEqual(json.loads(named)["path"], str(self.root))
        self.assertEqual(before, self.config.read_bytes())

    def test_default_changes_require_explicit_selection(self):
        self.root.mkdir(parents=True)
        other = self.home / "other"
        other.mkdir()
        self.cli("configure_kb.py", "set", "first", self.root, "--default")
        self.cli("configure_kb.py", "set", "second", other)
        before = self.config.read_bytes()
        self.cli("configure_kb.py", "set", "first", other, expected=2)
        self.cli("configure_kb.py", "resolve", "--name", "", expected=2)
        self.assertEqual(before, self.config.read_bytes())
        self.assertEqual(self.cli("configure_kb.py", "resolve").strip(), str(self.root))
        self.cli("configure_kb.py", "default", "second")
        self.assertEqual(self.cli("configure_kb.py", "resolve").strip(), str(other))
        self.cli("configure_kb.py", "set", "second", self.root, "--default")
        self.assertEqual(self.cli("configure_kb.py", "resolve").strip(), str(self.root))

    def test_initialization_and_navigation_without_agent_instructions(self):
        self.assertNotIn("AGENTS.md", self.cli("init_kb.py", self.root, "--dry-run"))
        self.assertIn("[created] AGENTS.md", self.cli("init_kb.py", self.root, "--with-agents", "--dry-run"))
        self.assertFalse(self.root.exists())
        self.cli("init_kb.py", self.root)
        self.assertFalse((self.root / "AGENTS.md").exists())
        readme = (self.root / "README.md").read_text(encoding="utf-8")
        for target in re.findall(r"\]\(([^)]+)\)", readme):
            self.assertTrue((self.root / target).exists(), target)
        report = json.loads(self.cli("audit_kb.py", self.root, "--json"))
        self.assertEqual(report["issues"], [])
        self.assertFalse(self.config.exists())

    def test_initialization_does_not_create_files_through_dangling_links(self):
        (self.root / "catalog").mkdir(parents=True)
        try:
            (self.root / "README.md").symlink_to("AGENTS.md")
            (self.root / "catalog/entities.csv").symlink_to("../unexpected.csv")
        except OSError as exc:
            self.skipTest(f"Cannot create file symlinks: {exc}")
        plan = self.cli("init_kb.py", self.root)
        self.assertIn("[skipped] README.md", plan)
        self.assertIn("[skipped] catalog/entities.csv", plan)
        self.assertFalse((self.root / "AGENTS.md").exists())
        self.assertFalse((self.root / "unexpected.csv").exists())

    def test_audit_detects_duplicate_entities_and_broken_relations(self):
        self.cli("init_kb.py", self.root)
        entity = self.root / "domains/equipment/EQ-0001"
        entity.mkdir()
        (entity / "README.md").write_text("---\nid: EQ-0001\n---\n", encoding="utf-8")
        with (self.root / "catalog/entities.csv").open("a", encoding="utf-8", newline="") as handle:
            row = ["EQ-0001", "equipment", "", "demo", "available", "domains/equipment/EQ-0001", "", "", "", ""]
            csv.writer(handle).writerows([row, row])
        with (self.root / "catalog/relations.csv").open("a", encoding="utf-8", newline="") as handle:
            csv.writer(handle).writerow(["EQ-0001", "uses", "EQ-0002", "", "", "", "", ""])
        report = json.loads(self.cli("audit_kb.py", self.root, "--json", expected=1))
        self.assertEqual({issue["code"] for issue in report["issues"]},
                         {"duplicate-id", "missing-relation-endpoint"})

    def test_restricted_scan_roots(self):
        restricted = self.home / "SeaDrive" / "demo"
        restricted.mkdir(parents=True)
        for root in (restricted, self.home):
            report = json.loads(self.cli("audit_kb.py", root, "--json", expected=1))
            self.assertEqual([issue["code"] for issue in report["issues"]], ["restricted-scan"])

    def test_scan_roots_respect_symlink_targets(self):
        self.cli("init_kb.py", self.root)
        other = self.home / "other"
        other.mkdir()
        restricted = self.home / "SeaDrive"
        restricted.mkdir()
        alias = self.home / "alias"
        try:
            alias.symlink_to(self.root, target_is_directory=True)
            (other / "knowledge").symlink_to(restricted, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"Cannot create directory symlinks: {exc}")
        self.assertEqual(json.loads(self.cli("audit_kb.py", alias, "--json"))["issues"], [])
        report = json.loads(self.cli("audit_kb.py", other, "--json", expected=1))
        self.assertEqual([issue["code"] for issue in report["issues"]], ["restricted-scan"])


if __name__ == "__main__":
    unittest.main()
