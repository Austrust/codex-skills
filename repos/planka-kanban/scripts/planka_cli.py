#!/usr/bin/env python3
"""Small dependency-free PLANKA API helper for Codex skills."""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from board_policy import PolicyError, TITLE, policy_cards, read_board_policy, validate_policy, render_policy, wip_count


from planka_transport import PlankaClient, PlankaError, redact, print_json, env


def decode_jwt_subject(token: str | None) -> str | None:
    if not token or token.count(".") < 2:
        return None
    part = token.split(".")[1]
    part += "=" * (-len(part) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(part.encode("ascii")).decode("utf-8"))
        return payload.get("sub")
    except Exception:
        return None


def make_client(*, dry_run=False) -> PlankaClient:
    base_url = env("PLANKA_BASE_URL", required=False) or env("PLANK_USER_BASE_URL", required=False)
    if not base_url:
        raise SystemExit("Missing PLANKA_BASE_URL (or PLANK_USER_BASE_URL)")
    token = os.environ.get("PLANKA_API_KEY") or os.environ.get("PLANKA_TOKEN")
    client = PlankaClient(base_url, token)
    if not token:
        username = env("PLANKA_USERNAME")
        password = env("PLANKA_PASSWORD")
        client.login(username, password)
    # Authentication may POST an access-token request. All preview traffic
    # after login must be read-only, including multipart board creation.
    client.read_only = dry_run
    return client


def load_json_arg(args):
    if getattr(args, "file", None):
        with open(args.file, "r", encoding="utf-8-sig") as handle:
            return json.load(handle)

    if getattr(args, "stdin", False):
        return json.load(sys.stdin)

    raise SystemExit("Provide --file <utf8-json> or --stdin")


def load_optional_json_payload(args):
    if getattr(args, "data", None):
        return json.loads(args.data)
    if getattr(args, "file", None) or getattr(args, "stdin", False):
        return load_json_arg(args)
    return None


