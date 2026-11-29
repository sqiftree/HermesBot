# Profile ↔ repo sync audit — commands and depth

Worked example paths: repo `/home/vic/Hermes-Tele` (remote `git@github.com:sqiftree/HermesBot.git`, public), profile `~/.hermes`.

## 1. Classify skills, symlink-safe

```python
from pathlib import Path
import os
root = Path.home()/".hermes/skills"
manifest = dict(l.split(":", 1) for l in (root/".bundled_manifest").read_text().splitlines() if ":" in l)

for d in root.iterdir():
    if d.name.startswith("."):
        continue
    if d.is_symlink():                       # custom skill linked from the repo
        print("SYMLINK", d.name, "->", os.path.realpath(d))
    elif (d/"SKILL.md").exists():            # skill directly at root
        print("SKILL", d.name)
    else:                                    # category folder => depth 2
        for sub in d.iterdir():
            kind = "SYMLINK" if sub.is_symlink() else ("custom" if sub.name not in manifest else "bundled")
            print(kind, f"{d.name}/{sub.name}")
```

Assertions worth making:
- every dir under `repo/skills/*` resolves to a live symlink;
- no symlink resolves outside the repo (stale link to an old path);
- `git -C repo rev-list --left-right --count origin/main...main` is `0 0`.

## 2. Secret scan, working tree plus history

```bash
git -C "$REPO" ls-files
git -C "$REPO" rev-list --all --objects | awk '{print $1}' | while read s; do
  [ "$(git -C "$REPO" cat-file -t "$s")" = blob ] && git -C "$REPO" cat-file -p "$s"
done | grep -nE 'sk-[A-Za-z0-9_-]{16,}|ant_[A-Za-z0-9_-]{16,}|gsk_|AIza|nvapi-|sk-or-v1-|[0-9]{8,10}:[A-Za-z0-9_-]{30,}|BEGIN [A-Z ]*PRIVATE KEY'
```

Report only `path + pattern name + match length`; never print the matched value.

## 3. Visibility, before any commit

```bash
curl -s https://api.github.com/repos/sqiftree/HermesBot   # fields: private, visibility
```

`gh` is not guaranteed installed, and reading a public repo's metadata needs no auth.

## 4. What may be committed from `config.yaml`

| field | verdict |
|---|---|
| `providers.*.api_key_env` | safe (env var name, not a value) |
| `dashboard.basic_auth.secret` | redact — literal secret |
| `dashboard.basic_auth.password_hash` | redact — scrypt hash is offline-crackable |
| `terminal.cwd`, private `model.base_url` | machine-specific; expect edits |
| `model.deafault` (typo duplicate) | report; it does not take effect |

Small credential-free files (e.g. the agent's persona file) are safe to track.

## 5. Configuration parity

Diff **key names only** between the live profile and the repo's example template. Keys the live profile needs but the example omits must be documented as manual steps; keys the example has but nothing reads are leftovers — say so instead of copying them over.

## 6. Distribution readiness

- SSH remote ⇒ new machine needs its own key; HTTPS plus a token is the fallback.
- Setup scripts that write model provider/default into `config.yaml` will pin whatever they were authored with; if the live profile has since moved to a different provider (e.g. a custom OpenAI-compatible router), a fresh machine silently gets the old chain. Report the drift.
- Cron state is a SQLite database under the profile's cron dir, not text — it cannot be reviewed in a diff or committed; reproduce jobs, not the DB.

## 7. Report shape

```
1. Skill sync      PASS — 2 custom linked, 0 unlinked, origin in sync
2. Distribution    WARN — SSH remote; setup script pins gemini-3.8-flash vs live custom/deepseek-v4-flash
3. Config backup   BLOCKED — repo public; dashboard.basic_auth.secret + password_hash must be redacted
Secret scan        PASS — 0 hits in N tracked files, 0 in M commits
```

End by asking which actions to run and whether to commit on `main` or via branch/PR.
