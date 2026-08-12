#!/usr/bin/env python3
"""
Replace or delete a file across all git history.

Usage (replace):
    python3 redact_file_history.py /path/to/repo path/in/repo.png --replace-with /path/to/redacted.png --push

Usage (delete entirely):
    python3 redact_file_history.py /path/to/repo path/in/repo/secret.env --push
"""
import argparse
import base64
import os
import subprocess
import sys
import tempfile


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, text=True, capture_output=True, **kw)


def ensure_filter_repo():
    """Install git-filter-repo if not present."""
    try:
        subprocess.run(
            ["git", "filter-repo", "--version"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        print("git-filter-repo not found, installing into current Python environment...")
        run([sys.executable, "-m", "pip", "install", "git-filter-repo"])


def collect_blobs(repo, target_path):
    """Return set of all blob hashes for target_path in current HEAD history."""
    os.chdir(repo)
    old_blobs = set()
    commits = run(["git", "rev-list", "HEAD"]).stdout.strip().split("\n")
    for c in commits:
        if not c:
            continue
        try:
            h = run(["git", "rev-parse", f"{c}:{target_path}"]).stdout.strip()
            old_blobs.add(h)
        except subprocess.CalledProcessError:
            continue
    return old_blobs


def verify_replacement(repo, target_path, expected_blob):
    """Ensure every historical occurrence of target_path now equals expected_blob."""
    os.chdir(repo)
    found = set()
    commits = run(["git", "rev-list", "HEAD"]).stdout.strip().split("\n")
    for c in commits:
        if not c:
            continue
        try:
            h = run(["git", "rev-parse", f"{c}:{target_path}"]).stdout.strip()
            found.add(h)
        except subprocess.CalledProcessError:
            continue
    if found == {expected_blob}:
        print("Verification PASSED: all historical blobs match the replacement.")
        return True
    print(f"Verification FAILED: found blobs {found}, expected only {expected_blob}")
    return False


def verify_deleted(repo, target_path):
    """Ensure target_path no longer exists in any historical commit."""
    os.chdir(repo)
    commits = run(["git", "rev-list", "HEAD"]).stdout.strip().split("\n")
    for c in commits:
        if not c:
            continue
        try:
            run(["git", "rev-parse", f"{c}:{target_path}"])
            print(f"Verification FAILED: {target_path} still exists in commit {c}")
            return False
        except subprocess.CalledProcessError:
            continue
    print("Verification PASSED: file removed from all history.")
    return True


def main():
    parser = argparse.ArgumentParser(
        description="Replace or delete a file across all git history, then force push."
    )
    parser.add_argument("repo", help="Absolute path to the git repository")
    parser.add_argument("target_path", help="File path inside the repo (e.g. docs/screenshot.png)")
    parser.add_argument(
        "--replace-with",
        help="Path to the sanitized replacement file. Omit to delete the file entirely.",
    )
    parser.add_argument(
        "--push", action="store_true", help="Force push the rewritten branch to origin"
    )
    parser.add_argument("--branch", default="main", help="Branch to push (default: main)")
    parser.add_argument(
        "--keep-backup", action="store_true", help="Keep the local backup-pre-redact tag"
    )
    args = parser.parse_args()

    repo = os.path.abspath(args.repo)
    if not os.path.isdir(os.path.join(repo, ".git")):
        print(f"Error: {repo} does not look like a git repository")
        sys.exit(1)

    ensure_filter_repo()

    # Collect old blobs BEFORE creating backup tag so the backup points to pre-rewrite HEAD.
    old_blobs = collect_blobs(repo, args.target_path)
    if not old_blobs:
        print(f"No historical blob found for {args.target_path}; nothing to do.")
        sys.exit(0)
    print(f"Found {len(old_blobs)} distinct historical blob(s) for {args.target_path}")

    # Remember origin URL before filter-repo removes it.
    try:
        origin_url = run(
            ["git", "-C", repo, "remote", "get-url", "origin"]
        ).stdout.strip()
    except subprocess.CalledProcessError:
        origin_url = None

    # Create local backup tag.
    run(["git", "-C", repo, "tag", "-f", "backup-pre-redact", "HEAD"])

    if args.replace_with:
        replacement_path = os.path.abspath(args.replace_with)
        if not os.path.isfile(replacement_path):
            print(f"Error: replacement file not found: {replacement_path}")
            sys.exit(1)
        with open(replacement_path, "rb") as f:
            replacement_bytes = f.read()
        expected_blob = run(
            ["git", "-C", repo, "hash-object", replacement_path]
        ).stdout.strip()

        # Build a filter-repo blob callback that swaps the old blobs for the replacement.
        old_set = repr(old_blobs)
        repl_b64 = base64.b64encode(replacement_bytes).decode("ascii")
        callback = (
            f"import base64\n"
            f"OLD = {old_set}\n"
            f'REPLACEMENT = base64.b64decode("{repl_b64}")\n'
            f"def blob_callback(blob):\n"
            f"    if blob.id in OLD:\n"
            f"        blob.data = REPLACEMENT\n"
        )

        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
            f.write(callback)
            callback_file = f.name

        try:
            run(
                [
                    "git",
                    "-C",
                    repo,
                    "filter-repo",
                    "--force",
                    "--blob-callback",
                    f"exec(open({callback_file!r}).read())",
                ]
            )
        finally:
            os.unlink(callback_file)

        ok = verify_replacement(repo, args.target_path, expected_blob)
    else:
        run(
            [
                "git",
                "-C",
                repo,
                "filter-repo",
                "--force",
                "--path",
                args.target_path,
                "--invert-paths",
            ]
        )
        ok = verify_deleted(repo, args.target_path)

    if not ok:
        print("Aborting cleanup and push because verification failed.")
        print("Restore with: git reset --hard backup-pre-redact")
        sys.exit(1)

    # Clean local dangling objects so the old unredacted blobs truly disappear locally.
    if not args.keep_backup:
        run(["git", "-C", repo, "tag", "-d", "backup-pre-redact"])
    run(["git", "-C", repo, "reflog", "expire", "--expire=now", "--all"])
    run(["git", "-C", repo, "gc", "--prune=now"])

    # Push.
    if args.push:
        if not origin_url:
            print("Could not determine origin URL; skipping push.")
            sys.exit(1)
        # filter-repo may have removed the origin remote; restore it if missing.
        try:
            run(["git", "-C", repo, "remote", "get-url", "origin"])
        except subprocess.CalledProcessError:
            run(["git", "-C", repo, "remote", "add", "origin", origin_url])
        run(["git", "-C", repo, "push", "--force-with-lease", "origin", args.branch])
        print(f"Force-pushed {args.branch} to origin.")
    else:
        print("History rewritten locally.")
        print("Run the following when ready:")
        print(f"  cd {repo}")
        print(f"  git push --force-with-lease origin {args.branch}")


if __name__ == "__main__":
    main()
