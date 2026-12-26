"""Offline regression cases. Run with unittest discovery in this directory."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import update_report_index as generator


class IndexTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.root = Path(sandbox.name).resolve() / "project"
        self.index = self.root / "REPORT_INDEX.md"
        self.log = self.root / "PROJECT_UPDATES.md"
        self.config = self.root / "00_project/dashboard_config.json"
        self.write("tasks/alpha/REPORT.md", "Summary: direct")
        self.write("tasks/alpha/runs/beta/REPORT.md", "摘要：第二份报告")
        self.write("tasks/no reports/README.md", "Nothing yet")

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def refresh(self, *args):
        stream = io.StringIO()
        with redirect_stdout(stream):
            self.assertEqual(generator.main(["--project-root", str(self.root), *map(str, args)]), 0)
        return json.loads(stream.getvalue())

    def rejected(self, message, *args):
        def snapshot():
            return {p: p.read_bytes() for p in self.root.parent.rglob("*") if p.is_file()}

        before = snapshot()
        with self.assertRaisesRegex(SystemExit, "Original content preserved.*" + message):
            self.refresh(*args)
        self.assertEqual(snapshot(), before)

    def test_missing_cli_root_is_fatal_even_with_valid_root_or_drop_flag(self):
        self.refresh()
        for bad in ["absent", "tasks/alpha/REPORT.md", ""]:
            with self.subTest(root=bad):
                self.rejected("task", "--task-root", bad, "--allow-report-drop")
                self.rejected("task", "--task-root", "tasks", "--task-root", bad, "--update-summary", "test")

    def test_missing_configured_root_blocks_default_and_explicit_config(self):
        self.refresh()
        self.write(self.config, json.dumps({"task_roots": ["absent", "tasks"]}))
        self.rejected("absent")
        self.rejected("absent", "--config", self.config)
        self.assertEqual(self.refresh("--task-root", "tasks")["reports"], 2)

    def test_missing_or_invalid_config_cannot_fall_back_to_auto_detection(self):
        self.refresh()
        self.rejected("config", "--config", self.config)
        self.rejected("config", "--config", self.root)
        for invalid in ["{", "[]", '{"task_roots":"tasks"}', '{"task_roots":[]}',
                        '{"task_roots":[null]}', '{"task_roots":null}', '{"index_path":""}',
                        '{"task_pattern":false}', '{"related_files":"foo"}', '{"max_topic_chars":0}']:
            with self.subTest(config=invalid):
                self.write("settings.json", invalid)
                self.rejected("", "--config", self.root / "settings.json", "--update-summary", "test")

    def test_manual_index_and_manual_changes_are_preserved_even_with_drop_flag(self):
        manual = "# Report Index\n\n报告数量：0\n\n手工说明\n"
        self.write(self.index, manual)
        self.rejected("--index-path", "--allow-report-drop", "--update-summary", "test")
        self.refresh("--index-path", "docs/generated.md")
        self.assertEqual(self.index.read_text(encoding="utf-8"), manual)
        generated = (self.root / "docs/generated.md").read_text(encoding="utf-8")
        self.write(self.index, generated.replace("简要描述：direct", "简要描述：hand-edited"))
        self.rejected("modified", "--allow-report-drop")

    def test_legacy_index_with_crlf_and_bom_and_manual_append(self):
        self.refresh()
        body = self.index.read_text(encoding="utf-8").split("<!-- research-report-index")[0]
        self.write(self.index, body + "\n## Personal notes\nImportant!\n")
        self.rejected("--index-path")
        self.index.write_bytes(body.replace("\n", "\r\n").encode("utf-8-sig"))
        self.rejected("from 2 to 0", "--report-file", "typo.md")
        self.assertEqual(self.refresh()["reports"], 2)
        self.assertIn("<!-- research-report-index", self.index.read_text(encoding="utf-8"))

    def test_any_drop_including_zero_requires_explicit_opt_in(self):
        self.refresh("--update-summary", "Old notes")
        previous = self.log.read_bytes()
        self.rejected("from 2 to 1.*--allow-report-drop", "--run-dir-name", "other", "--update-summary", "test")
        self.rejected("from 2 to 0", "--report-file", "other.md")
        result = self.refresh("--report-file", "other.md", "--allow-report-drop", "--update-summary", "intentional")
        self.assertEqual(result["reports"], 0)
        self.assertTrue(self.log.read_bytes().startswith(previous))
        self.assertIn("intentional", self.log.read_text(encoding="utf-8"))
        self.assertEqual(self.refresh()["reports"], 2)

    def test_custom_config_annotations_patterns_and_links(self):
        self.write("analyses/实验 A/experiments/run 1/findings.md", "Body")
        self.write("analyses/实验 A/experiments/run 1/status.json", '{"audit_status":"done"}')
        self.write("notes.md", "## analyses/实验 A/experiments/run 1\nsummary: Override\n")
        self.write(self.config, json.dumps({
            "task_roots": ["analyses", "tasks"], "task_pattern": "实验*", "report_file": "findings.md",
            "run_dir_name": "experiments", "index_path": "docs/List.md", "annotations_path": "notes.md",
            "updates_path": None, "manifest_file": "status.json", "related_files": ["status.json"],
            "other_dashboard_key": True,
        }))
        for _ in range(2):
            self.assertEqual(self.refresh("--update-summary", "test")["reports"], 1)
        text = (self.root / "docs/List.md").read_text(encoding="utf-8")
        self.assertIn("简要描述：Override", text)
        self.assertIn("状态：audit: done", text)
        self.assertIn("[findings.md](../analyses/", text)
        self.assertIn("run%201/status.json)", text)
        self.assertFalse(self.log.exists())

    def test_zero_tasks_can_be_regenerated(self):
        (self.root / "empty").mkdir()
        for _ in range(2):
            self.assertEqual(self.refresh("--task-root", "empty")["tasks"], 0)

    def test_reject_escaped_or_aliased_outputs_before_writing(self):
        self.refresh()
        self.write("tasks/extra/REPORT.md", "new")
        for outside in ["../escape.md", str(self.root.parent / "escape.md")]:
            self.rejected("inside the project", "--index-path", outside)
            self.write(self.config, json.dumps({"updates_path": outside}))
            self.rejected("inside the project", "--update-summary", "test")
        self.write(self.config, json.dumps({"updates_path": "./REPORT_INDEX.md"}))
        self.rejected("different files", "--update-summary", "test")

    def test_reject_symlink_escape(self):
        self.refresh()
        outside = self.root.parent / "outside"
        outside.mkdir()
        try:
            (self.root / "docs").symlink_to(outside, target_is_directory=True)
            self.log.symlink_to(outside / "log.md")
        except OSError as exc:
            self.skipTest(str(exc))
        self.rejected("inside the project", "--index-path", "docs/index.md")
        self.rejected("inside the project", "--update-summary", "test")

    def test_update_log_cannot_overwrite_sources_or_handwritten_files(self):
        self.refresh()
        self.write("manual.md", "# Project Updates\n\nNotes\n")
        for target in ["tasks/alpha/REPORT.md", "00_project/dashboard_config.json", "manual.md"]:
            with self.subTest(target=target):
                self.write(self.config, json.dumps({"updates_path": target}))
                self.rejected("updates_path", "--update-summary", "test")

    def test_rollback_preserves_concurrent_log_change(self):
        self.refresh("--update-summary", "first")
        original = self.index.read_bytes()
        replace = os.replace

        def concurrent_edit(src, dst):
            if dst == self.index:
                self.write(self.log, "Concurrent edit\n")
                raise OSError("simulated failure")
            replace(src, dst)

        with patch.object(generator.os, "replace", side_effect=concurrent_edit):
            with self.assertRaisesRegex(SystemExit, "changed during generation"):
                self.refresh("--update-summary", "second")
        self.assertEqual(self.index.read_bytes(), original)
        self.assertEqual(self.log.read_text(encoding="utf-8"), "Concurrent edit\n")

    def test_atomic_failures_preserve_both_files_and_clean_temps(self):
        self.refresh()
        self.write("tasks/extra/REPORT.md", "new")
        replace = os.replace
        for target in [self.index, self.log, self.index]:
            def fail_one(src, dst):
                self.assertEqual(Path(src).parent, Path(dst).parent)
                if dst == target:
                    raise OSError("simulated failure")
                replace(src, dst)

            with patch.object(generator.os, "replace", side_effect=fail_one):
                self.rejected("simulated failure", "--update-summary", "test")
            self.refresh("--update-summary", "Existing log")
        with patch.object(generator.os, "fsync", side_effect=OSError("disk full")):
            self.rejected("disk full")


if __name__ == "__main__":
    unittest.main()
