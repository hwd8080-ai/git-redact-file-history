---
name: git-redact-file-history
description: Rewrite git history to replace or delete a file that contains sensitive data (API keys, names, unredacted screenshots, etc.), then force push safely.
agent_created: true
---

# git-redact-file-history

This skill handles the situation where a sensitive file has already been committed to git and pushed to a remote. It rewrites history so the sensitive content disappears from every commit, not just the latest one.

**When to use this skill:**

- A screenshot with real names, emails, keys, or internal URLs was committed to a public/private repo.
- A `.env`, credential, or secret file was accidentally pushed.
- A binary or text file needs to be replaced by a sanitized version across all history.

**When NOT to use this skill:**

- The secret is an API key or token that may already have been cloned by others. First rotate/revoke the credential on the provider side; rewriting git history alone cannot prevent abuse.
- There are other contributors actively working on the same branch. Force rewriting history will invalidate their local branches and open PRs.

## Before starting

1. If the leaked data is a credential, rotate or revoke it immediately at the provider.
2. Make sure the repo is backed up locally or pushed to a place you control. The built-in script creates a `backup-pre-redact` tag as an extra safety net.
3. Prepare the replacement file (e.g. a redacted screenshot or sanitized text file). Keep it outside the repo to avoid committing it before the rewrite.

## Quick script approach

Use the bundled script for the common replace-then-push flow.

### Replace a file across history

```bash
python3 ~/.workbuddy/skills/git-redact-file-history/scripts/redact_file_history.py \
  /path/to/repo \
  docs/screenshots/session-detail.png \
  --replace-with /path/to/redacted/session-detail.png \
  --push
```

What the script does:

1. Installs `git-filter-repo` if missing.
2. Collects every historical blob hash for `docs/screenshots/session-detail.png`.
3. Creates a local `backup-pre-redact` tag pointing to the current `HEAD`.
4. Runs `git filter-repo` to swap each old blob with the redacted file contents.
5. Verifies that every occurrence of the file in history now has the same blob hash as the replacement.
6. Removes the backup tag, expires reflog, and runs `git gc --prune=now` to purge local dangling copies of the old blob.
7. Restores the `origin` remote if `filter-repo` removed it and pushes with `--force-with-lease`.

### Delete a file entirely from history

```bash
python3 ~/.workbuddy/skills/git-redact-file-history/scripts/redact_file_history.py \
  /path/to/repo \
  path/to/secret.env \
  --push
```

Omit `--replace-with` to remove the file from every commit instead of replacing it.

### Dry run (no push)

Remove `--push` to rewrite history locally and inspect the result before forcing it to the remote.

## Manual approach

If the script cannot be used, run the same steps manually.

### 1. Install git-filter-repo

```bash
pip install git-filter-repo
```

Do not use `git filter-branch` for binary files or for replacing file contents; it frequently fails to apply the change across all commits and leaves old blobs behind. `git-filter-repo` is the modern replacement.

### 2. Back up current HEAD

```bash
cd /path/to/repo
git tag -f backup-pre-redact HEAD
```

### 3. Replace a file

First collect the old blob hashes:

```bash
TARGET="docs/screenshots/session-detail.png"
REPLACEMENT="/path/to/redacted/session-detail.png"
git rev-list HEAD | while read -r c; do
  git rev-parse "$c:$TARGET" 2>/dev/null
done | sort -u
```

Then run `filter-repo` with a blob callback. Save this as `/tmp/cb.py`, replacing the hashes with the real ones:

```python
import base64
OLD = {"9822dd572324b8e1b6c5810bf129802f4626b2ae", "ac6999f3b9d24d0cd4d292241987f4cbdac84736"}
REPLACEMENT = base64.b64decode("...base64-of-redacted-file...")
def blob_callback(blob):
    if blob.id in OLD:
        blob.data = REPLACEMENT
```

Then:

```bash
git filter-repo --force --blob-callback "exec(open('/tmp/cb.py').read())"
```

### 4. Delete a file

```bash
git filter-repo --force --path path/to/secret.env --invert-paths
```

### 5. Verify the rewrite

For a full walkthrough of why commit-hash changes alone are insufficient, how the blob hash works, and a stricter one-shot comparison check, see `references/verify_history_clean.md` (grep: `verify_history_clean`, `blob hash`, `sort -u`).

Check that every historical occurrence now has only the replacement blob hash:

```bash
REDACTED=$(git hash-object docs/screenshots/session-detail.png)
git rev-list HEAD | while read -r c; do
  git ls-tree -r "$c" | grep 'session-detail.png'
done | awk '{print $3}' | sort -u
```

Expected output: exactly one line matching `$REDACTED`.

Confirm the old unredacted blobs are no longer referenced:

```bash
git rev-list --all --objects | grep -E '^OLD_HASH1|^OLD_HASH2'
```

If no output appears, the old blobs are gone from the graph.

### 6. Clean local dangling objects

```bash
git tag -d backup-pre-redact
git reflog expire --expire=now --all
git gc --prune=now
```

### 7. Force push

```bash
git push --force-with-lease origin main
```

Use `--force-with-lease` instead of `--force` so the push fails if someone else pushed to the same branch while you were rewriting.

## Important caveats

- **Rewriting history does not delete clones that already exist.** Anyone who forked or cloned the repo before the force push may still have the old sensitive file. Rotate credentials and consider whether names/faces need additional mitigation.
- **Force push invalidates other contributors' branches.** Coordinate before rewriting a shared branch.
- **GitHub may cache dangling objects briefly.** If the repo is public and highly sensitive, open a GitHub support ticket to request cache invalidation after the force push.
- **Do not commit the sanitized file first and then rewrite.** Prepare the replacement outside the repo; committing it first creates another copy that may itself need rewriting.
- **Test on a copy of the repo first if unsure.** The backup tag makes recovery easy: `git reset --hard backup-pre-redact`.

## Recovery

If the rewrite goes wrong, restore from the backup tag:

```bash
git reset --hard backup-pre-redact
```

If the `origin` remote was removed by `filter-repo`, re-add it:

```bash
git remote add origin https://github.com/OWNER/REPO.git
```
