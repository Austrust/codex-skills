# Codex Skills

Most personal skills are maintained directly in this repository. HomeBox CLI
and third-party skills use Git submodules from their original repositories.
`manifest/skills.json` schema 2 declares sources and dependencies.

**Latest release: `v2026.11.03` (2026-11-03)** — `maintain-knowledge-base` and
`research-readme-index` updated; see [CHANGELOG.md](CHANGELOG.md) and the `latest` tag.

## Start here

- Humans: use this README for installation and source navigation.
- Agents: read [AGENTS.md](AGENTS.md) and [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md).
- `storage: vendored` means ordinary tracked personal source; its `provenance` is historical import attribution.
- `storage: submodule` means an original-upstream checkout; its `pinned_commit` and gitlink record a reproducible version.
- [LOCAL_SKILL_INVENTORY.md](LOCAL_SKILL_INVENTORY.md) is a historical local snapshot.

## Included skills

| Skill | Maintained source | Model |
|---|---|---|
| `overleaf` | [repos/overleaf/overleaf](repos/overleaf/overleaf/SKILL.md) | Personal source |
| `reader-first-communication` | [repos/reader-first-communication](repos/reader-first-communication/SKILL.md) | Personal source |
| `anti-defensive-writing` | [repos/anti-defensive-writing/skill/anti-defensive-writing](https://github.com/Kiterlin/anti-defensive-writing/tree/f516147d017a3fe43ae99192cb89d8261b0c8679/skill/anti-defensive-writing) | Original-upstream submodule |
| `grilling` | [repos/grill-me/skills/productivity/grilling](https://github.com/mattpocock/skills/tree/688f28b1fffc493a91d0d92f4a41ec1a8a853194/skills/productivity/grilling) | Original-upstream submodule |
| `grill-me` | [repos/grill-me/skills/productivity/grill-me](https://github.com/mattpocock/skills/tree/688f28b1fffc493a91d0d92f4a41ec1a8a853194/skills/productivity/grill-me) | Original-upstream submodule |
| `research-folder-organizer` | [repos/research-folder-organizer/research-folder-organizer](repos/research-folder-organizer/research-folder-organizer/SKILL.md) | Personal source |
| `research-data-archive` | [repos/research-data-archive](repos/research-data-archive/SKILL.md) | Personal source |
| `neat-freak` | [repos/neat-freak](repos/neat-freak/SKILL.md) | Personal source |
| `planka-kanban` | [repos/planka-kanban](repos/planka-kanban/SKILL.md) | Personal source |
| `to-kanban` | [repos/to-kanban](repos/to-kanban/SKILL.md) | Personal source |
| `research-paper-writing` | [repos/research-paper-writing/research-paper-writing](https://github.com/Master-cai/Research-Paper-Writing-Skills/tree/77e7c2c1ba06f7d71844873147665437a03aac1b/research-paper-writing) | Original-upstream submodule |
| `scientific-data-report` | [repos/scientific-data-report](repos/scientific-data-report/SKILL.md) | Personal source |
| `research-report-index` | [repos/research-report-index](repos/research-report-index/SKILL.md) | Personal source |
| `research-readme-index` | [repos/research-readme-index](repos/research-readme-index/SKILL.md) | Personal source |
| `zotero-literature-guide` | [repos/zotero-literature-guide](repos/zotero-literature-guide/SKILL.md) | Personal source |
| `maintain-knowledge-base` | [repos/maintain-knowledge-base](repos/maintain-knowledge-base/SKILL.md) | Personal source |
| `research-illustrated-guide` | [repos/research-illustrated-guide](repos/research-illustrated-guide/SKILL.md) | Personal source |
| `to-tickets` | [repos/grill-me/skills/engineering/to-tickets](https://github.com/mattpocock/skills/tree/688f28b1fffc493a91d0d92f4a41ec1a8a853194/skills/engineering/to-tickets) | Original-upstream submodule |
| `homebox-cli` | [Austrust/homebox-cli](https://github.com/Austrust/homebox-cli) | Personal submodule |
| `mechanical-drawing` | [repos/mechanical-drawing](repos/mechanical-drawing/SKILL.md) | Personal source |
| `assembly-manual` | [repos/assembly-manual](repos/assembly-manual/SKILL.md) | Personal source |

## Install on a new machine

```powershell
git clone --recurse-submodules https://github.com/Austrust/codex-skills.git
cd codex-skills
.\scripts\install.ps1 -Target agents
python scripts/validate.py
```

The installer initializes selected third-party submodules and fetches the latest
upstream branch before installation. A normal clone without `--recurse-submodules`
also works: the installer initializes the needed sources. It never fetches from a
personal fork. Upstream refreshes leave changed gitlinks and matching manifest pins
for review and commit.

The `agents` target uses `$AGENTS_HOME/skills`, or `~/.agents/skills` by default.
The `codex` target uses `$CODEX_HOME/skills`, or `~/.codex/skills`; `both` installs
into both homes. Usually choose one target to avoid duplicate discovery.

Select individual skills with dependencies first:

```powershell
.\scripts\install.ps1 -Target agents -Skill to-kanban
.\scripts\install.ps1 -Target agents -Skill grill-me
.\scripts\install.ps1 -Target agents -Skill assembly-manual
```

`to-kanban` includes `planka-kanban`; `grill-me` includes `grilling`.
Existing installed folders are skipped unless `-Force` is supplied. Forced
replacement preserves the old folder in the target home's `skill-backups/`.
For an intentional installation update, use:

```powershell
.\scripts\install.ps1 -Target agents -Force
```

For offline installation from a populated checkout or synchronized snapshot:

```powershell
.\scripts\install.ps1 -Target agents -SkipSubmoduleUpdate
python scripts/validate.py --installed-root "$env:USERPROFILE/.agents/skills"
```

This verifies installed file sets and SHA-256 hashes. Use an available Python 3
command in place of `python` when needed.

## Keep third-party skills current

[The update workflow](.github/workflows/update-upstream.yml) can be triggered
manually from GitHub Actions. It refreshes original upstream branches, validates
sources, and commits only changed pins. There is no scheduled synchronization.
It does not replace installed copies on individual machines.


Refresh all third-party sources directly from their original authors:

```powershell
.\scripts\update-upstream.ps1
python scripts/validate.py
git add -- manifest/skills.json repos/anti-defensive-writing repos/grill-me repos/research-paper-writing repos/homebox-cli
git commit -m "Update third-party skills"
git push
```

The updater refuses to overwrite dirty upstream worktrees and verifies that all
manifest skill entrypoints still exist at the fetched commit before checkout.
Pins provide reproducibility; upstream refresh explicitly moves them to the latest
branch commits. Updating repository sources does not replace already-installed
copies unless installation is run with `-Force`.

## Maintain personal skills

Edit the personal source path above, validate the affected behavior, then commit
and push this repository once. Do not create separate personal skill repositories.
For upstream additions, add an original-author submodule and manifest entries.
Preserve dependencies, licenses, attribution, and the runtime boundaries in
[PROJECT_CONTEXT.md](PROJECT_CONTEXT.md#new-device-bootstrap).

## Upstream attribution

- `anti-defensive-writing`: [Kiterlin/anti-defensive-writing](https://github.com/Kiterlin/anti-defensive-writing).
- `grilling`, `grill-me` and `to-tickets`: [mattpocock/skills](https://github.com/mattpocock/skills).
- `homebox-cli`: [Austrust/homebox-cli](https://github.com/Austrust/homebox-cli). Publish changes there before updating the collection pin.
- `research-paper-writing`: [Master-cai/Research-Paper-Writing-Skills](https://github.com/Master-cai/Research-Paper-Writing-Skills).

Their licenses, attribution, and histories remain with the original submodules.
Personal source histories are retained in the collection's commit ancestry.
See [the migration record](maintenance/2026-10-08-monorepo.md).