def require_string(data: dict, key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise SystemExit(f"Missing required string field: {key}")
    return value.strip()


def optional_string(data: dict, key: str) -> str | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise SystemExit(f"Field must be a string: {key}")
    return value


def ensure_list_of_strings(data: dict, key: str) -> list[str]:
    value = data.get(key, [])
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise SystemExit(f"Field must be a list of strings: {key}")
    return [item for item in value if item.strip()]


def find_exact(records, field, value):
    matches = [record for record in records if record.get(field) == value]
    if len(matches) > 1:
        ids = ", ".join(record["id"] for record in matches)
        raise SystemExit(f"Ambiguous {field}={value!r}; matching ids: {ids}")
    return matches[0] if matches else None


def max_position(records) -> float:
    positions = [record.get("position") or 0 for record in records]
    return max(positions) if positions else 0


def summarize_error(exc):
    if isinstance(exc, PlankaError):
        return {
            "type": "PlankaError",
            "status": exc.status,
            "message": str(exc),
            "body": exc.body,
        }
    if isinstance(exc, SystemExit):
        return {
            "type": "SystemExit",
            "message": str(exc.code),
        }
    return {
        "type": type(exc).__name__,
        "message": str(exc),
    }


def read_board_snapshot(client, board_id):
    snapshot = client.request("GET", f"/api/boards/{urllib.parse.quote(board_id, safe='')}")
    if (snapshot.get("item") or {}).get("id", board_id) != board_id:
        raise SystemExit("Board response does not match requested boardId")
    # Pro may include canonical cards from other boards alongside local placements.
    included = dict(snapshot.get("included", {}))
    for key in ("cards", "lists"):
        included[key] = [item for item in included.get(key, []) if item.get("boardId", board_id) == board_id]
    return {**snapshot, "included": included}


def reject_linked_card(card):
    if card.get("linkedCardId"):
        raise SystemExit("Linked placement: resolve canonical source and intended scope before writing")


def check_card_scope(card, card_id, board_id):
    if card.get("id") != card_id:
        raise SystemExit("Card response does not match requested cardId")
    reject_linked_card(card)
    live_board = require_string(card, "boardId")
    if board_id is not None and live_board != board_id:
        raise SystemExit(f"Card {card_id} boardId {live_board} does not match target boardId {board_id}")


def read_card_snapshot(client, card_id, board_id):
    snapshot = client.request("GET", f"/api/cards/{urllib.parse.quote(card_id, safe='')}")
    check_card_scope(snapshot["item"], card_id, board_id)
    return snapshot


def check_work_item_key(card, key):
    if key:
        old_keys = re.findall(r'\[kanban-item:([^\]]+)\]', card.get('description') or '')
        if old_keys and key not in old_keys:
            raise SystemExit('Card belongs to a different workItemKey; resolve identity before writing')


def resolve_project_and_board(client: PlankaClient, spec: dict, dry_run: bool, *, allow_create=False):
    projects_payload = client.request("GET", "/api/projects")
    projects = projects_payload.get("items", [])
    boards = projects_payload.get("included", {}).get("boards", [])

    project_id = optional_string(spec, "projectId")
    project_name = optional_string(spec, "project")
    board_id = optional_string(spec, "boardId")
    board_name = optional_string(spec, "board")
    create_board_if_missing = (allow_create and spec.get("createBoardIfMissing") is True
                               and not board_id and not spec.get("cardId") and not spec.get("listId"))

    project = None
    if project_id:
        project = find_exact(projects, "id", project_id)
        if not project:
            raise SystemExit(f"Project not found: {project_id}")
    elif project_name:
        project = find_exact(projects, "name", project_name)
        if not project:
            raise SystemExit(f"Project not found: {project_name}")
    elif create_board_if_missing and len(projects) == 1:
        project = projects[0]

    if board_id:
        board = find_exact(boards, "id", board_id)
        if board and board_name and board.get("name") != board_name:
            raise SystemExit("Board name does not match boardId")
        if board and project and board.get("projectId") != project["id"]:
            raise SystemExit("Board does not belong to the requested project")
    elif board_name:
        candidates = boards
        if project:
            candidates = [board for board in boards if board.get("projectId") == project["id"]]
        board = find_exact(candidates, "name", board_name)
    else:
        raise SystemExit("Missing board or boardId")

    created_board = False
    planned_board_create = False
    if not board:
        if not create_board_if_missing or not board_name:
            raise SystemExit(f"Board not found: {board_id or board_name}")

        if not project:
            raise SystemExit("Creating a missing board requires project or projectId")

        project_boards = [item for item in boards if item.get("projectId") == project["id"]]
        position = spec.get("boardPosition", max_position(project_boards) + 65536)
        if dry_run:
            planned_board_create = True
            board = {
                "id": None,
                "name": board_name,
                "projectId": project["id"],
                "position": position,
            }
        else:
            try:
                board = client.request_multipart(
                    "POST",
                    f"/api/projects/{urllib.parse.quote(project['id'])}/boards",
                    {
                        "position": position,
                        "name": board_name,
                    },
                )["item"]
            except PlankaError as exc:
                if exc.status == 404:
                    raise SystemExit(
                        "Board creation failed: project not found or current user lacks "
                        "project-manager permission"
                    ) from exc
                raise
            created_board = True

    if not project:
        project = find_exact(projects, "id", board["projectId"])

    return project, board, created_board, planned_board_create


def resolve_or_plan_list(client, board_id, spec, dry_run, snapshot):
    list_id = optional_string(spec, "listId")
    list_name = optional_string(spec, "list") or "To Do"
    if board_id is None and dry_run:
        return {
            "id": None,
            "name": list_name,
            "type": "active",
            "position": spec.get("listPosition", 65536),
        }, True

    lists = snapshot.get("included", {}).get("lists", [])
    active_lists = [item for item in lists if item.get("type") == "active"]

    target = find_exact(lists, "id", list_id) if list_id else find_exact(active_lists, "name", list_name)
    if list_id and not target:
        raise SystemExit(f"List not found: {list_id}")

    planned_create = False
    if not target:
        if dry_run:
            planned_create = True
            target = {
                "id": None,
                "name": list_name,
                "type": "active",
                "position": max_position(active_lists) + 65536,
            }
        else:
            target = client.request(
                "POST",
                f"/api/boards/{urllib.parse.quote(board_id)}/lists",
                {
                    "type": "active",
                    "position": max_position(active_lists) + 65536,
                    "name": list_name,
                },
            )["item"]

    if target.get("type") != "active":
        raise SystemExit(f"Target list is not active: {target.get('name') or target.get('type')}")

    return target, planned_create


def resolve_existing_list(snapshot: dict, list_id: str | None = None, list_name: str | None = None, label: str = "list"):
    lists = snapshot.get("included", {}).get("lists", [])
    active_lists = [item for item in lists if item.get("type") == "active"]
    if list_id:
        target = find_exact(lists, "id", list_id)
        if not target:
            raise SystemExit(f"{label} not found: {list_id}")
        return target
    if list_name:
        target = find_exact(active_lists, "name", list_name)
        if not target:
            raise SystemExit(f"{label} not found: {list_name}")
        return target
    return None


def resolve_move_target_list(snapshot: dict, spec: dict):
    target_list_id = optional_string(spec, "moveToListId") or optional_string(spec, "targetListId")
    target_list_name = optional_string(spec, "moveToList") or optional_string(spec, "targetList")
    return resolve_existing_list(snapshot, target_list_id, target_list_name, "target list")


def source_list_from_spec(snapshot: dict, spec: dict):
    source_list_id = optional_string(spec, "sourceListId")
    source_list_name = optional_string(spec, "sourceList")
    return resolve_existing_list(snapshot, source_list_id, source_list_name, "source list")


def find_cards_by_title(snapshot, board_id: str, title: str):
    cards = snapshot.get("included", {}).get("cards", [])
    return [card for card in cards if card.get("boardId", board_id) == board_id and card.get("name") == title]


def find_existing_card(snapshot, board_id: str, list_id: str | None, title: str, allow_board_fallback: bool = False):
    candidates = find_cards_by_title(snapshot, board_id, title)
    if list_id:
        in_list = [card for card in candidates if card.get("listId") == list_id]
        if len(in_list) == 1:
            return in_list[0]
        if len(in_list) > 1:
            ids = ", ".join(card["id"] for card in in_list)
            raise SystemExit(f"Multiple cards with same title in target list: {ids}")
        if not allow_board_fallback:
            return None
    if allow_board_fallback:
        if len(candidates) == 1:
            return candidates[0]
        if len(candidates) > 1:
            ids = ", ".join(card["id"] for card in candidates)
            raise SystemExit(f"Multiple cards with same title on board: {ids}")
    return None


def resolve_card_reference(client: PlankaClient, spec: dict, dry_run: bool = False, *, pending=None):
    """Resolve an existing, independent card without creating boards or lists."""
    card_id = optional_string(spec, "cardId")
    board_id = optional_string(spec, "boardId")
    if card_id:
        card_payload = read_card_snapshot(client, card_id, board_id)
        board_id = card_payload["item"]["boardId"]
        if any(spec.get(key) for key in ("board", "project", "projectId")):
            resolve_project_and_board(client, {**spec, "boardId": board_id}, dry_run)
        snapshot = read_board_snapshot(client, board_id)
        board = {"id": board_id, "name": (snapshot.get("item") or {}).get("name")}
        if spec.get("workItemKey"):
            candidate, _ = resolve_publish_card(snapshot, board_id, spec)
        else:
            candidate = find_exact(snapshot["included"]["cards"], "id", card_id)
        if candidate:
            reject_linked_card(candidate)
        # A card can move between discovery and the board lookup.
        card_payload = read_card_snapshot(client, card_id, board_id)
        check_work_item_key(card_payload["item"], spec.get("workItemKey"))
        return board, snapshot, card_payload

    title = require_string(spec, "title")
    _, board, _, _ = resolve_project_and_board(client, spec, dry_run)
    snapshot = read_board_snapshot(client, board["id"])
    source_list = source_list_from_spec(snapshot, spec)
    if spec.get('workItemKey'):
        card, _ = resolve_publish_card(snapshot, board['id'], spec)
        if dry_run and pending:
            if card:
                raise SystemExit("Card appeared during preview; refresh and recompile")
            if source_list and source_list["id"] != pending["listId"]:
                raise SystemExit("Planned card is outside the source list")
            item = {"id": None, "name": pending["title"], "boardId": board["id"], "listId": pending["listId"]}
            tasks = [{"name": name} for _, name in pending["tasks"]]
            return board, snapshot, {"item": item, "included": {"tasks": tasks}}
        if not card:
            raise SystemExit('Work item not found; refusing to complete a missing card')
        candidates = [card]
    else:
        candidates = find_cards_by_title(snapshot, board["id"], title)
    if source_list:
        candidates = [card for card in candidates if card.get("listId") == source_list["id"]]
    if len(candidates) == 0:
        location = f" in source list {source_list['name']!r}" if source_list else ""
        raise SystemExit(f"Card not found by title {title!r}{location}")
    if len(candidates) > 1:
        ids = ", ".join(card["id"] for card in candidates)
        raise SystemExit(f"Multiple cards match title {title!r}; matching ids: {ids}")
    candidate = candidates[0]
    reject_linked_card(candidate)
    card_payload = read_card_snapshot(client, candidate["id"], board["id"])
    check_work_item_key(card_payload["item"], spec.get("workItemKey"))
    if source_list and card_payload["item"].get("listId") != source_list["id"]:
        raise SystemExit("Card has left the source list; refresh and preview again")
    return board, snapshot, card_payload


def list_name_for_card(snapshot: dict, card: dict):
    current_list = find_exact(snapshot.get("included", {}).get("lists", []), "id", card.get("listId"))
    return current_list.get("name") if current_list else None


def comments_for_card(client: PlankaClient, card_id: str):
    payload = client.request("GET", f"/api/cards/{urllib.parse.quote(card_id)}/comments")
    return payload.get("items", [])


def comment_text_exists(comments: list[dict], text: str):
    marker = re.match(r'^\[to-kanban:[0-9a-f]+\]', text)
    if marker:
        return any((item.get('text') or '').startswith(marker.group(0) + '\n') for item in comments)
    return any(item.get("text") == text for item in comments)


def resolve_publish_card(snapshot, board_id, spec):
    """Identity survives renames, moves and a lost create response."""
    cards = [c for c in snapshot.get('included', {}).get('cards', [])
             if c.get('boardId', board_id) == board_id]
    key = optional_string(spec, 'workItemKey')
    if key and not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', key):
        raise SystemExit('Invalid workItemKey')
    marker = f'[kanban-item:{key}]' if key else None
    keyed = [c for c in cards if marker and marker in (c.get('description') or '')]
    if len(keyed) > 1:
        raise SystemExit('Multiple cards share workItemKey; resolve duplicates first')
    explicit = optional_string(spec, 'cardId')
    if explicit:
        matched = [c for c in cards if c['id'] == explicit]
        if len(matched) != 1:
            raise SystemExit('cardId must identify one card on the target board; refusing to create')
        if keyed and keyed[0]['id'] != explicit:
            raise SystemExit('cardId conflicts with workItemKey')
    elif keyed:
        return keyed[0], marker
    else:
        matched = [c for c in cards if c.get('name') == spec['title']]
    if len(matched) > 1:
        raise SystemExit('Multiple cards match title; supply cardId')
    if matched:
        check_work_item_key(matched[0], key)
    return (matched[0] if matched else None), marker


def summarize_card(client: PlankaClient, card_id: str, board_id: str, include_comments: bool = False):
    card_payload = read_card_snapshot(client, card_id, board_id)
    card = card_payload["item"]
    tasks = card_payload.get("included", {}).get("tasks", [])
    snapshot = read_board_snapshot(client, board_id)
    list_name = list_name_for_card(snapshot, card)
    result = {
        "id": card["id"],
        "name": card.get("name"),
        "boardId": board_id,
        "listId": card.get("listId"),
        "list": list_name,
        "type": card.get("type"),
        "taskCount": len(tasks),
        "completedTaskCount": sum(1 for task in tasks if task.get("isCompleted")),
        "commentsTotal": card.get("commentsTotal"),
    }
    if include_comments:
        comments = comments_for_card(client, card_id)
        result["commentCount"] = len(comments)
        result["lastCommentText"] = comments[-1].get("text") if comments else None
    return result


def validate_publish_spec(spec: dict):
    if not isinstance(spec, dict):
        raise SystemExit("Publish spec must be a JSON object")
    require_string(spec, "title")
    ensure_list_of_strings(spec, "tasks")
    card_type = spec.get("type", "project")
    if card_type not in {"project", "story"}:
        raise SystemExit("type must be project or story")
    if card_type == "story" and ensure_list_of_strings(spec, "tasks"):
        raise SystemExit("Use type=project for cards with task lists; story cards do not render checklists")


def resolve_project(client: PlankaClient, spec: dict):
    projects_payload = client.request("GET", "/api/projects")
    projects = projects_payload.get("items", [])
    project_id = optional_string(spec, "projectId")
    project_name = optional_string(spec, "project")

    if project_id:
        project = find_exact(projects, "id", project_id)
        if not project:
            raise SystemExit(f"Project not found: {project_id}")
        return project

    if project_name:
        project = find_exact(projects, "name", project_name)
        if not project:
            raise SystemExit(f"Project not found: {project_name}")
        return project

    if len(projects) == 1:
        return projects[0]

    raise SystemExit("Missing project or projectId")


def user_identity_match(user: dict, username: str | None, email: str | None):
    return (username and user.get("username") == username) or (email and user.get("email") == email)


def ensure_user(client: PlankaClient, user_spec: dict):
    username = optional_string(user_spec, "username")
    email = optional_string(user_spec, "email")
    if not username and not email:
        raise SystemExit("Each user requires username or email")

    users_payload = client.request("GET", "/api/users")
    users = users_payload.get("items", [])
    user = next((item for item in users if user_identity_match(item, username, email)), None)
    created = False
    updated = False
    preserve_role = bool(user_spec.get("preserveRole", False))

    desired_role = user_spec.get("role", "projectOwner")
    if desired_role not in {"admin", "projectOwner", "boardUser"}:
        raise SystemExit(f"Invalid user role: {desired_role}")

    if not user:
        payload = {
            "email": require_string(user_spec, "email"),
            "password": require_string(user_spec, "password"),
            "role": desired_role,
            "name": user_spec.get("name") or username or email,
            "username": username,
            "language": user_spec.get("language", "zh-CN"),
        }
        for key in [
            "phone",
            "organization",
            "subscribeToOwnCards",
            "subscribeToCardWhenCommenting",
            "turnOffRecentCardHighlighting",
        ]:
            if key in user_spec:
                payload[key] = user_spec[key]
        user = client.request("POST", "/api/users", payload)["item"]
        created = True
    elif not preserve_role and user.get("role") != desired_role:
        user = client.request("PATCH", f"/api/users/{urllib.parse.quote(user['id'])}", {"role": desired_role})[
            "item"
        ]
        updated = True

    return user, created, updated


def ensure_project_managers(client: PlankaClient, spec: dict):
    project = resolve_project(client, spec)
    users_spec = spec.get("users")
    if not isinstance(users_spec, list) or not users_spec:
        raise SystemExit("Spec requires a non-empty users array")

    results = []
    for item in users_spec:
        if not isinstance(item, dict):
            raise SystemExit("Each users entry must be an object")
        user, created_user, updated_user = ensure_user(client, item)
        manager_created = False
        manager_exists = False
        try:
            client.request(
                "POST",
                f"/api/projects/{urllib.parse.quote(project['id'])}/project-managers",
                {"userId": user["id"]},
            )
            manager_created = True
        except PlankaError as exc:
            if exc.status == 409:
                manager_exists = True
            else:
                raise

        results.append(
            {
                "user": {
                    "id": user["id"],
                    "username": user.get("username"),
                    "email": user.get("email"),
                    "role": user.get("role"),
                },
                "createdUser": created_user,
                "updatedUser": updated_user,
                "createdProjectManager": manager_created,
                "alreadyProjectManager": manager_exists,
            }
        )

    return {
        "project": {"id": project["id"], "name": project["name"]},
        "users": results,
    }


def publish_card(client: PlankaClient, spec: dict, dry_run: bool = False, update_existing: bool = True):
    validate_publish_spec(spec)
    title = require_string(spec, "title")
    description = optional_string(spec, "description")
    due_date = optional_string(spec, "dueDate")
    card_type = spec.get("type", "project")
    tasks = ensure_list_of_strings(spec, "tasks")
    task_list_name = optional_string(spec, "taskList") or "Tasks"
    move_existing_to_target = bool(spec.get("moveExistingToTargetList", False))

    project, board, created_board, planned_board_create = resolve_project_and_board(
        client, spec, dry_run, allow_create=True)
    snapshot = {"included": {"cards": []}} if planned_board_create else read_board_snapshot(client, board["id"])
    existing_card, identity_marker = resolve_publish_card(snapshot, board["id"], spec)
    if existing_card:
        reject_linked_card(existing_card)
        existing_card = read_card_snapshot(client, existing_card["id"], board["id"])["item"]
        check_work_item_key(existing_card, spec.get("workItemKey"))
    # Check the card before creating a missing list, even on a live publish.
    preview_list = dry_run or (existing_card is not None and not move_existing_to_target)
    target_list, would_create_list = resolve_or_plan_list(client, board["id"], spec, preview_list, snapshot)
    same_title_cards = find_cards_by_title(snapshot, board["id"], title)
    same_title_elsewhere = [
        card for card in same_title_cards if target_list.get("id") and card.get("listId") != target_list.get("id")
    ]
    if existing_card and target_list.get('id') != existing_card.get('listId') and not move_existing_to_target:
        raise SystemExit('Existing card is outside the target list; authorize its move or keep its current list')
    if identity_marker:
        description = description if description is not None else (existing_card or {}).get('description', '') or ''
        if identity_marker not in description:
            description = description.rstrip() + '\n\n' + identity_marker
    # Retain established identity markers when a normal description edit occurs.
    if description is not None and existing_card:
        for marker in re.findall(r'\[kanban-item:[^\]]+\]', existing_card.get('description') or ''):
            if marker not in description:
                description += '\n\n' + marker
    planned_actions = []

    if dry_run:
        if planned_board_create:
            planned_actions.append({"action": "create-board", "name": board["name"]})
        if would_create_list:
            planned_actions.append({"action": "create-list", "name": target_list["name"]})
        planned_actions.append(
            {
                "action": ("update-card" if update_existing else "reuse-card") if existing_card else "create-card",
                "title": title,
                "type": card_type,
                "taskCount": len(tasks),
                "targetList": target_list.get("name"),
            }
        )
        if existing_card and target_list.get("id") and existing_card.get("listId") != target_list.get("id"):
            planned_actions.append(
                {
                    "action": "move-existing-card",
                    "cardId": existing_card["id"],
                    "fromListId": existing_card.get("listId"),
                    "toListId": target_list.get("id"),
                    "toList": target_list.get("name"),
                }
            )
        return {
            "dryRun": True,
            "project": {"id": project["id"], "name": project["name"]} if project else None,
            "board": {"id": board["id"], "name": board["name"]},
            "list": {"id": target_list.get("id"), "name": target_list.get("name")},
            "existingCardId": existing_card.get("id") if existing_card else None,
            "sameTitleElsewhere": [
                {"id": card["id"], "listId": card.get("listId")} for card in same_title_elsewhere
            ],
            "plannedActions": planned_actions,
        }

    card_payload = {
        "type": card_type,
        "name": existing_card['name'] if existing_card and (identity_marker or spec.get('cardId')) else title,
    }
    if description is not None:
        card_payload["description"] = description
    if due_date is not None:
        card_payload["dueDate"] = due_date
        card_payload["isDueCompleted"] = bool(spec.get("isDueCompleted", False))

    created_card = False
    updated_card = False
    if existing_card:
        card = existing_card
        if update_existing:
            update_payload = dict(card_payload)
            if card.get("type") != card_type:
                update_payload["type"] = card_type
            card = client.request("PATCH", f"/api/cards/{urllib.parse.quote(card['id'])}", update_payload)[
                "item"
            ]
            check_card_scope(card, existing_card["id"], board["id"])
            updated_card = True
        if target_list.get("id") and card.get("listId") != target_list["id"]:
            if not move_existing_to_target:
                raise SystemExit(
                    "Existing card is outside the target list; set moveExistingToTargetList=true to move it"
                )
            list_cards = [
                item
                for item in snapshot.get("included", {}).get("cards", [])
                if item.get("listId") == target_list["id"]
            ]
            card = client.request(
                "PATCH",
                f"/api/cards/{urllib.parse.quote(card['id'])}",
                {
                    "listId": target_list["id"],
                    "position": spec.get("position", max_position(list_cards) + 65536),
                },
            )["item"]
    else:
        list_cards = [
            card
            for card in snapshot.get("included", {}).get("cards", [])
            if card.get("listId") == target_list["id"]
        ]
        card_payload["position"] = spec.get("position", max_position(list_cards) + 65536)
        card = client.request(
            "POST", f"/api/lists/{urllib.parse.quote(target_list['id'])}/cards", card_payload
        )["item"]
        created_card = True

    card_id = existing_card["id"] if existing_card else card["id"]
    card_snapshot = read_card_snapshot(client, card_id, board["id"])
    task_lists = card_snapshot.get("included", {}).get("taskLists", [])
    task_list = find_exact(task_lists, "name", task_list_name)
    created_task_list = False
    if tasks and not task_list:
        task_list = client.request(
            "POST",
            f"/api/cards/{urllib.parse.quote(card['id'])}/task-lists",
            {
                "position": max_position(task_lists) + 65536,
                "name": task_list_name,
                "showOnFrontOfCard": True,
                "hideCompletedTasks": False,
            },
        )["item"]
        created_task_list = True

    created_tasks = []
    if tasks:
        card_snapshot = read_card_snapshot(client, card_id, board["id"])
        existing_tasks = [
            task
            for task in card_snapshot.get("included", {}).get("tasks", [])
            if task.get("taskListId") == task_list["id"]
        ]
        existing_names = {task.get("name") for task in existing_tasks}
        next_position = max_position(existing_tasks)
        for task_name in tasks:
            if task_name in existing_names:
                continue
            next_position += 65536
            task = client.request(
                "POST",
                f"/api/task-lists/{urllib.parse.quote(task_list['id'])}/tasks",
                {
                    "position": next_position,
                    "name": task_name,
                    "isCompleted": False,
                },
            )["item"]
            created_tasks.append(task)
            existing_names.add(task_name)

    final_card = read_card_snapshot(client, card_id, board["id"])
    final_task_lists = final_card.get("included", {}).get("taskLists", [])
    final_tasks = final_card.get("included", {}).get("tasks", [])
    final_task_list = find_exact(final_task_lists, "name", task_list_name) if tasks else None
    final_tasks_in_list = [
        task for task in final_tasks if final_task_list and task.get("taskListId") == final_task_list["id"]
    ]
    final_task_names = {task.get("name") for task in final_tasks_in_list}
    missing_tasks = [task_name for task_name in tasks if task_name not in final_task_names]

    if tasks and final_card["item"].get("type") != "project":
        raise SystemExit("Published card has tasks but is not type=project")
    if tasks and not final_task_lists:
        raise SystemExit("Published card is missing task list after create")
    if missing_tasks:
        raise SystemExit(f"Published card is missing requested tasks: {missing_tasks}")

    return {
        "ok": True,
        "dryRun": False,
        "project": {"id": project["id"], "name": project["name"]} if project else None,
        "board": {"id": board["id"], "name": board["name"]},
        "list": {"id": target_list["id"], "name": target_list.get("name")},
        "card": {
            "id": final_card["item"]["id"],
            "name": final_card["item"]["name"],
            "type": final_card["item"].get("type"),
            "created": created_card,
            "updated": updated_card,
        },
        "taskListCount": len(final_task_lists),
        "taskCount": len(final_tasks),
        "requestedTaskCount": len(tasks),
        "verifiedRequestedTaskCount": len(tasks) - len(missing_tasks),
        "missingTasks": missing_tasks,
        "sameTitleElsewhere": [
            {"id": item["id"], "listId": item.get("listId")} for item in same_title_elsewhere
        ],
        "createdBoard": created_board,
        "createdTaskList": created_task_list,
        "createdTaskCount": len(created_tasks),
    }


def requested_tasks_to_complete(spec: dict, tasks: list[dict]):
    complete_tasks = spec.get("completeTasks")
    all_tasks = bool(spec.get("allTasks", False)) or complete_tasks == "all"
    if all_tasks:
        raise SystemExit("Blanket completion is disabled; provide completeTasks names and per-name evidence")

    task_names = spec.get("taskNames")
    if task_names is None and isinstance(complete_tasks, list):
        task_names = complete_tasks
    if task_names is None:
        return []
    if not isinstance(task_names, list) or any(not isinstance(item, str) for item in task_names):
        raise SystemExit("taskNames or completeTasks must be a list of exact task-name strings")

    wanted = [item for item in task_names if item.strip()]
    missing = [name for name in wanted if not any(task.get("name") == name for task in tasks)]
    if missing:
        raise SystemExit(f"Requested tasks not found on card: {missing}")
    evidence = spec.get("evidence", {})
    if not isinstance(evidence, dict):
        raise SystemExit("evidence must map task names to verified evidence")
    for name in wanted:
        if sum(task.get("name") == name for task in tasks) != 1:
            raise SystemExit(f"Ambiguous task name: {name}")
        if not isinstance(evidence.get(name), str) or not evidence[name].strip():
            raise SystemExit(f"Missing completion evidence: {name}")
    return [task for task in tasks if task.get("name") in set(wanted)]


def comment_card(client: PlankaClient, spec: dict, dry_run: bool = False):
    text = optional_string(spec, "comment") or optional_string(spec, "text")
    if text is None or not text.strip():
        raise SystemExit("Missing comment text")
    board, snapshot, card_payload = resolve_card_reference(client, spec, dry_run)
    card = card_payload["item"]
    mode = optional_string(spec, "commentMode") or "append-once"
    if mode not in {"append-once", "always"}:
        raise SystemExit("commentMode must be append-once or always")

    comments = comments_for_card(client, card["id"])
    already_exists = comment_text_exists(comments, text)
    should_create = mode == "always" or not already_exists

    if dry_run:
        return {
            "dryRun": True,
            "action": "comment",
            "board": {"id": board.get("id"), "name": board.get("name")},
            "card": {"id": card["id"], "name": card.get("name")},
            "list": {"id": card.get("listId"), "name": list_name_for_card(snapshot, card)},
            "commentMode": mode,
            "wouldCreateComment": should_create,
            "alreadyExists": already_exists,
        }

    created_comment = None
    if should_create:
        created_comment = client.request(
            "POST",
            f"/api/cards/{urllib.parse.quote(card['id'])}/comments",
            {"text": text},
        )["item"]

    final_comments = comments_for_card(client, card["id"])
    if not comment_text_exists(final_comments, text):
        raise SystemExit("Comment verification failed: expected text was not found after write")

    return {
        "ok": True,
        "action": "comment",
        "board": {"id": board.get("id"), "name": board.get("name")},
        "card": summarize_card(client, card["id"], board["id"], include_comments=True),
        "comment": {
            "created": created_comment is not None,
            "skippedBecauseExists": created_comment is None and already_exists,
            "id": created_comment.get("id") if created_comment else None,
        },
    }


def complete_card(client: PlankaClient, spec: dict, dry_run: bool = False, *, pending=None):
    board, snapshot, card_snapshot = resolve_card_reference(client, spec, dry_run, pending=pending)
    card = card_snapshot["item"]
    card_id = card["id"]
    tasks = card_snapshot.get("included", {}).get("tasks", [])
    target_list = resolve_move_target_list(snapshot, spec)
    tasks_to_complete = requested_tasks_to_complete(spec, tasks)
    comment_text = optional_string(spec, "comment") or optional_string(spec, "text")
    if tasks_to_complete:
        evidence_text = "Completion evidence:\n" + "\n".join(
            f"- {task['name']}: {spec['evidence'][task['name']]}" for task in tasks_to_complete)
        comment_text = (comment_text + "\n\n" if comment_text else "") + evidence_text
    comment_mode = optional_string(spec, "commentMode") or "append-once"
    if comment_text and comment_mode not in {"append-once", "always"}:
        raise SystemExit("commentMode must be append-once or always")

    actions = []
    if target_list:
        actions.append(
            {
                "action": "move-card",
                "needed": card.get("listId") != target_list["id"],
                "fromListId": card.get("listId"),
                "fromList": list_name_for_card(snapshot, card),
                "toListId": target_list["id"],
                "toList": target_list.get("name"),
            }
        )
    if tasks_to_complete:
        actions.append(
            {
                "action": "complete-tasks",
                "taskCount": len(tasks_to_complete),
                "alreadyCompletedCount": sum(1 for task in tasks_to_complete if task.get("isCompleted")),
            }
        )
    if comment_text:
        comments = [] if dry_run and pending else comments_for_card(client, card["id"])
        actions.append(
            {
                "action": "comment",
                "commentMode": comment_mode,
                "alreadyExists": comment_text_exists(comments, comment_text),
            }
        )

    if dry_run:
        return {
            "dryRun": True,
            "action": "complete-card",
            **({"dependsOnCreateStep": pending["index"]} if pending else {}),
            "board": {"id": board.get("id"), "name": board.get("name")},
            "card": {
                "id": card["id"],
                "name": card.get("name"),
                "listId": card.get("listId"),
                "list": list_name_for_card(snapshot, card),
            },
            "plannedActions": actions,
        }

    changed_tasks = []
    for task in tasks_to_complete:
        if task.get("isCompleted"):
            continue
        changed = client.request(
            "PATCH",
            f"/api/tasks/{urllib.parse.quote(task['id'])}",
            {"isCompleted": True},
        )["item"]
        changed_tasks.append(changed)

    moved = False
    if target_list and card.get("listId") != target_list["id"]:
        list_cards = [
            item
            for item in snapshot.get("included", {}).get("cards", [])
            if item.get("listId") == target_list["id"]
        ]
        card = client.request(
            "PATCH",
            f"/api/cards/{urllib.parse.quote(card['id'])}",
            {
                "listId": target_list["id"],
                "position": spec.get("position", max_position(list_cards) + 65536),
            },
        )["item"]
        check_card_scope(card, card_id, board["id"])
        moved = True

    comment_result = None
    if comment_text:
        comment_spec = dict(spec)
        comment_spec["cardId"] = card_id
        comment_spec["boardId"] = board["id"]
        comment_spec["comment"] = comment_text
        comment_result = comment_card(client, comment_spec, dry_run=False)["comment"]

    final_card_payload = read_card_snapshot(client, card_id, board["id"])
    final_card = final_card_payload["item"]
    final_tasks = final_card_payload.get("included", {}).get("tasks", [])
    final_task_by_id = {task["id"]: task for task in final_tasks}
    incomplete_requested = [
        task.get("name")
        for task in tasks_to_complete
        if not final_task_by_id.get(task["id"], {}).get("isCompleted")
    ]
    if incomplete_requested:
        raise SystemExit(f"Task completion verification failed: {incomplete_requested}")
    if target_list and final_card.get("listId") != target_list["id"]:
        raise SystemExit("Card move verification failed: card is not in target list after write")

    return {
        "ok": True,
        "action": "complete-card",
        "board": {"id": board.get("id"), "name": board.get("name")},
        "card": summarize_card(client, card_id, board["id"], include_comments=bool(comment_text)),
        "moved": moved,
        "completedTaskCount": len(changed_tasks),
        "requestedTaskCount": len(tasks_to_complete),
        "comment": comment_result,
    }


def remember_planned_publish(planned, key, operation, result, index):
    """Track only new cards with a stable key on an already resolved board."""
    if not key[0] or not key[1] or result["existingCardId"] is not None:
        return
    list_id = result["list"]["id"]
    if key in planned:
        prior = planned[key]
        if prior["listId"] != list_id and not operation.get("moveExistingToTargetList"):
            raise SystemExit("Planned card is outside the target list")
        prior["listId"] = list_id
        result["dependsOnCreateStep"] = prior["index"]
        for action in result["plannedActions"]:
            if action["action"] == "create-card":
                action["action"] = "reuse-card" if operation.get("noUpdateExisting") else "update-card"
    else:
        planned[key] = {"index": index, "title": operation["title"], "listId": list_id, "tasks": set()}
    # Repeating a name in one checklist is idempotent. The same name across
    # different checklists remains ambiguous for evidence-based completion.
    for name in ensure_list_of_strings(operation, "tasks"):
        planned[key]["tasks"].add((operation.get("taskList") or "Tasks", name))


def plan_failure(dry_run, results, index, action, exc):
    return {
        "ok": False,
        "dryRun": dry_run,
        "completedSteps": results,
        "failedStep": {"index": index, "action": action, "error": summarize_error(exc)},
    }


def apply_plan(client: PlankaClient, spec: dict, dry_run: bool = False):
    if not isinstance(spec, dict):
        raise SystemExit("Plan spec must be a JSON object")
    operations = spec.get("operations")
    if not isinstance(operations, list):
        raise SystemExit("Plan spec requires an operations array")

    metadata = spec.get("metadata", {})
    if not isinstance(metadata, dict) or not isinstance(metadata.get("flow", {}), dict):
        raise SystemExit("Plan metadata and flow must be objects")
    board_id = require_string(metadata, "boardId") if "boardId" in metadata else None
    if "boardId" in spec:
        target = require_string(spec, "boardId")
        if board_id and target != board_id:
            raise SystemExit("Plan boardId conflicts with metadata.boardId")
        board_id = target
    flow = metadata.get("flow", {})
    expected_source = flow.get("policySource")
    if expected_source is not None:
        board_id = require_string(metadata, "boardId")
        fresh = read_board_snapshot(client, board_id)
        try:
            actual = read_board_policy(fresh)
        except PolicyError as exc:
            raise SystemExit(str(exc)) from exc
        if actual["policySource"] != expected_source:
            raise SystemExit("Shared WIP policy changed; refresh, recompile and preview again")
        if expected_source.get("kind") == "planka-card" and wip_count(fresh, expected_source) != flow["wipBefore"]:
            raise SystemExit("Live WIP changed; refresh, recompile and preview again")
    # Reject conflicting destinations before the first write. Legacy plans may
    # omit metadata, so bind them to their first explicit board or existing card.
    for index, operation in enumerate(operations):
        if not isinstance(operation, dict):
            return plan_failure(dry_run, [], index, None, SystemExit("Each operation must be a JSON object"))
        try:
            if "boardId" in operation:
                target = require_string(operation, "boardId")
                if board_id and target != board_id:
                    raise SystemExit("Operation boardId conflicts with plan boardId")
                board_id = target
        except SystemExit as exc:
            return plan_failure(dry_run, [], index, operation.get("action"), exc)

    if len(operations) > 1:
        checked = set()
        planned_board = None
        for index, operation in enumerate(operations):
            try:
                card_id = optional_string(operation, "cardId")
                if card_id and card_id not in checked:
                    card = read_card_snapshot(client, card_id, board_id)["item"]
                    board_id = card["boardId"]
                    checked.add(card_id)
                if operation.get("board"):
                    scoped = {**operation, "boardId": board_id}
                    _, board, _, _ = resolve_project_and_board(
                        client, scoped, dry_run=True, allow_create=operation.get("action") == "publish-card")
                    board_id = board["id"]
                    if not board_id:
                        destination = (board["projectId"], board["name"])
                        if planned_board and planned_board != destination:
                            raise SystemExit("Plan cannot create multiple boards")
                        planned_board = destination
                if planned_board and board_id:
                    raise SystemExit("Plan cannot target both new and existing boards")
            except (PlankaError, SystemExit, OSError) as exc:
                return plan_failure(dry_run, [], index, operation.get("action"), exc)

    results = []
    planned = {}
    for index, operation in enumerate(operations):
        try:
            action = require_string(operation, "action")
            if board_id:
                operation = {**operation, "boardId": board_id}
            work_key = optional_string(operation, "workItemKey")
            if action == "publish-card":
                result = publish_card(
                    client,
                    operation,
                    dry_run=dry_run,
                    update_existing=not bool(operation.get("noUpdateExisting", False)),
                )
                if dry_run:
                    remember_planned_publish(planned, (result["board"]["id"], work_key), operation, result, index)
            elif action == "complete-card":
                pending = None if operation.get("cardId") else planned.get((board_id, work_key))
                result = complete_card(client, operation, dry_run=dry_run, pending=pending)
            elif action == "comment":
                result = comment_card(client, operation, dry_run=dry_run)
            else:
                raise SystemExit(f"Unsupported plan operation: {action}")
            board_id = board_id or result["board"]["id"]
            results.append({"index": index, "action": action, "result": result})
        except (PlankaError, SystemExit, OSError, ValueError, KeyError, TypeError) as exc:
            return plan_failure(dry_run, results, index, operation.get("action"), exc)

    return {
        "ok": True,
        "dryRun": dry_run,
        "steps": results,
    }


def set_board_policy(client, spec, dry_run=False):
    board_id = require_string(spec, "boardId")
    snapshot = read_board_snapshot(client, board_id)
    try:
        policy = validate_policy(spec.get("policy"), snapshot)
        cards = policy_cards(snapshot)
        if len(cards) > 1:
            raise PolicyError("Multiple policy cards; resolve duplicates before updating")
        existing = cards[0] if cards else None
        if existing:
            reject_linked_card(existing)
        description = render_policy(policy, existing.get("description") or "" if existing else "")
    except PolicyError as exc:
        raise SystemExit(str(exc)) from exc
    list_id = existing["listId"] if existing else require_string(spec, "listId")
    if not any(item.get("id") == list_id for item in snapshot.get("included", {}).get("lists", [])):
        raise SystemExit("Policy destination list must already exist on this board")
    preview = {"boardId": board_id, "cardId": existing["id"] if existing else None,
               "listId": list_id, "policy": policy, "description": description}
    if dry_run:
        return {"dryRun": True, **preview}
    if existing:
        client.request("PATCH", f"/api/cards/{urllib.parse.quote(existing['id'])}", {"description": description})
    else:
        client.request("POST", f"/api/lists/{urllib.parse.quote(list_id)}/cards",
                       {"name": TITLE, "description": description, "type": "project", "position": 65536})
    actual = read_board_policy(read_board_snapshot(client, board_id))
    expected_ids = policy["wipListIds"]
    if actual["wipLimit"] != policy["wipLimit"] or actual["policySource"].get("wipListIds") != expected_ids:
        raise SystemExit("Shared policy verification failed")
    return {"ok": True, **actual}


def cmd_policy_read(args):
    client = make_client()
    try:
        print_json(read_board_policy(read_board_snapshot(client, args.board_id)))
    except PolicyError as exc:
        raise SystemExit(str(exc)) from exc


def cmd_policy_set(args):
    print_json(set_board_policy(make_client(dry_run=args.dry_run), load_json_arg(args), args.dry_run))


def cmd_whoami(args):
    client = make_client()
    user_id = decode_jwt_subject(client.token)
    result = {"tokenReceived": bool(client.token), "userId": user_id}
    if user_id:
        try:
            result["user"] = client.request("GET", f"/api/users/{urllib.parse.quote(user_id)}")
        except PlankaError as exc:
            result["userLookup"] = {"status": exc.status, "body": exc.body}
    print_json(result)


def cmd_projects(args):
    client = make_client()
    print_json(client.request("GET", "/api/projects"))


def cmd_board(args):
    client = make_client()
    print_json(client.request("GET", f"/api/boards/{args.board_id}"))


def cmd_cards(args):
    client = make_client()
    print_json(client.request("GET", f"/api/lists/{args.list_id}/cards"))


def cmd_create_list(args):
    client = make_client()
    payload = {"type": args.type, "position": args.position, "name": args.name}
    print_json(client.request("POST", f"/api/boards/{args.board_id}/lists", payload))


def cmd_create_card(args):
    client = make_client()
    payload = {"type": args.type, "name": args.name}
    if args.position is not None:
        payload["position"] = args.position
    else:
        cards_payload = client.request("GET", f"/api/lists/{urllib.parse.quote(args.list_id)}/cards")
        payload["position"] = max_position(cards_payload.get("items", [])) + 65536
    if args.description is not None:
        payload["description"] = args.description
    if args.due_date is not None:
        payload["dueDate"] = args.due_date
    print_json(client.request("POST", f"/api/lists/{args.list_id}/cards", payload))


def cmd_update_card(args):
    client = make_client()
    payload = {}
    for cli_name, api_name in [
        ("board_id", "boardId"),
        ("list_id", "listId"),
        ("position", "position"),
        ("name", "name"),
        ("description", "description"),
        ("due_date", "dueDate"),
        ("is_due_completed", "isDueCompleted"),
        ("is_subscribed", "isSubscribed"),
    ]:
        value = getattr(args, cli_name)
        if value is not None:
            payload[api_name] = value
    if not payload:
        raise SystemExit("No card update fields were provided")
    print_json(client.request("PATCH", f"/api/cards/{args.card_id}", payload))


def cmd_move_card(args):
    client = make_client()
    payload = {"listId": args.list_id, "position": args.position}
    if args.board_id:
        payload["boardId"] = args.board_id
    print_json(client.request("PATCH", f"/api/cards/{args.card_id}", payload))


def cmd_comment(args):
    client = make_client(dry_run=args.dry_run)
    if args.file or args.stdin:
        spec = load_json_arg(args)
    else:
        if not args.card_id:
            raise SystemExit("Provide --card-id or a JSON spec with --file/--stdin")
        if args.text is None:
            raise SystemExit("Provide --text or a JSON spec with --file/--stdin")
        spec = {
            "cardId": args.card_id,
            "comment": args.text,
            "commentMode": "append-once" if args.skip_if_exists else "always",
        }
    print_json(comment_card(client, spec, dry_run=args.dry_run))


def cmd_publish_card(args):
    client = make_client(dry_run=args.dry_run)
    spec = load_json_arg(args)
    print_json(publish_card(client, spec, dry_run=args.dry_run, update_existing=not args.no_update_existing))


def cmd_complete_card(args):
    client = make_client(dry_run=args.dry_run)
    spec = load_json_arg(args)
    print_json(complete_card(client, spec, dry_run=args.dry_run))


def cmd_apply_plan(args):
    try:
        result = apply_plan(make_client(dry_run=args.dry_run), load_json_arg(args), dry_run=args.dry_run)
    except (PlankaError, SystemExit, OSError, ValueError, KeyError, TypeError) as exc:
        result = plan_failure(args.dry_run, [], None, "preflight", exc)
    print_json(result)
    return 0 if result["ok"] else 1


def cmd_ensure_project_managers(args):
    client = make_client()
    spec = load_json_arg(args)
    print_json(ensure_project_managers(client, spec))


def cmd_raw(args):
    client = make_client()
    payload = load_optional_json_payload(args)
    print_json(client.request(args.method, args.path, payload))


def build_parser():
    parser = argparse.ArgumentParser(description="PLANKA REST API helper")
    sub = parser.add_subparsers(required=True)
    from planka_editions import register_commands
    register_commands(sub, make_client, print_json, load_json_arg)

    p = sub.add_parser("policy-read")
    p.add_argument("--board-id", required=True)
    p.set_defaults(func=cmd_policy_read)
    p = sub.add_parser("policy-set")
    p.add_argument("--file")
    p.add_argument("--stdin", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_policy_set)

    p = sub.add_parser("whoami")
    p.set_defaults(func=cmd_whoami)

    p = sub.add_parser("projects")
    p.set_defaults(func=cmd_projects)

    p = sub.add_parser("board")
    p.add_argument("--board-id", required=True)
    p.set_defaults(func=cmd_board)

    p = sub.add_parser("cards")
    p.add_argument("--list-id", required=True)
    p.set_defaults(func=cmd_cards)

    p = sub.add_parser("create-list")
    p.add_argument("--board-id", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--type", default="active", choices=["active", "closed"])
    p.add_argument("--position", type=float, default=65536)
    p.set_defaults(func=cmd_create_list)

    p = sub.add_parser("create-card")
    p.add_argument("--list-id", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--type", default="project", choices=["project", "story"])
    p.add_argument("--position", type=float)
    p.add_argument("--description")
    p.add_argument("--due-date")
    p.set_defaults(func=cmd_create_card)

    p = sub.add_parser("update-card")
    p.add_argument("--card-id", required=True)
    p.add_argument("--board-id")
    p.add_argument("--list-id")
    p.add_argument("--position", type=float)
    p.add_argument("--name")
    p.add_argument("--description")
    p.add_argument("--due-date")
    p.add_argument("--is-due-completed", type=lambda v: v.lower() == "true")
    p.add_argument("--is-subscribed", type=lambda v: v.lower() == "true")
    p.set_defaults(func=cmd_update_card)

    p = sub.add_parser("move-card")
    p.add_argument("--card-id", required=True)
    p.add_argument("--list-id", required=True)
    p.add_argument("--position", type=float, required=True)
    p.add_argument("--board-id")
    p.set_defaults(func=cmd_move_card)

    p = sub.add_parser("comment")
    p.add_argument("--card-id")
    p.add_argument("--text")
    p.add_argument("--file", help="UTF-8 JSON comment spec")
    p.add_argument("--stdin", action="store_true", help="Read UTF-8 JSON comment spec from stdin")
    p.add_argument("--dry-run", action="store_true", help="Resolve the target and duplicate status only")
    p.add_argument("--skip-if-exists", action="store_true", help="Skip creating a duplicate exact comment")
    p.set_defaults(func=cmd_comment)

    p = sub.add_parser("publish-card")
    p.add_argument("--file", help="UTF-8 JSON publish spec")
    p.add_argument("--stdin", action="store_true", help="Read UTF-8 JSON publish spec from stdin")
    p.add_argument("--dry-run", action="store_true", help="Resolve targets and show planned writes only")
    p.add_argument(
        "--no-update-existing",
        action="store_true",
        help="Do not update an existing card with the same title; still avoids duplicate tasks",
    )
    p.set_defaults(func=cmd_publish_card)

    p = sub.add_parser("complete-card")
    p.add_argument("--file", help="UTF-8 JSON complete-card spec")
    p.add_argument("--stdin", action="store_true", help="Read UTF-8 JSON complete-card spec from stdin")
    p.add_argument("--dry-run", action="store_true", help="Resolve targets and show planned writes only")
    p.set_defaults(func=cmd_complete_card)

    p = sub.add_parser("apply-plan")
    p.add_argument("--file", help="UTF-8 JSON ordered operation plan")
    p.add_argument("--stdin", action="store_true", help="Read UTF-8 JSON ordered operation plan from stdin")
    p.add_argument("--dry-run", action="store_true", help="Resolve all operations without modifying PLANKA")
    p.set_defaults(func=cmd_apply_plan)

    p = sub.add_parser("ensure-project-managers")
    p.add_argument("--file", help="UTF-8 JSON spec")
    p.add_argument("--stdin", action="store_true", help="Read UTF-8 JSON spec from stdin")
    p.set_defaults(func=cmd_ensure_project_managers)

    p = sub.add_parser("raw")
    p.add_argument("--method", required=True)
    p.add_argument("--path", required=True)
    p.add_argument("--data")
    p.add_argument("--file", help="UTF-8 JSON request body")
    p.add_argument("--stdin", action="store_true", help="Read UTF-8 JSON request body from stdin")
    p.set_defaults(func=cmd_raw)

    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args) or 0
    except PlankaError as exc:
        print_json({"status": exc.status, "error": str(exc), "body": exc.body})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
