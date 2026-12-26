# research-report-index

Maintain report navigation in the existing project layout. Use local edits for small or hand-maintained indexes; the optional generator groups reports by task without requiring numbered task names or dated runs.

## Files

- [SKILL.md](SKILL.md): workflow, supported layouts, optional configuration, and legacy compatibility.
- [scripts/update_report_index.py](scripts/update_report_index.py): full regeneration of a configured report index.

## Usage

With the project's Python, resolve the script from this installed skill directory:

    python <skill-directory>/scripts/update_report_index.py --project-root <project> --task-root analyses

Inputs are existing task reports, optional annotations, and optional manifests. Output defaults to REPORT_INDEX.md. Direct task reports and reports under a configurable run container are supported.

The script reads an existing `00_project/dashboard_config.json` by default. Without configured or explicit roots it recognizes existing `10_tasks` and `tasks` directories. Every selected root must exist. Invalid inputs, unsafe output paths and unrecognized or edited indexes stop the refresh. Update logging occurs only with `--update-summary`.

If the report count drops, check the proposed result in a separate `--index-path` before accepting the decrease with `--allow-report-drop`. Review older indexes for hand edits before first use. See [Safe refresh](SKILL.md#safe-refresh) for the checks and their limits.

Run the offline regression cases from this skill directory with Python 3.9 or newer.

    python -B -m unittest discover -s scripts -p 'test_update_report_index.py'
