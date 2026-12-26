#!/usr/bin/env python3
"""Audit the structural integrity of a local research and operations knowledge base."""

from __future__ import annotations

import argparse
from collections import deque
import csv
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from functools import lru_cache
import json
from pathlib import Path
import re
import sys
from typing import Iterable


# Keep these path checks identical in the three independently installed scanners.
def seadrive_roots() -> set[Path]:
    """Identify SeaDrive and Linux bind aliases without querying the mounts."""
    roots = {Path.home().resolve() / "SeaDrive"}
    if sys.platform.startswith("linux"):
        mounts = []
        devices = set()
        with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as info:
            for line in info:
                before, after = line.split(" - ", 1)
                device, _, target = before.split()[2:5]
                fs, source = after.split()[:2]
                mount = Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), target))
                mounts.append((device, mount))
                if mount in roots or "seadrive" in (fs + " " + source).lower():
                    devices.add(device)
        roots.update(mount for device, mount in mounts if device in devices)
    return roots


def is_link(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def checked_path(value: str, blocked: set[Path]) -> Path:
    """Resolve explicit paths one link at a time, stopping before a blocked mount."""
    if not value:
        raise ValueError("Expected a non-empty path")
    path = Path(value).expanduser().absolute()
    current = Path(path.anchor)
    pending = deque(path.parts[1:])
    links = 0
    while pending:
        part = pending.popleft()
        if part == "..":
            current = current.parent
            continue
        child = current / part
        if child in blocked:
            raise ValueError(f"SeaDrive is excluded from scanning: {child}")
        if is_link(child):
            links += 1
            if links > 40:
                raise ValueError(f"Too many symbolic links: {value}")
            target = child.readlink()
            if target.is_absolute():
                current = Path(target.anchor)
                target = target.relative_to(current)
            pending.extendleft(reversed(target.parts))
        else:
            current = child
    return current


ID_PATTERN = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
URL_PATTERN = re.compile(r"^[a-z][a-z0-9+.-]*://", re.IGNORECASE)
SRC_ID_PATTERN = re.compile(r"\bSRC-[0-9]+\b")
MARKDOWN_LINK_PATTERN = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
SOURCE_PATH_EXTENSIONS = (
    ".md",
    ".csv",
    ".txt",
    ".pdf",
    ".json",
    ".yaml",
    ".yml",
    ".py",
    ".ps1",
    ".sh",
    ".html",
    ".png",
    ".jpg",
    ".jpeg",
    ".xlsx",
    ".docx",
)
PROSE_PUNCTUATION = "、；，。（）【】《》"

REQUIRED_PATHS = (
    "README.md",
    "catalog/entities.csv",
    "catalog/projects.csv",
    "catalog/relations.csv",
    "catalog/vocabulary.md",
    "domains",
    "knowledge",
    "projects",
    "sources",
    "templates",
    "inbox",
    "archive",
)

CSV_HEADERS = {
    "catalog/entities.csv": {
        "entity_id",
        "type",
        "subtype",
        "name",
        "status",
        "canonical_path",
        "evidence_path",
        "created_at",
        "verified_at",
        "updated_at",
    },
    "catalog/projects.csv": {
        "project_id",
        "project_kind",
        "area",
        "objective",
        "owner",
        "started_at",
        "target_end",
        "ended_at",
        "updated_at",
    },
    "catalog/relations.csv": {
        "from_id",
        "relation",
        "to_id",
        "context",
        "evidence_path",
        "valid_from",
        "valid_to",
        "updated_at",
    },
}

DATE_FIELDS = {
    "created_at",
    "verified_at",
    "updated_at",
    "started_at",
    "target_end",
    "ended_at",
    "valid_from",
    "valid_to",
}

ACTIVE_STATUSES = {"active", "available", "in_use", "maintenance", "validated"}
KNOWN_STATUSES = ACTIVE_STATUSES | {
    "planned",
    "blocked",
    "completed",
    "cancelled",
    "retired",
    "lost",
    "inactive",
    "unknown",
    "draft",
    "candidate",
    "deprecated",
    "archived",
}

KNOWN_RELATIONS = {
    "uses",
    "produces",
    "applies",
    "derived_from",
    "supports",
    "contradicts",
    "part_of",
    "instance_of",
    "located_at",
    "owned_by",
    "supersedes",
    "related_to",
}


@dataclass(frozen=True)
class Issue:
    severity: str
    code: str
    path: str
    message: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Audit a long-term local knowledge base")
    parser.add_argument("root", type=Path, help="Knowledge-base root directory")
    parser.add_argument(
        "--stale-days",
        type=int,
        default=180,
        help="Warn when active facts have not been verified for this many days",
    )
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    return parser.parse_args()


def add(issues: list[Issue], severity: str, code: str, path: str, message: str) -> None:
    issues.append(Issue(severity, code, path.replace("\\", "/"), message))


def read_csv(
    root: Path, relative: str, issues: list[Issue]
) -> list[dict[str, str]]:
    path = root / relative
    if not path.is_file():
        return []
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            headers = set(reader.fieldnames or [])
            missing = CSV_HEADERS[relative] - headers
            if missing:
                add(
                    issues,
                    "error",
                    "missing-csv-columns",
                    relative,
                    "Missing columns: " + ", ".join(sorted(missing)),
                )
            return [
                {key: (value or "").strip() for key, value in row.items() if key is not None}
                for row in reader
            ]
    except (OSError, csv.Error, UnicodeError) as exc:
        add(issues, "error", "unreadable-csv", relative, str(exc))
        return []


def valid_relative_path(root: Path, value: str) -> tuple[bool, str]:
    if not value or URL_PATTERN.match(value):
        return True, ""
    candidate = Path(value)
    if candidate.is_absolute():
        return False, "Path must be relative to the knowledge-base root"
    try:
        resolved = checked_path(str(root / candidate), scan_roots())
    except (OSError, ValueError) as exc:
        return False, str(exc)
    try:
        resolved.relative_to(root.resolve(strict=False))
    except ValueError:
        return False, "Path escapes the knowledge-base root"
    if not resolved.exists():
        return False, "Path does not exist"
    return True, ""


def check_date(
    issues: list[Issue], relative: str, row_number: int, field: str, value: str
) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        add(
            issues,
            "error",
            "invalid-date",
            relative,
            f"Row {row_number}, {field}={value!r} is not YYYY-MM-DD",
        )
        return None


def parse_frontmatter(path: Path) -> dict[str, str] | None:
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        return None
    if not lines or lines[0].strip() != "---":
        return None
    values: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return values
        if not line or line[0].isspace() or ":" not in line:
            continue
        key, value = line.split(":", 1)
        values[key.strip()] = value.strip().strip('"\'')
    return None


scan_roots = lru_cache(maxsize=1)(seadrive_roots)


def markdown_files(root: Path) -> Iterable[Path]:
    # Recursive roots were checked for nested mounts before discovery.
    for path in root.rglob("*.md"):
        if not is_link(path) and path.is_file():
            yield path


def check_markdown(
    root: Path, issues: list[Issue], entity_ids: dict[str, dict[str, str]]
) -> None:
    knowledge_root = root / "knowledge"
    if knowledge_root.is_dir():
        for path in markdown_files(knowledge_root):
            if path.name.casefold() in {"readme.md", "index.md"}:
                continue
            relative = path.relative_to(root).as_posix()
            metadata = parse_frontmatter(path)
            if metadata is None:
                add(issues, "warning", "missing-frontmatter", relative, "Knowledge note has no readable YAML front matter")
                continue
            for field in ("id", "title", "kind", "status", "updated_at"):
                if not metadata.get(field):
                    add(issues, "warning", "missing-metadata", relative, f"Missing metadata field: {field}")
            note_id = metadata.get("id", "")
            if note_id and note_id not in entity_ids:
                add(issues, "warning", "knowledge-without-entity", relative, f"{note_id} is not registered in entities.csv")
            if "sources" not in metadata:
                add(issues, "warning", "missing-sources-field", relative, "Knowledge note should declare sources, even when the list is empty")


def front_matter_lines(path: Path) -> list[str] | None:
    """Return the lines between the two leading front-matter fences, if any."""
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        return None
    if not lines or lines[0].strip() != "---":
        return None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return lines[1:index]
    return None


def parse_sources(path: Path) -> list[str]:
    """Read the front-matter `sources` value, supporting inline and block lists."""
    lines = front_matter_lines(path)
    if lines is None:
        return []
    items: list[str] = []
    in_sources = False
    for line in lines:
        if not in_sources and line.startswith("sources:"):
            value = line.split(":", 1)[1].strip()
            if value.startswith("[") and "]" in value:
                inner = value[1:value.rfind("]")]
                items.extend(
                    part.strip().strip("\"'") for part in inner.split(",") if part.strip()
                )
            elif value:
                items.append(value.strip().strip("\"'"))
            in_sources = True
            continue
        if in_sources:
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("-") or line[:1].isspace():
                if stripped.startswith("-"):
                    stripped = stripped[1:].strip()
                stripped = stripped.strip().strip("\"'")
                if stripped:
                    items.append(stripped)
                continue
            in_sources = False
    return items


def check_note_ids(root: Path, issues: list[Issue]) -> None:
    """Report markdown front-matter IDs used by more than one file."""
    by_id: dict[str, list[str]] = {}
    for path in sorted(markdown_files(root)):
        relative = path.relative_to(root).as_posix()
        if relative.startswith("templates/"):
            continue  # templates carry placeholder IDs such as EQ-0001
        lines = front_matter_lines(path)
        if lines is None:
            continue
        note_id = ""
        for line in lines:
            if line.startswith("id:"):
                note_id = line.split(":", 1)[1].strip().strip("\"'")
                break
        if note_id:
            by_id.setdefault(note_id, []).append(relative)
    for note_id, paths in sorted(by_id.items()):
        if len(paths) > 1:
            add(
                issues,
                "error",
                "duplicate-note-id",
                paths[0],
                f"Note ID {note_id!r} appears in multiple files: " + ", ".join(paths),
            )


def check_sources(
    root: Path, issues: list[Issue], entity_ids: dict[str, dict[str, str]]
) -> None:
    """Check that referenced SRC records and local source targets exist.

    Source targets may live outside the knowledge-base root (for example shared
    workspace documents), so only existence is checked, not containment.
    """
    for path in sorted(markdown_files(root)):
        relative = path.relative_to(root).as_posix()
        if relative.startswith("templates/"):
            continue
        items = parse_sources(path)
        if not items:
            continue
        seen: set[tuple[str, str]] = set()
        for item in items:
            if URL_PATTERN.match(item.strip()):
                continue
            source_ids = SRC_ID_PATTERN.findall(item)
            for source_id in source_ids:
                if source_id not in entity_ids:
                    key = ("record", source_id)
                    if key not in seen:
                        seen.add(key)
                        add(
                            issues,
                            "warning",
                            "missing-source-record",
                            relative,
                            f"Referenced source {source_id} is not registered in entities.csv",
                        )
            targets: list[str] = []
            for match in MARKDOWN_LINK_PATTERN.finditer(item):
                target = match.group(1).strip().strip("<>")
                if target:
                    targets.append(target)
            for token in item.split():
                candidate = token.strip("`\"'()（）【】《》")
                if not candidate.startswith(("./", "../")):
                    continue
                if not candidate.lower().endswith(SOURCE_PATH_EXTENSIONS):
                    continue
                if any(character in candidate for character in PROSE_PUNCTUATION):
                    continue
                targets.append(candidate)
            for target in targets:
                if URL_PATTERN.match(target) or target.startswith(("#", "mailto:", "tel:")):
                    continue
                clean_target = target.split("#", 1)[0].strip()
                if not clean_target:
                    continue
                key = ("target", target)
                if key in seen:
                    continue
                seen.add(key)
                try:
                    resolved = checked_path(str(path.parent / clean_target), scan_roots())
                except (ValueError, OSError) as exc:
                    add(issues, "warning", "unchecked-source-target", relative, str(exc))
                    continue
                if not resolved.exists():
                    add(
                        issues,
                        "warning",
                        "missing-source-target",
                        relative,
                        f"Source target does not exist: {target}",
                    )


def audit(root: Path, stale_days: int) -> tuple[list[Issue], dict[str, int]]:
    issues: list[Issue] = []
    counts = {"entities": 0, "projects": 0, "relations": 0}

    # Refuse incomplete audits when either recursive root contains a network mount.
    scan_roots.cache_clear()
    try:
        blocked = scan_roots()
        root = checked_path(str(root), blocked)
        for start in (root, checked_path(str(root / 'knowledge'), blocked)):
            if any(start in mount.parents for mount in blocked):
                raise ValueError(f"Refusing to search a parent of SeaDrive: {start}")
        for relative in REQUIRED_PATHS:
            checked_path(str(root / relative), blocked)
    except (ValueError, OSError) as exc:
        add(issues, "error", "restricted-scan", str(root), str(exc))
        return issues, counts

    if not root.is_dir():
        add(issues, "error", "missing-root", str(root), "Knowledge-base root is not a directory")
        return issues, counts

    for relative in REQUIRED_PATHS:
        if not (root / relative).exists():
            add(issues, "error", "missing-required-path", relative, "Required path is missing")

    entities = read_csv(root, "catalog/entities.csv", issues)
    projects = read_csv(root, "catalog/projects.csv", issues)
    relations = read_csv(root, "catalog/relations.csv", issues)
    counts.update(entities=len(entities), projects=len(projects), relations=len(relations))

    entity_ids: dict[str, dict[str, str]] = {}
    stale_before = date.today() - timedelta(days=max(stale_days, 0))

    for row_number, row in enumerate(entities, start=2):
        entity_id = row.get("entity_id", "")
        if not entity_id:
            add(issues, "error", "missing-id", "catalog/entities.csv", f"Row {row_number} has no entity_id")
            continue
        if not ID_PATTERN.fullmatch(entity_id):
            add(issues, "warning", "unusual-id", "catalog/entities.csv", f"Row {row_number} has unusual ID {entity_id!r}")
        if entity_id in entity_ids:
            add(issues, "error", "duplicate-id", "catalog/entities.csv", f"Duplicate entity_id: {entity_id}")
        entity_ids[entity_id] = row

        if not row.get("type") or not row.get("name"):
            add(issues, "error", "missing-identity-field", "catalog/entities.csv", f"Row {row_number} requires type and name")
        if not row.get("canonical_path"):
            add(issues, "error", "missing-canonical-path", "catalog/entities.csv", f"{entity_id} has no canonical_path")
        status = row.get("status", "")
        if status and status not in KNOWN_STATUSES:
            add(issues, "warning", "unknown-status", "catalog/entities.csv", f"Row {row_number} uses undeclared status {status!r}")

        for field in DATE_FIELDS & row.keys():
            parsed = check_date(issues, "catalog/entities.csv", row_number, field, row.get(field, ""))
            if field == "verified_at" and parsed and status in ACTIVE_STATUSES and parsed < stale_before:
                add(issues, "warning", "stale-verification", "catalog/entities.csv", f"{entity_id} was last verified on {parsed.isoformat()}")

        for field in ("canonical_path", "evidence_path"):
            value = row.get(field, "")
            valid, message = valid_relative_path(root, value)
            if not valid:
                severity = "error" if field == "canonical_path" else "warning"
                add(issues, severity, "invalid-path", "catalog/entities.csv", f"{entity_id} {field}: {message} ({value})")

    project_ids: set[str] = set()
    for row_number, row in enumerate(projects, start=2):
        project_id = row.get("project_id", "")
        if not project_id:
            add(issues, "error", "missing-project-id", "catalog/projects.csv", f"Row {row_number} has no project_id")
            continue
        if project_id in project_ids:
            add(issues, "error", "duplicate-project-id", "catalog/projects.csv", f"Duplicate project_id: {project_id}")
        project_ids.add(project_id)
        entity = entity_ids.get(project_id)
        if entity is None:
            add(issues, "error", "project-without-entity", "catalog/projects.csv", f"{project_id} is not registered in entities.csv")
        elif entity.get("type") != "project":
            add(issues, "error", "wrong-project-type", "catalog/entities.csv", f"{project_id} must have type=project")
        else:
            canonical = entity.get("canonical_path", "")
            if canonical:
                project_file = root / canonical / "PROJECT.md"
                if not project_file.is_file():
                    add(issues, "error", "missing-project-entry", project_file.relative_to(root).as_posix(), f"{project_id} has no PROJECT.md")
                else:
                    metadata = parse_frontmatter(project_file)
                    if metadata is None:
                        add(issues, "warning", "missing-frontmatter", project_file.relative_to(root).as_posix(), "PROJECT.md has no readable front matter")
                    elif metadata.get("id") != project_id:
                        add(issues, "error", "project-id-mismatch", project_file.relative_to(root).as_posix(), f"Front matter ID does not match {project_id}")
                    elif metadata.get("status") and metadata.get("status") != entity.get("status"):
                        add(issues, "warning", "project-status-drift", project_file.relative_to(root).as_posix(), f"PROJECT.md status differs from entities.csv for {project_id}")

        for field in DATE_FIELDS & row.keys():
            check_date(issues, "catalog/projects.csv", row_number, field, row.get(field, ""))

    relation_keys: set[tuple[str, str, str, str, str, str]] = set()
    for row_number, row in enumerate(relations, start=2):
        from_id = row.get("from_id", "")
        to_id = row.get("to_id", "")
        relation = row.get("relation", "")
        if not from_id or not to_id or not relation:
            add(issues, "error", "incomplete-relation", "catalog/relations.csv", f"Row {row_number} requires from_id, relation, and to_id")
            continue
        if relation not in KNOWN_RELATIONS:
            add(issues, "warning", "unknown-relation", "catalog/relations.csv", f"Row {row_number} uses undeclared relation {relation!r}")
        if from_id not in entity_ids:
            add(issues, "error", "missing-relation-endpoint", "catalog/relations.csv", f"Row {row_number}: unknown from_id {from_id}")
        if to_id not in entity_ids:
            add(issues, "error", "missing-relation-endpoint", "catalog/relations.csv", f"Row {row_number}: unknown to_id {to_id}")
        key = (
            from_id,
            relation,
            to_id,
            row.get("context", ""),
            row.get("valid_from", ""),
            row.get("valid_to", ""),
        )
        if key in relation_keys:
            add(issues, "warning", "duplicate-relation", "catalog/relations.csv", f"Row {row_number} duplicates an existing relation")
        relation_keys.add(key)

        valid, message = valid_relative_path(root, row.get("evidence_path", ""))
        if not valid:
            add(issues, "warning", "invalid-evidence-path", "catalog/relations.csv", f"Row {row_number}: {message}")
        for field in DATE_FIELDS & row.keys():
            check_date(issues, "catalog/relations.csv", row_number, field, row.get(field, ""))

    check_markdown(root, issues, entity_ids)
    check_note_ids(root, issues)
    check_sources(root, issues, entity_ids)
    return issues, counts


def print_text(root: Path, issues: Iterable[Issue], counts: dict[str, int]) -> None:
    issue_list = list(issues)
    errors = sum(issue.severity == "error" for issue in issue_list)
    warnings = sum(issue.severity == "warning" for issue in issue_list)
    print(f"Knowledge-base audit: {root}")
    print(
        f"Entities: {counts['entities']}; projects: {counts['projects']}; "
        f"relations: {counts['relations']}"
    )
    print(f"Errors: {errors}; warnings: {warnings}")
    for issue in issue_list:
        print(f"[{issue.severity.upper()}] {issue.code} | {issue.path} | {issue.message}")


def main() -> int:
    args = parse_args()
    root = args.root.expanduser().absolute()
    issues, counts = audit(root, args.stale_days)
    errors = sum(issue.severity == "error" for issue in issues)
    warnings = sum(issue.severity == "warning" for issue in issues)

    if args.json:
        print(
            json.dumps(
                {
                    "root": str(root),
                    "counts": counts,
                    "errors": errors,
                    "warnings": warnings,
                    "issues": [asdict(issue) for issue in issues],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print_text(root, issues, counts)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
