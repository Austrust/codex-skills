#!/usr/bin/env python3
"""Read-only inventory for research-folder-organizer.

Print reports by default. Only --out creates files. Never run Git or move inputs.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import sys
from collections import Counter, deque
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable


CONFIG_NAMES = (
    "AGENTS.md",
    "README.md",
    "README.txt",
    "ProjectWiki.md",
    "项目Wiki.md",
    ".gitignore",
)

PROTECTED_DIR_NAMES = {
    ".git",
    ".venv",
    "venv",
    "env",
    ".conda",
    "conda-meta",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
}

PROTECTED_EXTS = {
    ".zarr",
    ".mat",
    ".npz",
    ".npy",
    ".h5",
    ".hdf5",
    ".nc",
    ".heic",
    ".mov",
    ".mp4",
    ".avi",
    ".tif",
    ".tiff",
}

CACHE_NAMES = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".ipynb_checkpoints",
    "dist",
    "build",
    "target",
    ".cache",
}

ARCHIVE_TOKENS = (
    "archive",
    "_archive",
    "backup",
    "bak",
    "old",
    "copy",
    "temp",
    "tmp",
    "trash",
    "归档",
    "旧版",
    "备份",
    "副本",
    "临时",
)

CURRENT_TOKENS = (
    "current",
    "main",
    "manuscript",
    "report",
    "README",
    "wiki",
    "当前",
    "稿件",
    "主线",
    "报告",
)

EVIDENCE_TOKENS = (
    "analysis",
    "package",
    "figures",
    "tables",
    "metrics",
    "validation",
    "evidence",
    "审计",
    "证据",
    "图表",
    "分析包",
)

REPRO_TOKENS = (
    "output",
    "outputs",
    "dist",
    "build",
    "generated",
    "export",
    "public",
    "assets",
    "输出",
    "导出",
)


@dataclass
class EntrySummary:
    path: str
    kind: str
    files: int = 0
    dirs: int = 0
    bytes: int = 0
    ext_counts: dict[str, int] | None = None
    last_modified: str | None = None
    lifecycle: str = "supporting_evidence"
    reasons: list[str] | None = None


def rel(path: Path, root: Path) -> str:
    try:
        value = path.relative_to(root)
    except ValueError:
        return str(path)
    return "." if str(value) == "." else value.as_posix()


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


def excluded(path: Path, blocked: set[Path]) -> bool:
    return path in blocked or is_link(path)


def safe_read(path: Path, limit: int = 200_000) -> str:
    with path.open("rb") as stream:
        data = stream.read(limit)
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return data.decode(encoding, errors="ignore")
        except UnicodeError:
            continue
    return ""


def load_project_config(root: Path, blocked: set[Path]) -> dict:
    files = {}
    for path in root.iterdir():
        if path.name not in CONFIG_NAMES and not path.name.startswith("README"):
            continue
        if not excluded(path, blocked) and path.is_file():
            files[path.name] = safe_read(path)

    config_text = "\n".join(files.values()).lower()
    venv_required = ".venv" in config_text and "python" in config_text
    has_git = not excluded(root / ".git", blocked) and (root / ".git").exists()

    ignore_patterns = []
    for name in (".gitignore",):
        for line in files.get(name, "").splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                ignore_patterns.append(stripped)

    return {
        "files_found": sorted(files),
        "has_git": has_git,
        "project_venv_required": venv_required,
        "ignore_patterns": ignore_patterns,
        "language": detect_language(root, files),

    }


def detect_language(root: Path, files: dict[str, str]) -> str:
    sample = root.name + "\n" + "\n".join(files.keys()) + "\n" + "\n".join(v[:4000] for v in files.values())
    cjk = sum(1 for ch in sample if "\u4e00" <= ch <= "\u9fff")
    ascii_letters = sum(1 for ch in sample if ch.isascii() and ch.isalpha())
    return "zh" if cjk >= max(8, ascii_letters // 15) else "en"


def match_patterns(path: str, patterns: Iterable[str]) -> list[str]:
    matches = []
    normalized = path.replace("\\", "/")
    for pattern in patterns:
        p = pattern.replace("\\", "/").strip("/")
        if not p:
            continue
        if fnmatch.fnmatch(normalized, p) or fnmatch.fnmatch(normalized, p + "/*"):
            matches.append(pattern)
        elif p.endswith("/") and normalized.startswith(p.rstrip("/") + "/"):
            matches.append(pattern)
    return matches


def classify(path: str, kind: str, config: dict) -> tuple[str, list[str]]:
    lowered = path.lower()
    name = Path(path).name.lower()
    reasons: list[str] = []
    ignore_matches = match_patterns(path, config.get("ignore_patterns", []))
    if ignore_matches:
        reasons.append("matches project ignore pattern: " + ", ".join(ignore_matches[:3]))

    suffix = Path(path).suffix.lower()
    parts = set(Path(path).parts)
    if name in PROTECTED_DIR_NAMES or suffix in PROTECTED_EXTS or name.startswith("dataset"):
        reasons.append("protected scientific/system path")
        return "protected_data", reasons
    if any(part in PROTECTED_DIR_NAMES for part in parts):
        reasons.append("under protected directory")
        return "protected_data", reasons
    if name in CACHE_NAMES or any(token in lowered for token in ("__pycache__", ".cache", "cache", "tmp", "temp")):
        reasons.append("cache or temporary naming")
        return "cache_or_temp", reasons
    if any(token in lowered for token in ARCHIVE_TOKENS):
        reasons.append("archive/stale/copy naming")
        return "archive_candidate", reasons
    if any(token.lower() in lowered for token in CURRENT_TOKENS):
        reasons.append("current/mainline naming")
        return "current_mainline", reasons
    if any(token.lower() in lowered for token in REPRO_TOKENS):
        reasons.append("generated/output naming")
        return "reproducible_output", reasons
    if any(token.lower() in lowered for token in EVIDENCE_TOKENS):
        reasons.append("evidence/package naming")
        return "supporting_evidence", reasons
    if kind == "file" and suffix in {".md", ".txt", ".csv", ".py", ".ipynb", ".xlsx", ".docx", ".pptx", ".pdf"}:
        reasons.append("research document/script/table type")
        return "supporting_evidence", reasons
    reasons.append("default supporting material")
    return "supporting_evidence", reasons


def scan_tree(root: Path, config: dict, blocked: set[Path]) -> dict:
    top_entries: list[EntrySummary] = []
    ext_counter: Counter[str] = Counter()
    lifecycle_counter: Counter[str] = Counter()
    protected_examples: list[dict] = []
    archive_examples: list[dict] = []
    cache_examples: list[dict] = []
    total_files = 0
    total_dirs = 0
    total_bytes = 0
    skipped: list[str] = []

    for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if child.name == "_organizer" or excluded(child, blocked):
            skipped.append(rel(child, root))
            continue
        summary = summarize_entry(child, root, config, blocked, skipped, ext_counter)
        total_dirs += summary.dirs + int(summary.kind == "dir")
        total_files += summary.files
        total_bytes += summary.bytes
        top_entries.append(summary)
        lifecycle_counter[summary.lifecycle] += 1
        if summary.lifecycle == "protected_data":
            protected_examples.append({"path": summary.path, "reasons": summary.reasons})
        elif summary.lifecycle == "archive_candidate":
            archive_examples.append({"path": summary.path, "reasons": summary.reasons})
        elif summary.lifecycle == "cache_or_temp":
            cache_examples.append({"path": summary.path, "reasons": summary.reasons})

    return {
        "totals": {
            "files": total_files,
            "dirs": total_dirs,
            "bytes": total_bytes,
        },
        "top_entries": [asdict(item) for item in top_entries],
        "extension_counts": dict(ext_counter.most_common(30)),
        "lifecycle_counts": dict(lifecycle_counter),
        "protected_examples": protected_examples[:20],
        "archive_examples": archive_examples[:20],
        "cache_examples": cache_examples[:20],
        "task_readme_audit": scan_task_readmes(root, blocked),
        "skipped": skipped,
        "errors": [],
    }


def scan_task_readmes(root: Path, blocked: set[Path]) -> list[dict]:
    tasks_root = root / "10_tasks"
    if excluded(tasks_root, blocked) or not tasks_root.is_dir():
        return []

    rows = []
    for task_dir in sorted(tasks_root.iterdir(), key=lambda p: p.name.lower()):
        if not task_dir.name.startswith("T") or excluded(task_dir, blocked) or not task_dir.is_dir():
            continue
        readme_path = task_dir / "README.md"
        has_readme = not excluded(readme_path, blocked) and readme_path.is_file()
        readme_text = safe_read(readme_path) if has_readme else ""
        runs_root = task_dir / "runs"
        runs = []
        if not excluded(runs_root, blocked) and runs_root.is_dir():
            runs = sorted(p.name for p in runs_root.iterdir() if not excluded(p, blocked) and p.is_dir())
        documented_runs = [run for run in runs if run in readme_text]
        missing_runs = [run for run in runs if run not in readme_text]
        rows.append(
            {
                "task": rel(task_dir, root),
                "has_readme": has_readme,
                "runs": len(runs),
                "runs_documented_by_name": len(documented_runs),
                "missing_run_mentions": missing_runs[:8],
            }
        )
    return rows


def summarize_entry(path: Path, root: Path, config: dict, blocked: set[Path],
                    skipped: list[str], ext_counter: Counter) -> EntrySummary:
    path_rel = rel(path, root)
    kind = "dir" if path.is_dir() else "file"
    lifecycle, reasons = classify(path_rel, kind, config)
    summary = EntrySummary(path=path_rel, kind=kind, lifecycle=lifecycle, reasons=reasons)
    ext_counts: Counter[str] = Counter()
    newest = None
    pending = [path]
    while pending:
        entry = pending.pop()
        if excluded(entry, blocked):
            skipped.append(rel(entry, root))
            continue
        if entry.is_dir():
            if entry != path:
                summary.dirs += 1
            name = entry.name.lower()
            if (name in PROTECTED_DIR_NAMES or name in CACHE_NAMES or
                    name.startswith("dataset") or entry.suffix.lower() in PROTECTED_EXTS):
                skipped.append(rel(entry, root))
                continue
            pending.extend(entry.iterdir())
            continue
        stat = entry.stat()
        summary.files += 1
        summary.bytes += stat.st_size
        ext_counts[entry.suffix.lower() or "[no extension]"] += 1
        newest = stat.st_mtime if newest is None else max(newest, stat.st_mtime)
    ext_counter.update(ext_counts)
    summary.ext_counts = dict(ext_counts.most_common(12))
    if newest is not None:
        summary.last_modified = datetime.fromtimestamp(newest).isoformat(timespec="seconds")
    return summary


def human_size(num: int) -> str:
    value = float(num)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{num} B"


def render_report(data: dict) -> str:
    lines = []
    root = data["root"]
    scan = data["scan"]
    config = data["project_config"]
    lines.append("# Research Folder Organizer Inventory")
    lines.append("")
    lines.append(f"- Root: `{root}`")
    lines.append(f"- Generated: `{data['generated_at']}`")
    lines.append(f"- Mode: dry-run, report-only")
    lines.append(f"- Project language: `{config['language']}`")
    lines.append(f"- Config files found: {', '.join(config['files_found']) or 'none'}")
    lines.append(f"- Project venv required: `{config['project_venv_required']}`")
    lines.append(f"- Local `.git` entry found: `{config['has_git']}`. Git status was not checked.")
    if scan["skipped"]:
        lines.append(f"- Totals exclude contents of {len(scan['skipped'])} skipped entries. "
                     "See `scan.skipped` in JSON for paths.")
    lines.append("")
    lines.append("## Totals")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("| --- | ---: |")
    lines.append(f"| Files | {scan['totals']['files']} |")
    lines.append(f"| Directories | {scan['totals']['dirs']} |")
    lines.append(f"| Size | {human_size(scan['totals']['bytes'])} |")
    lines.append("")
    lines.append("## Top-Level Entries")
    lines.append("")
    lines.append("| Path | Lifecycle | Files | Size | Last Modified | Reasons |")
    lines.append("| --- | --- | ---: | ---: | --- | --- |")
    for entry in scan["top_entries"]:
        reasons = "; ".join(entry.get("reasons") or [])
        lines.append(
            f"| `{entry['path']}` | `{entry['lifecycle']}` | {entry['files']} | "
            f"{human_size(entry['bytes'])} | {entry.get('last_modified') or ''} | {reasons} |"
        )
    lines.append("")
    lines.append("## Task README Run Index Audit")
    lines.append("")
    task_rows = scan.get("task_readme_audit") or []
    if task_rows:
        lines.append("| Task | README | Runs | Runs Mentioned In README | Missing Run Mentions |")
        lines.append("| --- | --- | ---: | ---: | --- |")
        for row in task_rows:
            missing = ", ".join(f"`{name}`" for name in row["missing_run_mentions"]) or ""
            if len(row["missing_run_mentions"]) >= 8:
                missing += ", ..."
            lines.append(
                f"| `{row['task']}` | `{row['has_readme']}` | {row['runs']} | "
                f"{row['runs_documented_by_name']} | {missing} |"
            )
    else:
        lines.append("- No `10_tasks/T###` task folders found.")
    lines.append("")
    lines.append("## Extension Counts")
    lines.append("")
    lines.append("| Extension | Files |")
    lines.append("| --- | ---: |")
    for ext, count in scan["extension_counts"].items():
        lines.append(f"| `{ext}` | {count} |")
    lines.append("")
    lines.append("## Notable Candidates")
    lines.append("")
    lines.append("### Protected examples")
    for item in scan["protected_examples"] or [{"path": "none", "reasons": []}]:
        lines.append(f"- `{item['path']}`: {'; '.join(item.get('reasons') or [])}")
    lines.append("")
    lines.append("### Archive candidates")
    for item in scan["archive_examples"] or [{"path": "none", "reasons": []}]:
        lines.append(f"- `{item['path']}`: {'; '.join(item.get('reasons') or [])}")
    lines.append("")
    lines.append("### Cache/temp candidates")
    for item in scan["cache_examples"] or [{"path": "none", "reasons": []}]:
        lines.append(f"- `{item['path']}`: {'; '.join(item.get('reasons') or [])}")
    lines.append("")
    lines.append("## Safety Note")
    lines.append("")
    lines.append("This report is a dry-run inventory. It did not move, delete, stage, commit, install, or rebuild anything.")
    return "\n".join(lines) + "\n"


def render_batches(data: dict) -> str:
    scan = data["scan"]
    lines = [
        "# Proposed Organizer Batches",
        "",
        "Optional review areas, not a migration plan. Act within the user request and existing authorization; group unresolved decisions.",
        "",
        "## Batch 1: Entry Points And Indexes",
        "",
        "- Update affected task READMEs in the existing layout; numbered task folders are optional.",
        "- Link to authoritative status and version records from the affected navigation entries.",
        "- Preserve existing README language and structure; maintain navigation within the authorized scope.",
        "- Add a separate inventory index or execution record only when it serves the requested migration.",
        "",
        "## Batch 2: Archive Review",
        "",
        "- Archive confirmed superseded material using the existing project convention.",
        "- Preserve historical archives unless their consolidation is part of the requested work.",
    ]
    archive_examples = scan["archive_examples"]
    if archive_examples:
        lines.append("- Review these candidates first:")
        lines.extend(f"  - `{item['path']}`" for item in archive_examples[:12])
    else:
        lines.append("- No top-level archive candidates found by name.")

    lines.extend(
        [
            "",
            "## Batch 3: Cache And Temporary Material",
            "",
            "- Report cache/temp paths first; do not delete by default.",
        ]
    )
    cache_examples = scan["cache_examples"]
    if cache_examples:
        lines.extend(f"- `{item['path']}`" for item in cache_examples[:12])
    else:
        lines.append("- No top-level cache/temp candidates found by name.")

    lines.extend(
        [
            "",
            "## Batch 4: Git",
            "",
            "- Use Git only in an eligible local checkout outside synchronized storage.",
            "- Stage or commit only when requested, and include only the authorized organizer changes.",
            "- Do not include unrelated dirty worktree changes.",
            "- Do not update or stage unknown generated-tool outputs as part of this organizer workflow.",
        ]
    )
    return "\n".join(lines) + "\n"


def build_inventory(root: Path, blocked: set[Path]) -> dict:
    config = load_project_config(root, blocked)
    return {
        "root": str(root),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "project_config": config,
        "git": {"is_repo": config["has_git"], "checked": False, "status_short": [], "error": None},
        "scan": scan_tree(root, config, blocked),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Preview a research folder inventory on stdout.",
                                     allow_abbrev=False)
    parser.add_argument("--root", required=True, help="Project root to scan.")
    parser.add_argument("--out", help="Save reports in this directory without overwriting existing paths.")
    parser.add_argument("--format", choices=("json", "md", "both"), default="both")
    parser.add_argument("--dry-run", action="store_true", help="Required. The script is report-only.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.dry_run:
        raise SystemExit("inventory.py only supports --dry-run in this version.")
    try:
        blocked = seadrive_roots()
        root = checked_path(args.root, blocked)
        if not root.is_dir():
            raise ValueError(f"Root is not a directory: {root}")
        out = checked_path(args.out, blocked) if args.out is not None else None
        data = build_inventory(root, blocked)
        reports = {}
        if args.format in ("json", "both"):
            reports["inventory.json"] = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        if args.format in ("md", "both"):
            reports["inventory_report.md"] = render_report(data)
            reports["proposed_batches.md"] = render_batches(data)
        if out is None:
            sys.stdout.write("\n".join(reports.values()))
            return 0

        for name in reports:
            target = out / name
            if target in blocked or os.path.lexists(target):
                raise ValueError(f"Refusing to overwrite {target}. Choose another --out directory.")
        out.mkdir(parents=True, exist_ok=True)
        for name, text in reports.items():
            with (out / name).open("x", encoding="utf-8") as stream:
                stream.write(text)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Inventory failed: {exc}") from exc
    print(f"Wrote dry-run inventory to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
