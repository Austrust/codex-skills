"""Offline regression tests for previews, target scope and plan failures."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
import os
import unittest
from unittest.mock import patch

import planka_cli as cli
from test_publish_identity import FakePlanka


class PlanSafetyTests(unittest.TestCase):
    def setUp(self):
        self.client = FakePlanka()
        self.client.request_multipart = self.client.request
        self.card = {"id": "c1", "name": "Review", "type": "project", "listId": "list-0", "boardId": "board-1"}
        self.client.cards.append(self.card)
        self.comment = {"action": "comment", "cardId": "c1", "comment": "Checked"}
        self.publish = {"action": "publish-card", "boardId": "board-1", "list": "已完成", "title": "Report",
                        "workItemKey": "report", "taskList": "验收条件", "tasks": ["Verified"]}
        self.complete = {"action": "complete-card", "boardId": "board-1", "title": "Report",
                         "workItemKey": "report", "sourceList": "已完成", "moveToList": "已完成",
                         "completeTasks": ["Verified"], "evidence": {"Verified": "Output inspected"}}

    def run_plan_cli(self, plan, dry_run=False):
        out = io.StringIO()
        with patch.object(cli, "make_client", return_value=self.client), \
                patch("sys.stdin", io.StringIO(json.dumps(plan))), redirect_stdout(out):
            status = cli.main(["apply-plan", "--stdin"] + (["--dry-run"] if dry_run else []))
        return status, json.loads(out.getvalue())

    def test_after_login_preview_blocks_json_and_multipart_writes(self):
        env = {"PLANKA_BASE_URL": "https://example.invalid", "PLANKA_USERNAME": "fixture", "PLANKA_PASSWORD": "fixture"}
        with patch.dict(os.environ, env, clear=True), patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.read.side_effect = [b'{"item":"fixture"}', b'{}']
            client = cli.make_client(dry_run=True)
            self.assertEqual(client.request("GET", "/api/projects"), {})
            for send in (client.request, client.request_multipart):
                for method in ("POST", "PATCH", "PUT", "DELETE"):
                    with self.assertRaises(cli.PlankaError):
                        send(method, "/api/example", {})
            requests = [call.args[0] for call in urlopen.call_args_list]
            self.assertEqual([(r.method, r.selector) for r in requests],
                             [("POST", "/api/access-tokens"), ("GET", "/api/projects")])

    def test_only_publish_may_plan_board_creation(self):
        spec = {"projectId": "p", "board": "Missing", "createBoardIfMissing": True,
                "title": "Review", "comment": "Checked"}
        for dry_run in (True, False):
            for fn in (cli.comment_card, cli.complete_card):
                with self.assertRaisesRegex(SystemExit, "Board not found"):
                    fn(self.client, spec, dry_run=dry_run)
        preview = cli.publish_card(self.client, spec, dry_run=True)
        self.assertEqual([a["action"] for a in preview["plannedActions"]], ["create-board", "create-list", "create-card"])
        for extra in ({"boardId": "gone"}, {"cardId": "c1"}):
            with self.assertRaisesRegex(SystemExit, "Board not found"):
                cli.publish_card(self.client, {**spec, **extra})
        self.assertEqual(self.client.writes, [])

    def test_cross_board_and_linked_targets_fail_before_list_or_card_writes(self):
        for change in ({"boardId": "foreign"}, {"linkedCardId": "source"}):
            self.client.cards = [{**self.card, **change}]
            for dry_run in (True, False):
                for fn in (cli.comment_card, cli.complete_card, cli.publish_card):
                    with self.assertRaises(SystemExit):
                        fn(self.client, dict(self.comment, boardId="board-1", title="Review", list="Missing"), dry_run)
        self.assertEqual(self.client.writes, [])

    def test_title_match_rechecks_live_card_before_writes(self):
        snapshot = self.client.snapshot()
        with patch.object(self.client, "snapshot", return_value=snapshot):
            for change in ({"boardId": "foreign"}, {"linkedCardId": "source"}, {"boardId": None}):
                self.client.cards = [{**self.card, **change}]
                for fn in (cli.comment_card, cli.complete_card, cli.publish_card):
                    with self.assertRaises(SystemExit):
                        fn(self.client, {"boardId": "board-1", "title": "Review", "comment": "Note", "list": "待办"})
        self.assertEqual(self.client.writes, [])

    def test_explicit_id_cannot_attach_a_conflicting_key(self):
        self.card["description"] = "[kanban-item:old]"
        for fn in (cli.comment_card, cli.complete_card, cli.publish_card):
            with self.assertRaisesRegex(SystemExit, "different workItemKey"):
                fn(self.client, dict(self.publish, cardId="c1", list="Missing", comment="Update"))
        self.assertEqual(self.client.writes, [])

    def test_card_moves_during_discovery(self):
        initial = self.client.snapshot()

        def move_during_lookup():
            self.card["boardId"] = "foreign"
            return initial

        with patch.object(self.client, "snapshot", side_effect=move_during_lookup):
            with self.assertRaisesRegex(SystemExit, "boardId"):
                cli.complete_card(self.client, dict(self.comment, boardId="board-1", moveToList="已完成"))
        self.assertEqual(self.client.writes, [])

    def test_preview_cannot_plan_two_different_new_boards(self):
        spec = {"action": "publish-card", "projectId": "p", "createBoardIfMissing": True, "title": "Review"}
        plan = {"operations": [dict(spec, board="New"), dict(spec, board="Other")]}
        for dry_run in (True, False):
            result = cli.apply_plan(self.client, plan, dry_run)
            self.assertFalse(result["ok"])
            self.assertEqual(result["completedSteps"], [])
        self.assertEqual(self.client.writes, [])

    def test_foreign_list_is_not_a_valid_destination(self):
        self.client.lists.append({"id": "away", "type": "active", "name": "Away", "boardId": "foreign"})
        with self.assertRaisesRegex(SystemExit, "not found"):
            cli.complete_card(self.client, dict(self.comment, moveToListId="away"))
        self.assertEqual(self.client.writes, [])

    def test_plan_rejects_later_scope_conflicts_before_any_write(self):
        self.client.cards.append(dict(self.card, id="foreign", boardId="other"))
        for metadata in ({}, {"boardId": "board-1"}):
            for change in ({"boardId": "other"}, {"cardId": "foreign"}, {"board": "Other"}):
                plan = {"metadata": metadata, "operations": [dict(self.comment, boardId="board-1"),
                                                             {**self.comment, **change}]}
                result = cli.apply_plan(self.client, plan)
                self.assertFalse(result["ok"])
                self.assertEqual(result["failedStep"]["index"], 1)
                self.assertEqual(result["completedSteps"], [])
        self.assertEqual(self.client.writes, [])

    def test_plan_board_binds_card_only_operations(self):
        for board_field in ({"metadata": {"boardId": "other"}}, {"boardId": "other"}):
            result = cli.apply_plan(self.client, {**board_field, "operations": [self.comment]})
            self.assertFalse(result["ok"])
            self.assertIn("boardId", result["failedStep"]["error"]["message"])
        self.assertEqual(self.client.writes, [])

    def test_preview_new_done_card_tracks_checklists_without_creating_anything(self):
        steps = dict(self.publish, taskList="执行步骤", tasks=["Draft"])
        plan = {"metadata": {"boardId": "board-1", "flow": {"policySource": {"kind": "missing"}}},
                "operations": [self.publish, steps, self.complete]}
        original = deepcopy(plan)
        status, result = self.run_plan_cli(plan, dry_run=True)
        self.assertEqual(status, 0, result)
        self.assertEqual(self.client.writes, [])
        for step in result["steps"][1:]:
            self.assertEqual(step["result"]["dependsOnCreateStep"], 0)
        self.assertIsNone(result["steps"][2]["result"]["card"]["id"])
        self.assertTrue(cli.apply_plan(self.client, plan)["ok"])
        self.assertEqual(plan, original)
        self.assertEqual(len(self.client.cards), 2)
        self.assertTrue(self.client.tasks[0]["isCompleted"])
        self.assertFalse(self.client.tasks[1]["isCompleted"])

    def test_pending_completion_requires_board_key_and_evidence(self):
        for change in ({"evidence": {}}, {"completeTasks": ["Other"]}, {"allTasks": True},
                       {"workItemKey": "other"}, {"workItemKey": None}, {"boardId": "other"}, {"sourceList": "待办"}):
            result = cli.apply_plan(self.client, {"operations": [self.publish, {**self.complete, **change}]}, True)
            self.assertFalse(result["ok"], change)
        duplicate = dict(self.publish, taskList="Other")
        for plan in ([self.complete], [self.publish, duplicate, self.complete]):
            self.assertFalse(cli.apply_plan(self.client, {"operations": plan}, True)["ok"])
        self.assertEqual(self.client.writes, [])

    def test_cli_retains_partial_failures_and_exits_nonzero(self):
        for dry_run in (True, False):
            status, result = self.run_plan_cli({"operations": [self.comment, {"action": "unknown"}]}, dry_run)
            self.assertNotEqual(status, 0)
            self.assertFalse(result["ok"])
            self.assertEqual(result["completedSteps"][0]["index"], 0)
            self.assertEqual(result["failedStep"]["index"], 1)
            self.assertIn("Unsupported", result["failedStep"]["error"]["message"])
        self.assertEqual(len(self.client.comments), 1)

    def test_cli_reports_preflight_policy_failure(self):
        plan = {"metadata": {"boardId": "board-1", "flow": {"policySource": {"kind": "planka-card"}}},
                "operations": [self.comment]}
        status, result = self.run_plan_cli(plan)
        self.assertNotEqual(status, 0)
        self.assertIn("policy changed", result["failedStep"]["error"]["message"])
        self.assertEqual(result["completedSteps"], [])
        self.assertEqual(self.client.writes, [])
