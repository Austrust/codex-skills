from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import quote


DEFAULT_CONFIG: dict[str, Any] = {
    "language": "zh-CN",
    "index_path": "REPORT_INDEX.md",
    "updates_path": "PROJECT_UPDATES.md",
    "annotations_path": "00_project/navigation_annotations.md",
    "task_roots": None,
    "task_pattern": "*",
    "run_dir_name": "runs",
    "report_file": "REPORT.md",
    "manifest_file": "AUDIT_MANIFEST.json",
    "related_files": [
        "AUDIT_MANIFEST.json",
        "FIGURE_INDEX.md",
        "PROCESSING_PLAN.md",
        "QC_CHECKLIST.md",
        "COMMAND_LOG.md",
    ],
    "max_topic_chars": 180,
    "max_summary_chars": 260,
}


@dataclass
class RunEntry:
    name: str
    rel_path: str
    report_rel_path: str
    topic: str
    summary: str
    status: str
    related_links: list[tuple[str, str]]


@dataclass
class TaskEntry:
    name: str
    rel_path: str
    topic: str
    runs: list[RunEntry]


def read_text(path: Path) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace")


def project_path(root: Path, value: str) -> Path:
    path = root / value
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f"Path must stay inside the project: {value}")
    return resolved


def output_path(root: Path, value: str) -> Path:
    path = project_path(root, value)
    if (root / value).is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Choose a regular file as the destination: {value}")
    return path


def existing_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def check_unchanged(path: Path, expected: bytes | None) -> None:
    if existing_bytes(path) != expected:
        raise ValueError(f"File changed during generation. Review and retry: {path}")


def updated_log(previous: bytes | None, entry: str) -> bytes:
    header = "# Project Updates\n\n> 按需追加的报告索引更新记录。".encode("utf-8")
    if previous is None:
        return header + entry.encode("utf-8")
    normalized = previous.removeprefix(b"\xef\xbb\xbf").replace(b"\r\n", b"\n")
    if normalized != header and not normalized.startswith(header + b"\n"):
        raise ValueError("Unrecognized update log. Choose a separate updates_path or omit --update-summary.")
    newline = b"\r\n" if b"\r\n" in previous else b"\n"
    addition = entry.removeprefix("\n") if previous.endswith(b"\n") else entry
    return previous + addition.encode("utf-8").replace(b"\n", newline)


@contextmanager
def staged_file(path: Path, data: bytes) -> Iterator[Path]:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False)
    temp = Path(handle.name)
    try:
        with handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if path.exists():
            temp.chmod(stat.S_IMODE(path.stat().st_mode))
        yield temp
    finally:
        temp.unlink(missing_ok=True)


def save_outputs(index: Path, original: bytes | None, text: str, log: Path | None, entry: str) -> None:
    if log is not None:
        previous = existing_bytes(log)
        updated = updated_log(previous, entry)
    # Commit the index last so even a failed optional log write leaves it intact.
    with staged_file(index, text.encode("utf-8")) as staged_index:
        if log is None:
            check_unchanged(index, original)
            os.replace(staged_index, index)
            return

        with staged_file(log, updated) as staged_log:
            check_unchanged(index, original)
            check_unchanged(log, previous)
            os.replace(staged_log, log)
            try:
                check_unchanged(index, original)
                os.replace(staged_index, index)
            except BaseException:
                if previous is None:
                    check_unchanged(log, updated)
                    log.unlink()
                else:
                    with staged_file(log, previous) as backup:
                        check_unchanged(log, updated)
                        os.replace(backup, log)
                raise


def relpath(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def normalize_key(value: str) -> str:
    value = value.strip().strip("`").strip()
    return value.replace("\\", "/").rstrip("/")


def truncate(value: str, limit: int) -> str:
    cleaned = re.sub(r"\s+", " ", value).strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(0, limit - 1)].rstrip() + "..."


def load_config(project_root: Path, config_path: Path | None) -> dict[str, Any]:
    config = dict(DEFAULT_CONFIG)
    path = config_path or project_root / "00_project" / "dashboard_config.json"
    if config_path is not None or path.exists() or path.is_symlink():
        if not path.is_file():
            raise ValueError(f"Config file missing or invalid. Check --config: {path}")
        try:
            loaded = json.loads(read_text(path))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in {path}: {exc}") from exc
        if not isinstance(loaded, dict):
            raise ValueError(f"Config must be a JSON object: {path}")
        if "task_roots" in loaded and not isinstance(loaded["task_roots"], list):
            raise ValueError(f"task_roots must be a list of directories in {path}")
        config.update(loaded)
    return config


