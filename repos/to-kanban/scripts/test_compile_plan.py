#!/usr/bin/env python3
"""Regression tests for compile_plan.py."""

from __future__ import annotations

import unittest

from compile_plan import ValidationError, compile_plan


CONFIG = {
    "boardId": "board-1",
    "lists": {
        "todo": "待办",
        "in_progress": "进行中",
        "blocked": "等待反馈",
        "review": "待审核",
        "done": "已完成",
    },
    "taskListName": "下一步",
    "acceptanceListName": "验收条件",
}


def board(cards=None):
    return {
        "item": {"id": "board-1", "name": "Work"},
        "included": {
            "lists": [{"id": f"list-{index}", "name": name} for index, name in enumerate(CONFIG["lists"].values())],
            "cards": cards or [],
            "taskLists": [], "tasks": [],
        },
    }


def task(title="Implement feature", status="done", card_id=None):
    value = {
        "goalId": title,
        "newCardReason": "Separate requested outcome not covered by an existing card",
        "title": title,
        "intent": "record",
        "evidence": {f"{title} is reviewable": "Verified output and test result"},
        "status": status,
        "summary": f"Summary for {title}",
        "deliverable": f"Deliverable for {title}",
        "acceptanceCriteria": [f"{title} is reviewable"],
        "dependencies": [],
        "steps": [],
        "completed": ["Implemented and tested"],
        "artifacts": [f"C:/work/{title}.md"],
        "openItems": [],
    }
    if card_id:
        value["cardId"] = card_id
    return value


def new_next(title="Complete next output", steps=None):
    return {
        "goalId": title,
        "newCardReason": "Separate follow-up deliverable",
        "title": title,
        "relationship": "new",
        "summary": f"Produce the reviewable result for {title}.",
        "deliverable": f"Deliverable for {title}",
        "acceptanceCriteria": [f"{title} passes review"],
        "dependencies": [],
        "steps": steps or [],
    }


