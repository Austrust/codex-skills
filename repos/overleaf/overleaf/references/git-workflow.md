# Native Git workflow

## Authentication and remote selection

Use the user's supplied Git URL or a verified existing remote first. If no
endpoint is known, inspect local checkout/configuration before using the project's
Git integration menu. A supplied endpoint does not need a browser recheck.
Typical forms:

```text
Cloud:       https://git.overleaf.com/<project-id>
Self-hosted: https://git@latex.example.org/git/<project-id>
```

When prompted, use username `git` and a personal Git authentication token from
Account Settings. The web email/password pair is not Git authentication.
Generate or revoke tokens only within the user's authorized account task.
Never print a token, put it in a remote URL, or store it in a project file.
An existing secure OS credential manager is preferable. If automation uses
`GIT_ASKPASS`, let a temporary helper read the token from a private process
environment; keep the helper free of secret values and remove it afterward.
Disable persistent credential saving for a deliberately temporary token with
the per-invocation option `-c credential.helper=`. Never use plaintext
`credential.helper store` as a shortcut.

## New checkout

Use a fresh destination that does not contain someone else's files:

```sh
git clone <copied-git-url> <project-directory>
git -C <project-directory> status --short --branch
git -C <project-directory> remote
git -C <project-directory> ls-remote --symref origin HEAD
```

Read the `ref: refs/heads/<branch> HEAD` result. Do not infer the remote branch
from the local branch name. If the server omits symbolic HEAD, inspect
`ls-remote --heads`, use the sole supported branch if unambiguous, or resolve
the ambiguity before pushing.

## Existing checkout

Check local Git/storage restrictions before accessing a checkout. Read applicable
project instructions, `git status`, remotes, and diffs first. Verify the fetch
and push endpoints match the intended project. Redact any embedded credentials.
Use a fresh clone if there are multiple push targets or mirror settings.
If `origin` is GitHub/Gitea, keep it and add a named remote such as `overleaf`
only after confirming the project URL. Do not replace an unrelated remote.

```sh
git remote add overleaf <copied-git-url>
git ls-remote --symref overleaf HEAD
git fetch overleaf
```

Do not merge unrelated Git histories merely to transfer source. A separate
Overleaf clone is often safer: reconcile the source files and commit within
that clone, retaining the development repository's history and branches.

For a clean clone with matching history, integrate with a fast-forward when
possible:

```sh
git pull --ff-only <overleaf-remote> <remote-branch>
```

## Isolate unrelated work before editing

After fetching, set `remote` and `branch` to the verified names. Inspect the
complete index and outgoing history, even after a successful fast-forward.

```sh
base=$(git rev-parse --verify "refs/remotes/$remote/$branch^{commit}") || exit 1
git status --short --branch
git diff --cached --name-status
git diff --name-status
git log --oneline --name-status "$base..HEAD"
```

With unrelated staged files, mixed edits, unexpected commits or divergent
history, leave the checkout untouched. Clone the verified Overleaf URL to a
fresh local directory outside sync mounts. Recheck the branch, use `origin`
in the new clone, and recompute `base`. Reapply only the requested hunks to
that revision. Never copy an entire mixed file or merge the development branch
just to publish one change. Do not stash, reset, clean or amend the user's work.
If edits overlap and the correct text is ambiguous, ask about those edits only.

## Review, publish, and verify

For example, to publish only `main.tex` from a clean baseline, inspect the
following results before committing. Stop if the index contains any other
change. A path-limited `git add` does not clear previously staged files.

```sh
git diff -- main.tex
git add -- main.tex
git diff --cached --check
git diff --cached
```

If nothing changed, do not manufacture a commit. Otherwise commit the reviewed
change, then review the whole range including each intermediate commit. A clean
final diff can hide a private file added and later removed.

```sh
git commit -m "Revise the main document"
tip=$(git rev-parse HEAD) || exit 1
git log --oneline --name-status "$base..$tip"
git diff --check "$base" "$tip"
git diff "$base" "$tip"
```

Publish only after that review, with authorization to sync. Recheck the remote
tip. If it moved, reconcile first and repeat the review. Disable automatic tag
following and push only the inspected commit. Check each intended remote path.

```sh
git fetch "$remote" "refs/heads/$branch" || exit 1
test "$(git rev-parse FETCH_HEAD)" = "$base" || exit 1
git -c push.followTags=false push "$remote" "$tip:refs/heads/$branch" || exit 1
git fetch "$remote" "refs/heads/$branch" || exit 1
git diff --exit-code "$tip" FETCH_HEAD -- main.tex
```

If the push outcome is uncertain, fetch and inspect before retrying. When
using a separate clone, also check that the original staged changes and HEAD
are intact. Report which checkout contains the published work. Stage only intended
files. Keep generated build artifacts out unless the project actually tracks
them. Fetch the remote and verify the intended files with Git, for example
`git show <remote>/<branch>:<path>` or a scoped diff against the pushed commit.
Concurrent web edits can create a subsequent remote commit; inspect its source
rather than force-pushing to restore a particular HEAD. An editor visit or fresh
source ZIP is optional corroboration, not the default verification step.

Keep development branches on the ordinary Git repository. Overleaf does not
support multiple branches, tags, LFS, or nested Git submodules. Symlinks become
ordinary files and executable permissions are not preserved.

Moving or renaming a Git file becomes deletion/recreation on the web side and
can lose its comments or tracked changes. Even other Git pushes may displace
annotations. If collaborators actively use them, identify the affected files
and agree on a suitable edit path before a destructive metadata change; use
the browser when retaining annotations is essential. Folder renames can leave
an empty old folder; handle this in the editor rather than guessing a delete.

## Diagnose the actual failure

- Execution restrictions first: check whether the command is running with
  network access disabled and whether process proxy variables differ from
  persistent user/system configuration. Inspect only redacted endpoints and
  relevant configuration origins, not a dump of credentials or all environment
  variables. An unreachable loopback proxy or Windows Schannel
  `AcquireCredentialsHandle` failure can come from the execution context rather
  than the Overleaf service or Git token. Use the tool's supported network
  permission/escalation path when allowed, then retry with normal Git/TLS
  settings. A restriction marker alone is not a substitute for the actual
  permission state and connection result. Do not clear injected proxies, switch
  TLS backends, or weaken certificate checks to bypass sandbox restrictions.
- Authentication failure: check token validity, username, project membership,
  and the copied integration URL. Do not substitute the web password.
- Rejected reference: confirm the branch, fetch new web edits, and inspect
  unsupported files or project limits before retrying.
- Missing Git menu: check entitlement or the instance's Git Bridge capability;
  ordinary CE does not acquire native Git by changing a user setting.
- TLS/network failure: verify DNS, certificates, proxy behavior, and the
  instance endpoint after execution permissions are resolved. A per-command
  DNS override with correct SNI may diagnose a fake-DNS proxy when permitted;
  avoid global proxy changes, fixed DDNS IPs, and TLS bypasses. A first failure
  is not a reason to replace authorized Git synchronization with browser editing.

Sources checked 2026-10-07:

- [Overleaf native Git documentation](https://docs.overleaf.com/integrations-and-add-ons/git-integration-and-github-synchronization/git-integration)
- [Git authentication tokens](https://docs.overleaf.com/integrations-and-add-ons/git-integration-and-github-synchronization/git-integration/git-integration-authentication-tokens)