def validate_config(root: Path, config: dict[str, Any]) -> None:
    if config["task_roots"] is None:
        config["task_roots"] = [name for name in ("10_tasks", "tasks") if (root / name).is_dir()]
    if not config["task_roots"]:
        raise ValueError("No task roots identified. Pass --task-root or configure task_roots.")
    for key in ("task_roots", "related_files"):
        values = config[key]
        if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() or "\x00" in v for v in values):
            raise ValueError(f"{key} must be a list of non-empty paths.")
    missing = [name for name in config["task_roots"] if not project_path(root, name).is_dir()]
    if missing:
        raise ValueError(f"Missing task directories: {missing}. Fix --task-root or task_roots and retry.")
    for key in ("task_pattern", "run_dir_name", "report_file", "manifest_file", "index_path", "updates_path", "annotations_path"):
        value = config[key]
        if value is None and key in ("updates_path", "annotations_path"):
            continue
        if not isinstance(value, str) or not value.strip() or "\x00" in value:
            raise ValueError(f"{key} must be a non-empty string.")
    for key in ("max_topic_chars", "max_summary_chars"):
        if type(config[key]) is not int or config[key] < 1:
            raise ValueError(f"{key} must be a positive integer.")
    for key in ("task_pattern", "run_dir_name", "report_file", "manifest_file"):
        value = Path(config[key])
        if value.anchor or ".." in value.parts or (key == "task_pattern" and not value.parts):
            raise ValueError(f"{key} must stay relative to its containing directory.")


def load_annotations(project_root: Path, config: dict[str, Any]) -> dict[str, dict[str, str]]:
    if not config.get("annotations_path"):
        return {}
    path = project_root / config["annotations_path"]
    if not path.exists():
        return {}

    annotations: dict[str, dict[str, str]] = {}
    current_key: str | None = None
    in_code = False
    heading_pattern = re.compile(r"^##\s+(.+?)\s*$")
    kv_pattern = re.compile(r"^([A-Za-z0-9_-]+):\s*(.*)$")

    for raw_line in read_text(path).splitlines():
        line = raw_line.strip()
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue

        heading_match = heading_pattern.match(line)
        if heading_match:
            current_key = normalize_key(heading_match.group(1))
            annotations.setdefault(current_key, {})
            continue

        if current_key is None or not line or line.startswith("#"):
            continue

        kv_match = kv_pattern.match(line)
        if kv_match:
            key, value = kv_match.group(1).strip(), kv_match.group(2).strip()
            annotations[current_key][key] = value

    return annotations


def humanize_name(name: str) -> str:
    return re.sub(r"[_-]+", " ", name).strip()


def first_paragraph_from_markdown(text: str, *, max_chars: int) -> str:
    paragraphs: list[str] = []
    current: list[str] = []
    in_code = False
    metadata_prefixes = (
        "生成时间",
        "报告包",
        "审计状态",
        "复现状态",
        "科学置信度",
        "Audit status",
        "Reproducibility",
        "Scientific confidence",
        "Package validation",
    )

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue

        if not line:
            if current:
                paragraphs.append(" ".join(current))
                break
            continue

        if line.startswith("#") or line.startswith(">"):
            continue
        if line.startswith("|") or re.fullmatch(r"[-:| ]+", line):
            continue
        if any(re.match(rf"^{re.escape(prefix)}\s*[:：]", line, flags=re.IGNORECASE) for prefix in metadata_prefixes):
            continue
        if line.startswith(("-", "*")) and len(current) == 0:
            continue

        current.append(line)

    if not paragraphs and current:
        paragraphs.append(" ".join(current))

    return truncate(paragraphs[0], max_chars) if paragraphs else ""


