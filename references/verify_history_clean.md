# Verify git history is fully cleaned

After rewriting history with `git filter-repo`, do not rely on the commit hash alone to
confirm the sensitive file is gone. A rewritten commit hash only proves the history was
rewritten; it does NOT prove the old file contents are gone from every commit. Use the
checks below to confirm the rewrite actually landed.

## Why commit hash is not enough

`git filter-repo` changes every commit hash downstream of the rewrite. If you open the
latest commit on GitHub and see `0 files changed`, that is expected: the parent commit
already received the sanitized blob during the rewrite, so the last commit has nothing new
to diff. This is a sign of success, not failure — but it does not tell you whether an
earlier commit still hides the unredacted content.

## Key concept: the blob hash

In git, a file's content is stored as a `blob`. Two files with identical bytes share one
blob hash; files with different bytes always have different hashes. So:

- unredacted screenshot → one hash (e.g. `9822dd57…`, `ac6999f3…`)
- redacted screenshot → a different hash (e.g. `15e80583…`)

To prove the history is clean, confirm that **every** commit containing the file resolves
to the redacted hash, and that no commit still resolves to an old hash.

## Method 1: enumerate every historical blob (most thorough, local)

```bash
cd /path/to/repo

# Hash of the current (redacted) working-tree file
REDACTED=$(git hash-object docs/screenshots/session-detail.png)

# Walk every commit, extract the blob hash of the target file, dedupe
git rev-list HEAD | while read -r c; do
  git ls-tree -r "$c" | grep 'session-detail.png'
done | awk '{print $3}' | sort -u
```

`git ls-tree -r "$c"` prints `100644 blob <hash>\t<path>` per file. `awk '{print $3}'`
extracts the blob hash column. After `sort -u`:

- If the output is **exactly one line** and it equals `$REDACTED`, every historical
  occurrence of the file is the redacted version.
- If there are **two or more lines**, at least one commit still holds a different (likely
  unredacted) version — the rewrite missed something.

### Stricter one-shot comparison

To avoid the manual eyeball check, compare the deduped set directly against `$REDACTED`:

```bash
UNIQUE=$(git rev-list HEAD | while read -r c; do
  git ls-tree -r "$c" | grep 'session-detail.png'
done | awk '{print $3}' | sort -u)

if [ "$(echo "$UNIQUE" | tr '\n' ' ')" = "$REDACTED " ]; then
  echo "OK: all historical versions are the redacted file"
else
  echo "STILL HAS OTHER VERSIONS:"
  echo "$UNIQUE"
fi
```

## Method 2: confirm old blobs are unreferenced

If the old unredacted blob hashes are known, prove they no longer appear anywhere in the
object graph:

```bash
git rev-list --all --objects | grep -E '^9822dd572324|^ac6999f3b9d24'
```

No output means those blobs are gone from every branch/tag. (Note: after
`gc --prune=now` with expired reflog, they are also purged from the local object store;
before that they may still exist as dangling objects even if unreferenced.)

To check the local object store directly:

```bash
git cat-file -e 9822dd572324b8e1b6c5810bf129802f4626b2ae 2>/dev/null \
  && echo "OLD BLOB STILL EXISTS" || echo "OLD BLOB PURGED"
```

## Method 3: spot-check a specific old commit on GitHub

Open the commit on GitHub and view the file:

```
https://github.com/OWNER/REPO/blob/<commit-hash>/docs/screenshots/session-detail.png
```

Pick an older commit that originally contained the screenshot (check the commits list,
not the latest one). If it shows the redacted image, that commit is clean. This method
only samples individual commits — use Method 1 for full coverage.

## What "fully clean" does NOT guarantee

Even when all three checks pass on the remote:

- Anyone who **forked or cloned** the repo before the force push may still have the old
  file locally. History rewriting cannot reach those copies.
- GitHub may keep **dangling objects** in cache briefly. For a public, highly sensitive
  repo, open a GitHub support ticket to request cache invalidation after the force push.

If the leaked data is a credential, rotate/revoke it at the provider regardless of git
cleanup — that is the only real mitigation.