class CompilePlanTests(unittest.TestCase):
    def test_done_existing_card_and_new_next_card(self):
        summary = {
            "tasks": [task(card_id="card-1")],
            "primaryNextTask": new_next("Review feature", ["Inspect output", "Record feedback"]),
        }
        result = compile_plan(CONFIG, summary, board([{"id": "card-1", "name": "Implement feature"}]))
        self.assertEqual(
            [op["action"] for op in result["operations"]],
            ["complete-card", "publish-card", "publish-card"],
        )
        self.assertEqual(result["operations"][0]["completeTasks"], [])
        self.assertEqual(result["operations"][0]["moveToList"], "已完成")
        self.assertEqual(result["operations"][1]["title"], "Review feature")

    def test_partial_task_adds_continuation_to_existing_card(self):
        summary = {
            "tasks": [task(status="in_progress", card_id="card-1")],
            "primaryNextTask": {
                "title": "Add integration coverage",
                "relationship": "continuation",
                "parentTaskTitle": "Implement feature",
                "steps": [],
            },
        }
        result = compile_plan(CONFIG, summary, board([{"id": "card-1", "name": "Implement feature"}]))
        self.assertEqual([op["action"] for op in result["operations"]], ["complete-card", "publish-card"])
        self.assertNotIn("completeTasks", result["operations"][0])
        self.assertEqual(result["operations"][1]["tasks"], ["Add integration coverage"])

    def test_explicit_card_id_uses_live_card_title_for_continuation(self):
        summary = {
            "tasks": [task("Conversation wording", "in_progress", "card-1")],
            "primaryNextTask": {
                "title": "Continue work",
                "relationship": "continuation",
                "parentTaskTitle": "Conversation wording",
                "steps": [],
            },
        }
        result = compile_plan(CONFIG, summary, board([{"id": "card-1", "name": "Canonical board title"}]))
        self.assertEqual(result["operations"][1]["title"], "Canonical board title")

    def test_blocked_and_review_tasks_move_separately(self):
        summary = {
            "tasks": [
                task("Blocked task", "blocked", "card-1"),
                task("Review task", "review", "card-2"),
            ],
            "primaryNextTask": new_next("Request missing input", ["Contact owner"]),
        }
        cards = [{"id": "card-1", "name": "Blocked task"}, {"id": "card-2", "name": "Review task"}]
        result = compile_plan(CONFIG, summary, board(cards))
        moves = [op["moveToList"] for op in result["operations"] if op["action"] == "complete-card"]
        self.assertEqual(moves, ["等待反馈", "待审核"])

    def test_multiple_new_tasks_create_separate_cards_and_one_next_card(self):
        summary = {
            "tasks": [task("Task A", "done"), task("Task B", "review")],
            "primaryNextTask": new_next("Complete Task C output"),
        }
        result = compile_plan(CONFIG, summary, board())
        publishes = [op for op in result["operations"] if op["action"] == "publish-card"]
        self.assertEqual([op["title"] for op in publishes], ["Task A", "Task B", "Complete Task C output"])
        self.assertEqual(sum(op["title"] == "Complete Task C output" for op in publishes), 1)
        completed_new = [
            op for op in result["operations"] if op["action"] == "complete-card" and op.get("title") == "Task A"
        ]
        self.assertEqual(completed_new[0]["completeTasks"], ["Task A is reviewable"])

    def test_normalized_match_requires_workspace_marker(self):
        summary = {
            "workspaceMarkers": ["C:/work/project"],
            "tasks": [task("Build API", "in_progress")],
            "primaryNextTask": {
                "title": "Add tests",
                "relationship": "continuation",
                "parentTaskTitle": "Build API",
                "steps": [],
            },
        }
        snapshot = board([{"id": "card-1", "name": "build-api", "description": "Workspace: C:/work/project"}])
        result = compile_plan(CONFIG, summary, snapshot)
        self.assertEqual(result["metadata"]["taskMatches"][0]["cardId"], "card-1")
        self.assertEqual(result["metadata"]["taskMatches"][0]["matchedBy"], "normalized_title_workspace")

    def test_ambiguous_exact_match_is_rejected(self):
        summary = {
            "tasks": [task("Duplicate", "in_progress")],
            "primaryNextTask": {
                "title": "Continue",
                "relationship": "continuation",
                "parentTaskTitle": "Duplicate",
                "steps": [],
            },
        }
        snapshot = board([{"id": "1", "name": "Duplicate"}, {"id": "2", "name": "Duplicate"}])
        with self.assertRaisesRegex(ValidationError, "multiple exact-title"):
            compile_plan(CONFIG, summary, snapshot)

    def test_foreign_sources_are_not_board_work_items(self):
        summary = {"tasks": [task("Build API", "todo")]}
        key = compile_plan(CONFIG, summary, board())["operations"][0]["workItemKey"]
        foreign = {"id": "other", "boardId": "board-2", "listId": "list-1",
                   "name": "Build API", "description": f"[kanban-item:{key}]"}
        snapshot = board([foreign, dict(foreign, id="policy", name="[kanban-policy:v1] foreign"),
                          {"id": "local", "name": "Build API", "listId": "list-0"}])
        snapshot["included"]["lists"].append({"id": "other-list", "boardId": "board-2", "name": "待办"})
        result = compile_plan(CONFIG, summary, snapshot)
        self.assertEqual(result["operations"][0]["cardId"], "local")
        self.assertEqual(result["metadata"]["flow"]["wipBefore"], 0)
        summary["tasks"][0]["cardId"] = "other"
        with self.assertRaisesRegex(ValidationError, "cardId"):
            compile_plan(CONFIG, summary, snapshot)
        with self.assertRaisesRegex(ValidationError, "cardId"):
            compile_plan(CONFIG, summary)
        with self.assertRaisesRegex(ValidationError, "listId"):
            compile_plan(CONFIG, summary, board([{"id": "other", "name": "Build API", "listId": "foreign-list"}]))

    def test_card_scope_needs_a_board_identifier(self):
        summary = {"tasks": [task("Build API", "todo")]}
        card = {"id": "c", "name": "Build API"}
        snapshot = board([card])
        snapshot.pop("item")
        with self.assertRaisesRegex(ValidationError, "boardId"):
            compile_plan(CONFIG, summary, snapshot)
        card["boardId"] = CONFIG["boardId"]
        self.assertEqual(compile_plan(CONFIG, summary, snapshot)["operations"][0]["cardId"], "c")

    def test_linked_placements_cannot_be_updated_or_treated_as_done(self):
        value = task("Build API", "todo")
        key = compile_plan(CONFIG, {"tasks": [value]}, board())["operations"][0]["workItemKey"]
        link = {"id": "link", "linkedCardId": "source", "name": "Build API", "listId": "list-4"}
        for candidate, card in ((value, link), (dict(value, cardId="link"), dict(link, name="Renamed")),
                                (value, dict(link, name="Renamed", description=f"[kanban-item:{key}]"))):
            with self.subTest(card=card), self.assertRaisesRegex(ValidationError, "linked card"):
                compile_plan(CONFIG, {"tasks": [candidate]}, board([card]))
        dependent = dict(task("Release", "todo"), dependencies=["link"])
        with self.assertRaisesRegex(ValidationError, "dependency"):
            compile_plan(CONFIG, {"tasks": [dependent]}, board([link]))
        local = {"id": "local", "name": "Build API", "listId": "list-0"}
        plan = compile_plan(CONFIG, {"tasks": [value]}, board([link, local]))
        self.assertEqual(plan["operations"][0]["cardId"], "local")
        plan = compile_plan(CONFIG, {"tasks": []}, board([dict(link, listId="list-1")]))
        self.assertEqual(plan["metadata"]["flow"]["wipBefore"], 1)

    def test_conflicting_work_item_key_blocks_title_fallback(self):
        summary = {"workspaceMarkers": ["/work/paper"], "tasks": [task("Build API", "todo")]}
        for name in ("Build API", "build-api"):
            card = {"id": "c", "name": name, "description": "Workspace: /work/paper\n[kanban-item:other]"}
            with self.subTest(name=name), self.assertRaisesRegex(ValidationError, "different workItemKey"):
                compile_plan(CONFIG, summary, board([card]))
        summary["tasks"][0]["cardId"] = "c"
        with self.assertRaisesRegex(ValidationError, "different workItemKey"):
            compile_plan(CONFIG, summary, board([card]))

    def test_normalized_title_needs_a_whole_workspace_marker(self):
        summary = {"workspaceMarkers": ["/work/paper"], "tasks": [task("Build API", "todo")]}
        for path in ("/work/paper-old", "/work/paper/sub", "/archive/work/paper", "C:/work/paper", "/work/paper.md"):
            card = {"id": "c", "name": "build-api", "description": f"Workspace: `{path}`"}
            with self.subTest(path=path):
                plan = compile_plan(CONFIG, summary, board([card]))
                self.assertTrue(plan["metadata"]["taskMatches"][0]["willCreate"])

    def test_exact_title_with_conflicting_workspace_requires_review(self):
        summary = {"workspaceMarkers": ["/work/paper"], "tasks": [task("Build API", "todo")]}
        for declaration in ("Workspace: `/work/paper-old`", "工作区：/work/paper-old\nSee also /work/paper",
                            'Workspace: "/work/paper old"'):
            card = {"id": "c", "name": "Build API", "description": declaration}
            with self.subTest(declaration=declaration), self.assertRaisesRegex(ValidationError, "different workspace"):
                compile_plan(CONFIG, summary, board([card]))
        card["description"] = "Workspace: `/work/paper`"
        self.assertEqual(compile_plan(CONFIG, summary, board([card]))["operations"][0]["cardId"], "c")

    def test_missing_state_and_invalid_status_are_rejected(self):
        bad_config = {**CONFIG, "lists": {key: value for key, value in CONFIG["lists"].items() if key != "review"}}
        summary = {
            "tasks": [task(status="review")],
            "primaryNextTask": new_next(),
        }
        with self.assertRaisesRegex(ValidationError, "requested task states"):
            compile_plan(bad_config, summary, board())
        summary["tasks"][0]["status"] = "unknown"
        with self.assertRaisesRegex(ValidationError, "must be one of"):
            compile_plan(CONFIG, summary, board())

    def test_same_input_is_idempotent(self):
        summary = {
            "tasks": [task(card_id="card-1")],
            "primaryNextTask": new_next(),
        }
        snapshot = board([{"id": "card-1", "name": "Implement feature"}])
        self.assertEqual(compile_plan(CONFIG, summary, snapshot), compile_plan(CONFIG, summary, snapshot))

    def test_quick_capture_does_not_require_a_primary_next_task_or_five_lists(self):
        config = {"boardId": "board-1", "lists": {"todo": "待办"}, "taskListName": "下一步"}
        summary = {"tasks": [task("Capture this", "todo")], "primaryNextTask": None}
        snapshot = {
            "item": {"id": "board-1", "name": "Work"},
            "included": {"lists": [{"id": "list-1", "name": "待办"}], "cards": []},
        }
        result = compile_plan(config, summary, snapshot)
        publishes = [operation for operation in result["operations"] if operation["action"] == "publish-card"]
        self.assertEqual([operation["title"] for operation in publishes], ["Capture this"])
        self.assertEqual([operation["action"] for operation in result["operations"]], ["publish-card"])
        self.assertEqual(
            publishes[0]["description"],
            "目标：Summary for Capture this\n\n交付物：Deliverable for Capture this\n\n前置条件：\n- 无",
        )
        self.assertEqual(publishes[0]["taskList"], "验收条件")
        self.assertEqual(publishes[0]["tasks"], ["Capture this is reviewable"])
        self.assertIsNone(result["metadata"]["primaryNextTask"])

    def test_new_card_without_deliverable_or_acceptance_is_rejected(self):
        value = task("Write report", "todo")
        value["deliverable"] = None
        value["acceptanceCriteria"] = []
        summary = {"tasks": [value], "primaryNextTask": None}
        with self.assertRaisesRegex(ValidationError, "deliverable is required"):
            compile_plan(CONFIG, summary, board())

    def test_mechanical_steps_use_a_separate_execution_list(self):
        value = task("Publish drawing", "todo")
        value["steps"] = ["Export PDF", "Attach source file"]
        result = compile_plan(CONFIG, {"tasks": [value], "primaryNextTask": None}, board())
        publishes = [operation for operation in result["operations"] if operation["action"] == "publish-card"]
        self.assertEqual([operation["taskList"] for operation in publishes], ["验收条件", "下一步"])
        self.assertEqual(publishes[1]["tasks"], ["Export PDF", "Attach source file"])

    def test_secret_like_content_is_rejected(self):
        summary = {
            "tasks": [task()],
            "primaryNextTask": new_next(),
        }
        summary["tasks"][0]["summary"] = "Authorization: Bearer secret"
        with self.assertRaisesRegex(ValidationError, "credential"):
            compile_plan(CONFIG, summary, board())


if __name__ == "__main__":
    unittest.main()
