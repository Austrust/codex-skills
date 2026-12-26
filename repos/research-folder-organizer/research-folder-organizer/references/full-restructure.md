# Full Research Project Restructuring

Use only for explicitly requested project-wide audits, initialization, or restructuring. The entrypoint's task aggregation, authorization, and preservation rules still apply.

## Survey and Design

Apply the [storage checks](../SKILL.md#check-storage-before-inspection) first. Read project instructions and existing entrypoints. Check Git status only in a permitted local checkout outside synchronized storage. Identify active tasks, shared inputs and methods, downstream manuscripts/reports, and confirmed historical material. Inspect contents and dependencies to validate classifications. Filenames are only clues.

Choose a structure that fits the project. For a small project, existing task folders plus a root README may be enough. A larger project may benefit from tasks/, sources/, methods/, manuscript/, and archive/. Preserve an established numbering scheme if useful; do not create empty areas to satisfy a template.

Within each task, start with README.md and the actual working material. Add scripts/, outputs/, or runs/ only when they improve navigation. Use runs/ to separate repeated executions when needed. Keep task identity stable and link to authoritative status, input and version records from the README.

## Optional Inventory

Use scripts/inventory.py only for a requested, bounded recursive survey. Prefer targeted inspection for large stores. Synology Drive permits scoped read-only searches. Never inventory SeaDrive or its aliases. Confirm mount boundaries before starting, especially on hosts without Linux mount metadata. Keep heavy or uncertain workloads off lightweight hosts.

The script runs no Git commands. It skips nested links, recognized SeaDrive mounts, top-level `_organizer/`, and the contents of known environment, cache, Git and scientific data directories. Counts cover inspected material only. JSON `scan.skipped` lists excluded links, mounts and protected entries. The README check covers only the legacy `10_tasks/T*` layout.

Resolve the script relative to this skill directory. With the project's required Python interpreter:

    python <skill-directory>/scripts/inventory.py --root <project> --dry-run --format md

Without `--out`, the preview goes to stdout and creates no files or directories. Use `--format json` for machine-readable stdout or `--format both` (default) for JSON followed by Markdown. Only when saved reports are requested, add `--out <directory>` to create the selected reports in a local destination. JSON produces `inventory.json`, Markdown produces `inventory_report.md` and `proposed_batches.md`. Any existing selected path stops the export. Choose a fresh destination for a new snapshot.

The proposed batches are review prompts. Verify name-based lifecycle labels and preserve unfamiliar generated-tool outputs. The inventory grants no authorization to migrate files.

## Migration and Verification

- Prepare a concrete old-path → new-path mapping with reasons and affected dependencies. Use the existing README as the main entrypoint; a second Wiki or registry is not required.
- For substantial migrations, retain the mapping and execution results in a compact record so moves can be traced or reversed. Reuse an existing record location; use _organizer/ only if needed.
- Execute cohesive groups within the user's authorization. Planning-only requests stop at recommendations. Resolve genuinely ambiguous or unauthorized actions together rather than requesting approval for every batch.
- Keep raw inputs in place where possible. Update known relative paths, configuration references, and README links alongside moves. Do not move unresolved dependencies.
- Archive only material confirmed superseded, following the project's current convention. Preserve original evidence and historical archives.
- Check destinations, changed links and relevant entrypoints. Compare Git status only where permitted. Report unresolved references or checks that could not run. Stage or commit only when requested and exclude unrelated changes.