def labelled_line_from_markdown(text: str, labels: tuple[str, ...], *, max_chars: int) -> str:
    for raw_line in text.splitlines():
        line = raw_line.strip().lstrip("-* ").strip()
        for label in labels:
            pattern = rf"^{re.escape(label)}\s*[:：]\s*(.+)$"
            match = re.match(pattern, line, flags=re.IGNORECASE)
            if match:
                return truncate(match.group(1), max_chars)
    return ""


def extract_task_topic(task_dir: Path, project_root: Path, annotations: dict[str, dict[str, str]], config: dict[str, Any]) -> str:
    task_key = relpath(task_dir, project_root)
    annotation = annotations.get(task_key, {})
    if annotation.get("topic"):
        return truncate(annotation["topic"], config["max_topic_chars"])

    readme = task_dir / "README.md"
    if readme.exists():
        text = read_text(readme)
        labelled = labelled_line_from_markdown(
            text,
            ("主题", "任务目的", "目的", "角色", "说明"),
            max_chars=config["max_topic_chars"],
        )
        if labelled:
            return labelled
        paragraph = first_paragraph_from_markdown(text, max_chars=config["max_topic_chars"])
        if paragraph:
            return paragraph

    return humanize_name(task_dir.name)


def load_manifest(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        loaded = json.loads(read_text(path))
    except json.JSONDecodeError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def extract_report_summary(report_path: Path, config: dict[str, Any]) -> str:
    text = read_text(report_path)
    labelled = labelled_line_from_markdown(
        text,
        ("简要描述", "摘要", "Summary", "结论", "Conclusion"),
        max_chars=config["max_summary_chars"],
    )
    if labelled:
        return labelled
    return first_paragraph_from_markdown(text, max_chars=config["max_summary_chars"])


def status_from_manifest(manifest: dict[str, Any]) -> str:
    parts: list[str] = []
    for key, label in (
        ("audit_status", "audit"),
        ("scientific_confidence", "confidence"),
        ("reproducibility", "reproducibility"),
    ):
        value = manifest.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(f"{label}: {value.strip()}")
    return "; ".join(parts)


def collect_related_links(run_dir: Path, project_root: Path, config: dict[str, Any]) -> list[tuple[str, str]]:
    links: list[tuple[str, str]] = []
    for filename in config["related_files"]:
        path = run_dir / filename
        if path.exists():
            links.append((filename, relpath(path, project_root)))
    return links


def collect_project(project_root: Path, config: dict[str, Any], annotations: dict[str, dict[str, str]]) -> list[TaskEntry]:
    tasks: list[TaskEntry] = []
    for task_root_name in config["task_roots"]:
        task_root = project_root / task_root_name
        for task_dir in sorted(task_root.glob(config["task_pattern"]), key=lambda p: p.name):
            if not task_dir.is_dir():
                continue

            runs: list[RunEntry] = []
            runs_dir = task_dir / config["run_dir_name"]
            candidates = [task_dir]
            if runs_dir.is_dir():
                candidates.extend(sorted((p for p in runs_dir.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True))
            for run_dir in candidates:
                    report_path = run_dir / config["report_file"]
                    if not report_path.is_file():
                        continue

                    run_key = relpath(run_dir, project_root)
                    annotation = annotations.get(run_key, {})
                    manifest = load_manifest(run_dir / config["manifest_file"])

                    manifest_task = manifest.get("task")
                    topic = annotation.get("topic") or (manifest_task if isinstance(manifest_task, str) else "") or humanize_name(run_dir.name)
                    summary = annotation.get("summary") or extract_report_summary(report_path, config)
                    if not summary:
                        summary = topic

                    runs.append(
                        RunEntry(
                            name=run_dir.name,
                            rel_path=run_key,
                            report_rel_path=relpath(report_path, project_root),
                            topic=truncate(topic, config["max_topic_chars"]),
                            summary=truncate(summary, config["max_summary_chars"]),
                            status=status_from_manifest(manifest),
                            related_links=collect_related_links(run_dir, project_root, config),
                        )
                    )

            tasks.append(
                TaskEntry(
                    name=task_dir.name,
                    rel_path=relpath(task_dir, project_root),
                    topic=extract_task_topic(task_dir, project_root, annotations, config),
                    runs=runs,
                )
            )

    return tasks


def markdown_link(label: str, target: str) -> str:
    return f"[{label}]({quote(target, safe='/.:')})"


def build_report_index(tasks: list[TaskEntry], config: dict[str, Any], now_text: str) -> str:
    link_base = Path(config["index_path"]).parent
    def index_link(label: str, target: str) -> str:
        return markdown_link(label, os.path.relpath(target, link_base).replace("\\", "/"))
    report_count = sum(len(task.runs) for task in tasks)
    task_roots = ", ".join(f"`{root}`" for root in config["task_roots"])
    lines: list[str] = [
        "# Report Index",
        "",
        "> 自动生成的报告导航索引。主题和摘要可通过可选 annotations_path 文件覆盖。",
        "",
        f"更新时间：{now_text}",
        f"扫描范围：{task_roots} 的任务直属报告及 `{config['run_dir_name']}/*/{config['report_file']}`",
        f"任务包数量：{len(tasks)}",
        f"报告数量：{report_count}",
        "",
        "## 使用说明",
        "",
        "- 按现有科研任务分组，保留任务名称。",
        "- 报告可直接位于任务目录，也可位于现有 run 目录；不要求日期或编号。",
        "- 每个 run 只暴露主题、简要描述、状态、报告链接和相关链接，避免把索引变成第二份报告。",
        "",
        "## 任务报告",
        "",
    ]

    for task in tasks:
        lines.extend(
            [
                f"## {task.name}",
                "",
                f"主题：{task.topic}",
                f"任务入口：{index_link(task.rel_path, task.rel_path + '/')}",
                "",
            ]
        )

        if not task.runs:
            lines.extend(["暂无 `REPORT.md` 报告。", ""])
            continue

        for run in task.runs:
            related = " / ".join(index_link(label, target) for label, target in run.related_links)
            lines.extend(
                [
                    f"### {run.name}",
                    "",
                    f"主题：{run.topic}",
                    f"简要描述：{run.summary}",
                ]
            )
            if run.status:
                lines.append(f"状态：{run.status}")
            lines.append(f"报告链接：{index_link(config['report_file'], run.report_rel_path)}")
            if related:
                lines.append(f"相关链接：{related}")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def index_footer(body: str) -> str:
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    return f"<!-- research-report-index sha256={digest} -->\n"


def legacy_layout_matches(blocks: list[str], task_count: int, report_count: int) -> bool:
    # Pre-checksum indexes used a fixed sequence of Markdown paragraphs.
    tasks = reports = 0
    pos = 0
    while pos < len(blocks):
        if not re.fullmatch(r"## .+", blocks[pos]) or pos + 2 >= len(blocks):
            return False
        if not re.fullmatch(r"主题：.*\n任务入口：\[.+\]\(.+\)", blocks[pos + 1]):
            return False
        tasks += 1
        pos += 2
        if blocks[pos] == "暂无 `REPORT.md` 报告。":
            pos += 1
            continue
        if not blocks[pos].startswith("### "):
            return False
        while pos < len(blocks) and re.fullmatch(r"### .+", blocks[pos]):
            if pos + 1 >= len(blocks) or not re.fullmatch(
                r"主题：.*\n简要描述：.*\n(?:状态：.*\n)?报告链接：\[.+\]\(.+\)(?:\n相关链接：.+)?",
                blocks[pos + 1],
            ):
                return False
            reports += 1
            pos += 2
    return (tasks, reports) == (task_count, report_count)


def previous_report_count(original: bytes, config: dict[str, Any]) -> int:
    unsafe = ValueError(
        "The destination looks hand-maintained, modified or unrecognized. "
        "Edit it in place or choose a separate --index-path."
    )
    try:
        text = original.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError as exc:
        raise unsafe from exc
    body, marker, tail = text.rpartition("<!-- research-report-index ")
    if marker:
        if marker + tail != index_footer(body):
            raise unsafe
        text = body
    blocks = text.removesuffix("\n").split("\n\n")
    template = build_report_index([], config, "").removesuffix("\n").split("\n\n")
    if blocks[:2] != template[:2] or blocks[3:6] != template[3:6]:
        raise unsafe
    counts = re.fullmatch(r"更新时间：.+\n扫描范围：.+\n任务包数量：(\d+)\n报告数量：(\d+)", blocks[2])
    if not counts:
        raise unsafe
    tasks, reports = map(int, counts.groups())
    if not marker and not legacy_layout_matches(blocks[6:], tasks, reports):
        raise unsafe
    return reports


def build_update_entry(
    config: dict[str, Any],
    now_text: str,
    update_summary: str,
    changed_paths: list[str],
    tasks: list[TaskEntry],
) -> str:
    report_count = sum(len(task.runs) for task in tasks)
    summary_lines = [line.strip("- ").strip() for line in update_summary.splitlines() if line.strip()]
    if not summary_lines:
        summary_lines = ["本轮未提供人工摘要；仅记录 report index 自动刷新。"]

    entry: list[str] = [
        "",
        "",
        f"## {now_text} - agent update",
        "",
        "变动摘要：",
    ]
    entry.extend(f"- {line}" for line in summary_lines)

    if changed_paths:
        entry.extend(["", "受影响路径："])
        entry.extend(f"- `{path}`" for path in changed_paths)

    entry.extend(
        [
            "",
            "扫描结果：",
            f"- 任务包：{len(tasks)}",
            f"- 报告：{report_count}",
            "",
            "维护动作：",
            f"- `{config['index_path']}` refreshed",
        ]
    )

    return "\n".join(entry) + "\n"


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Refresh a task-based research report index.", allow_abbrev=False)
    parser.add_argument("--project-root", default=".", help="Project root directory.")
    parser.add_argument("--config", default=None, help="Optional config JSON path.")
    parser.add_argument("--task-root", action="append", help="Parent containing task folders; repeatable.")
    parser.add_argument("--run-dir-name", help="Existing run-container name.")
    parser.add_argument("--report-file", help="Existing report filename.")
    parser.add_argument("--index-path", help="Project-relative generated index destination.")
    parser.add_argument("--allow-report-drop", action="store_true", help="Accept an intentional decrease in report count, including zero.")
    parser.add_argument("--update-summary", default="", help="Human-readable summary for PROJECT_UPDATES.md.")
    parser.add_argument("--changed-path", action="append", default=[], help="Path affected by this agent turn. Can be repeated.")
    return parser.parse_args(argv)


def refresh(args: argparse.Namespace) -> dict[str, Any]:
    if not args.project_root.strip():
        raise ValueError("Pass a non-empty --project-root.")
    project_root = Path(args.project_root).resolve()
    if not project_root.is_dir():
        raise ValueError(f"Invalid --project-root: {project_root}")
    config_path = Path(args.config).resolve() if args.config is not None else None
    config = load_config(project_root, config_path)
    for key in ("run_dir_name", "report_file", "index_path"):
        if getattr(args, key) is not None:
            config[key] = getattr(args, key)
    if args.task_root:
        config["task_roots"] = args.task_root
    validate_config(project_root, config)
    index = output_path(project_root, config["index_path"])
    config["index_path"] = relpath(index, project_root)
    log = None
    if args.update_summary and config["updates_path"]:
        log = output_path(project_root, config["updates_path"])
        if log == index or (index.exists() and log.exists() and log.samefile(index)):
            raise ValueError("index_path and updates_path must be different files.")
    original = existing_bytes(index)
    previous = previous_report_count(original, config) if original is not None else 0
    annotations = load_annotations(project_root, config)
    tasks = collect_project(project_root, config, annotations)
    if any((project_root / run.report_rel_path) in (index, log) for task in tasks for run in task.runs):
        raise ValueError("Choose an index_path and updates_path separate from source reports.")
    report_count = sum(len(task.runs) for task in tasks)
    if report_count < previous and not args.allow_report_drop:
        raise ValueError(
            f"Report count decreased from {previous} to {report_count}. Check the roots, pattern and report filename. "
            "If intentional, rerun with --allow-report-drop."
        )

    now_text = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z")
    index_text = build_report_index(tasks, config, now_text)
    entry = build_update_entry(config, now_text, args.update_summary, args.changed_path, tasks) if log else ""
    save_outputs(index, original, index_text + index_footer(index_text), log, entry)
    return {"tasks": len(tasks), "reports": report_count, "index_path": config["index_path"]}


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    try:
        result = refresh(args)
    except (OSError, ValueError, RuntimeError) as exc:
        raise SystemExit(f"Index not replaced. Original content preserved. {exc}") from exc
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
