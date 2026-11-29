---
name: hermes-profile-repo-sync
description: Audit/sync a Hermes profile against a git repo, safely.
version: 1.0.0
author: Yashif
license: MIT
metadata:
  hermes:
    tags: [hermes, git, backup, security, sync]
    related_skills: [hermes-gateway-ops, hermes-agent, github]
---

# Hermes Profile ↔ Repo Sync

## When to Use
- Syncing the Hermes profile directory with a git repo (custom skills, plugins, config backups).
- Deciding what of the profile may be committed to a public repo.
- Preparing a profile to be reproduced on another machine, or auditing whether an existing sync has gaps.
- Any request along the lines of "sync my Hermes environment" / "update the skills to the repo".

## Rules that decide everything
- **Bundled skills never enter the repo.** The profile's skill manifest (`.bundled_manifest`, `name:hash` per line) is the authoritative list of Hermes-managed skills; updates overwrite them. Custom = directory present minus manifest names.
- **Link, don't copy.** Repo skill → symlink in the profile skill dir; same for custom model-provider plugins. The repo's installers `rm -rf` the target then re-link, so they are safe to re-run.
- **Third-party vs catalog plugins stay out.** A plugin with its own git remote updates via `git pull` in its own dir; a catalog plugin (pinned sha in its catalog metadata) is reinstalled from the catalog.
- **Assume the repo is public until checked.** A profile `config.yaml` carries real credentials in `dashboard.basic_auth.secret` and `dashboard.basic_auth.password_hash` — redact both before committing. API keys are stored only as `*_api_key_env` names, so those are safe.
- **Compare configuration by key name, never by value.** When checking parity between the profile and the repo's example template, print missing/inactive *names* only; never echo a secret to the transcript.
- **Audit-first is the user's expectation.** Audit read-only, report PASS/WARN/BLOCKED per area with the exact blocker named, then wait for explicit approval. A tentative answer or a timed-out prompt means stop — never execute on silence.

## Procedure
1. Enumerate live skills and classify against the manifest; verify every repo skill has a working symlink and no repo skill is left unlinked.
2. Secret-scan tracked files **and every blob in history** (`git rev-list --all --objects` + `cat-file -p`). Clean history is a PASS; a hit means rewrite before anything else.
3. Check repo visibility (public metadata on `api.github.com/repos/<owner>/<repo>`) before proposing commits.
4. List configuration keys the live profile needs but the repo's example template omits — names only.
5. Report distribution gaps: an SSH remote needs a key on the new machine; setup scripts that pin model defaults drift from a live profile.

Full command set, regexes, and pitfalls: `references/profile-repo-sync-audit.md`.

## Pitfalls
- `Path.rglob()` does not descend into symlinked skill dirs, so an audit built on it reports "0 custom skills" and misses exactly the ones already synced. Walk with `iterdir()` + `is_symlink()`.
- A scanner that reads only the working tree misses anything committed then deleted; commit messages boasting an "active key" are a hint to scan history.
- The bot and the native gateway read differently-named allow-list variables from different files; that mismatch is expected, do not "fix" it.
- Duplicate or typo'd YAML keys (`model.deafault` beside `model.default`) load without error; report them, never assume the typo'd one is live, and fix the live file with a byte-backup first before touching the committed copy.
- Writing a commit message through a heredoc fails when the text contains `&` (the terminal guard reads it as backgrounding). Use repeated `-m` flags for the commit message instead.
- After `install_skills.sh` re-links skills (`rm -rf` then symlink), the `skill_manage` tool can report "not found in active profile" while the CLI still lists them. Edit the repo copy of the SKILL.md directly and refresh with a new session; `hermes skills list` is the reliable check.
