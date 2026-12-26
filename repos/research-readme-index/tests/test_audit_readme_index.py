"""Tests for the README navigation audit script.

Run from the skill directory:
    python -m unittest discover -s tests -p "test_*.py"
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "audit_readme_index.py"


def run_audit(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--project-root", str(cwd), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )


def write(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def snapshot(root: Path) -> set[str]:
    return {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file()
    }


class AuditTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="readme-index-"))
        probe = self.root / ".write-probe"
        try:
            probe.write_text("x", encoding="utf-8")
            probe.unlink()
        except OSError as error:  # e.g. a read-only sandbox
            self.skipTest(f"temporary directory is not writable here: {error}")

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def test_chinese_space_and_url_encoded_links_are_valid(self) -> None:
        write(self.root, "README.md", "\n".join([
            "# Project",
            "",
            "- [raw space](tasks/我的 试验/REPORT.md)",
            "- [angle space](<tasks/你好 world/REPORT.md>)",
            "- [encoded](tasks/%E4%BD%A0%E5%A5%BD/REPORT.md)",
            "- [encoded space](tasks/my%20run/REPORT.md)",
            "",
        ]))
        for relative in ("tasks/我的 试验", "tasks/你好 world", "tasks/你好", "tasks/my run"):
            write(self.root, f"{relative}/REPORT.md", "# Run\n\nNo links.\n")

        result = run_audit(self.root, "--check", "--paths", "README.md")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("stale_link", result.stdout)
        self.assertNotIn("missing_parent_link", result.stdout)

    def test_baseline2_text_does_not_satisfy_baseline_child(self) -> None:
        write(self.root, "README.md", "- [Task](task/)\n")
        write(self.root, "task/README.md", "- [baseline2](runs/baseline2/)\n")
        write(self.root, "task/runs/baseline/REPORT.md", "# baseline\n")
        write(self.root, "task/runs/baseline2/REPORT.md", "# baseline2\n")

        result = run_audit(self.root, "--check", "--full")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("missing_parent_link", result.stdout)
        self.assertIn("child=task/runs/baseline", result.stdout)
        self.assertNotIn("child=task/runs/baseline2", result.stdout)

    def test_report_md_links_are_checked_and_report_is_entry(self) -> None:
        write(self.root, "README.md", "- [Task](task/)\n")
        write(self.root, "task/README.md", "- [Run](runs/baseline/REPORT.md)\n")
        write(self.root, "task/runs/baseline/REPORT.md",
              "# baseline\n\n- [missing](missing.md)\n")

        result = run_audit(self.root, "--check", "--full")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("stale_link", result.stdout)
        self.assertIn("task/runs/baseline/REPORT.md", result.stdout)

    def test_all_entries_checked_once_but_only_readme_owns_navigation(self) -> None:
        write(self.root, "README.md", "[report](REPORT.md) [project](PROJECT.md)")
        write(self.root, "REPORT.md", "[data](absent.csv) [child](child/) [source](README.md)")
        write(self.root, "PROJECT.md", "[figure](absent.png)")
        write(self.root, "child/README.md", "# Child")
        result = run_audit(self.root, "--full", "--check", "--max-entry-links", "2", "--json")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["entry_files"], ["PROJECT.md", "README.md", "REPORT.md", "child/README.md"])
        self.assertEqual(data["link_metrics"], {"valid": 4, "stale": 2})
        self.assertCountEqual([(gap["type"], gap["readme"]) for gap in data["gaps"]], [
            ("stale_link", "REPORT.md"), ("stale_link", "PROJECT.md"), ("missing_parent_link", "README.md"),
        ])

    def test_partial_audit_does_not_follow_unrelated_links(self) -> None:
        write(self.root, "README.md", "[a](a/) [b](b/)")
        write(self.root, "a/README.md", "[b](../b/)")
        write(self.root, "a/REPORT.md", "[bad](missing.md)")
        write(self.root, "b/PROJECT.md", "[unrelated](missing.md)")
        result = run_audit(self.root, "--paths", "a/README.md", "--check", "--json")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["entry_files"], ["README.md", "a/README.md", "a/REPORT.md"])
        self.assertEqual([gap["readme"] for gap in data["gaps"]], ["a/REPORT.md"])

    def test_mtime_finds_only_changed_secondary_entry_and_skips_inbox(self) -> None:
        old = write(self.root, "README.md", "[report](REPORT.md)")
        os.utime(old, (1, 1))
        write(self.root, "REPORT.md", "[bad](missing.md)")
        write(self.root, "inbox/README.md", "[bad](ignore.md)")
        result = run_audit(self.root, "--mtime-hours", "1", "--kb-root", ".", "--check", "--json")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["input_paths"], ["REPORT.md"])
        self.assertEqual(data["entry_files"], ["README.md", "REPORT.md"])
        self.assertEqual(data["gaps"][0]["readme"], "REPORT.md")

    def test_custom_entries_are_deduplicated_and_confined_to_directory(self) -> None:
        write(self.root, "README.md", "[not selected](missing.md)")
        write(self.root, "Index.md", "[notes](Notes.md)")
        write(self.root, "Notes.md", "[bad](missing.md)")
        result = run_audit(self.root, "--full", "--entry-file", "Index.md", "--entry-file", "Notes.md",
                           "--entry-file", "Notes.md", "--json", "--check")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["entry_files"], ["Index.md", "Notes.md"])
        self.assertEqual(data["link_metrics"], {"valid": 1, "stale": 1})
        rejected = run_audit(self.root, "--full", "--entry-file", "../Index.md")
        self.assertEqual(rejected.returncode, 2)

    def test_run_container_is_transparent_only_for_configured_direct_runs(self) -> None:
        write(self.root, "README.md", "[run](trials/r1/REPORT.md)")
        write(self.root, "trials/r1/REPORT.md", "# Run")
        write(self.root, "trials/r1/extra/README.md", "[unrelated](missing.md)")
        args = ("--paths", "trials", "--strict-index", "--strict", "--check", "--json")
        result = run_audit(self.root, *args, "--run-dir-name", "trials")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["entry_files"], ["README.md", "trials/r1/REPORT.md"])
        default = run_audit(self.root, *args)
        self.assertEqual(default.returncode, 1, default.stdout + default.stderr)
        self.assertIn("cross_level_entry", default.stdout)
        write(self.root, "trials/r2/REPORT.md", "# Another run")
        missing = run_audit(self.root, *args, "--run-dir-name", "trials")
        self.assertEqual(missing.returncode, 1, missing.stdout + missing.stderr)
        self.assertEqual(json.loads(missing.stdout)["gaps"][0]["child"], "trials/r2")

    def test_seadrive_and_aliases_are_skipped_but_synology_is_searchable(self) -> None:
        write(self.root, "README.md", "[sync](SynologyDrive/) [network](SeaDrive/) [alias](indirect/)")
        write(self.root, "SynologyDrive/README.md", "[bad](missing.md)")
        write(self.root, "SeaDrive/README.md", "[skipped](missing.md)")
        try:
            (self.root / "indirect").symlink_to(self.root / "SeaDrive", target_is_directory=True)
            (self.root / "sync").symlink_to(self.root / "SynologyDrive", target_is_directory=True)
            (self.root / "PROJECT.md").symlink_to(self.root / "SeaDrive/README.md")
        except OSError as error:
            self.skipTest(f"No symlink support: {error}")
        result = run_audit(self.root, "--full", "--check", "--json")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["entry_files"], ["README.md", "SynologyDrive/README.md"])
        self.assertEqual(data["link_metrics"]["unchecked:SeaDrive"], 2)
        self.assertEqual(run_audit(self.root, "--paths", "indirect/README.md").returncode, 2)
        self.assertEqual(run_audit(self.root, "--project-root", "indirect", "--full").returncode, 2)
        self.assertEqual(run_audit(self.root, "--full", "--out", "indirect/out").returncode, 2)
        self.assertFalse((self.root / "SeaDrive/out").exists())
        allowed = run_audit(self.root, "--project-root", "sync", "--full", "--check")
        self.assertEqual(allowed.returncode, 1, allowed.stdout + allowed.stderr)
        self.assertIn("stale_link", allowed.stdout)

    @unittest.skipUnless(shutil.which("git"), "Git is optional")
    def test_default_git_scope_stays_local_and_writes_nothing(self) -> None:
        subprocess.run(["git", "init", "--quiet"], cwd=self.root, check=True)
        write(self.root, "PROJECT.md", "[outside](other.md)")
        write(self.root, "docs/README.md", "[report](REPORT.md)")
        write(self.root, "docs/REPORT.md", "[broken](data.csv)")
        before = {path: path.stat().st_mtime_ns for path in self.root.rglob("*")}
        result = run_audit(self.root / "docs", "--check", "--json")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["mode"], "git")
        self.assertEqual(data["entry_files"], ["README.md", "REPORT.md"])
        self.assertEqual([gap["target"] for gap in data["gaps"]], ["data.csv"])
        self.assertEqual({path: path.stat().st_mtime_ns for path in self.root.rglob("*")}, before)

    def test_non_git_without_scope_reports_cannot_determine(self) -> None:
        write(self.root, "README.md", "# Project\n")

        result = run_audit(self.root, "--check")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("Cannot determine scan scope", result.stderr)

        with_paths = run_audit(self.root, "--check", "--paths", "README.md")
        self.assertEqual(with_paths.returncode, 0, with_paths.stdout + with_paths.stderr)

    def test_check_exit_codes_for_clean_and_gap(self) -> None:
        write(self.root, "README.md", "- [Task](task/)\n")
        write(self.root, "task/README.md", "- [Run](runs/baseline/REPORT.md)\n")
        write(self.root, "task/runs/baseline/REPORT.md", "# baseline\n")

        clean = run_audit(self.root, "--check", "--full")
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)

        write(self.root, "task/README.md", "No navigation rows.\n")
        broken = run_audit(self.root, "--check", "--full")
        self.assertEqual(broken.returncode, 1, broken.stdout + broken.stderr)
        self.assertIn("missing_parent_link", broken.stdout)

    def test_strict_upgrades_warnings_only_with_flag(self) -> None:
        write(self.root, "README.md", "- [Task](task/)\n- [Outside](../nowhere.md)\n")
        write(self.root, "task/README.md", "# Task\n")

        lax = run_audit(self.root, "--check", "--full")
        self.assertEqual(lax.returncode, 0, lax.stdout + lax.stderr)
        self.assertIn("stale_external_link", lax.stdout)

        strict = run_audit(self.root, "--check", "--strict", "--full")
        self.assertEqual(strict.returncode, 1, strict.stdout + strict.stderr)

    def test_unknown_role_parent_is_not_escalated(self) -> None:
        write(self.root, "README.md", "- [Task](task/)\n")
        write(self.root, "task/README.md", "# Task\n\n- [Run](run/REPORT.md)\n")
        write(self.root, "task/run/REPORT.md", "# Run\n")

        result = run_audit(self.root, "--check", "--full")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("missing_parent_link", result.stdout)

    def test_default_run_writes_nothing(self) -> None:
        write(self.root, "README.md", "- [Task](task/)\n")
        write(self.root, "task/README.md", "- [Run](runs/baseline/REPORT.md)\n")
        write(self.root, "task/runs/baseline/REPORT.md", "# baseline\n")
        before = snapshot(self.root)

        result = run_audit(self.root, "--paths", "README.md")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(snapshot(self.root), before)
        self.assertFalse((self.root / "_organizer").exists())

        report_dir = self.root / "reports"
        with_out = run_audit(self.root, "--paths", "README.md", "--out", str(report_dir))
        self.assertEqual(with_out.returncode, 0, with_out.stdout + with_out.stderr)
        self.assertTrue((report_dir / "readme_index_audit.json").is_file())
        self.assertTrue((report_dir / "readme_index_audit.md").is_file())

    def test_explicit_mtime_scope_and_json(self) -> None:
        write(self.root, "README.md", "# Project\n- [Task](task/)\n")
        write(self.root, "task/README.md", "# Task\n")

        result = run_audit(self.root, "--check", "--mtime-hours", "24")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        as_json = run_audit(self.root, "--mtime-hours", "24", "--json")
        payload = json.loads(as_json.stdout)
        self.assertEqual(payload["mode"], "mtime")
        self.assertFalse(payload["kb_mode"])

    def test_kb_mode_requires_section_entries_and_skips_inbox(self) -> None:
        write(self.root, "README.md", "\n".join([
            "# KB",
            "- [catalog](catalog/)",
            "- [inbox](inbox/)",
            "",
        ]))
        write(self.root, "catalog/entities.csv", "id\n")
        write(self.root, "inbox/note.md", "temporary\n")

        result = run_audit(self.root, "--check", "--full", "--kb-root", ".", "--json")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        missing = [gap for gap in payload["gaps"] if gap["type"] == "missing_entry"]
        folders = {gap["folder"] for gap in missing}
        self.assertIn("catalog", folders)
        self.assertNotIn("inbox", folders)


if __name__ == "__main__":
    unittest.main()
