# git-redact-file-history

A [WorkBuddy](https://workbuddy.ai) skill that rewrites git history to replace or delete a file containing sensitive data (API keys, real names, unredacted screenshots, etc.), so the content disappears from **every** commit — not just the latest one — then force-pushes safely.

## Install

Clone into your WorkBuddy skills directory:

```bash
git clone https://github.com/hwd8080-ai/git-redact-file-history.git \
  ~/.workbuddy/skills/git-redact-file-history
```

## Usage

Replace a file across all history (e.g. a screenshot that leaks a real name):

```bash
python3 ~/.workbuddy/skills/git-redact-file-history/scripts/redact_file_history.py \
  /path/to/repo \
  docs/screenshots/leak.png \
  --replace-with /path/to/redacted.png \
  --push
```

Delete a file entirely from history (e.g. a leaked `.env`):

```bash
python3 ~/.workbuddy/skills/git-redact-file-history/scripts/redact_file_history.py \
  /path/to/repo \
  path/to/secret.env \
  --push
```

Omit `--push` to rewrite history locally and inspect the result first.

See `SKILL.md` for the full manual workflow, verification steps, and caveats — including the important warning that force-pushing does **not** reclaim copies that were already forked or cloned, and that leaked credentials should be rotated at the provider regardless.
