#!/bin/sh
# Preview every unpublished post at once.
#
# Each unpublished post lives on its own branch named post/<slug>, with the
# post already at blog/<slug>.adoc.  That branch becomes the pull request that
# publishes it.  This script merges every local post/* branch into a throwaway
# checkout in .drafts-preview/, builds it, and serves it.  Nothing is pushed,
# and the branches themselves are not changed.
#
#   scripts/drafts.sh [port]      default port 8001
set -eu

ROOT=$(git rev-parse --show-toplevel)
PREVIEW="$ROOT/.drafts-preview"
PORT=${1:-8001}
BASE=$(git -C "$ROOT" rev-parse HEAD)

if [ -e "$PREVIEW/.git" ]; then
    git -C "$PREVIEW" merge --abort 2>/dev/null || true
    git -C "$PREVIEW" checkout -q --detach "$BASE"
    git -C "$PREVIEW" reset -q --hard "$BASE"
else
    git -C "$ROOT" worktree add -q --detach "$PREVIEW" "$BASE"
fi

BRANCHES=$(git -C "$ROOT" for-each-ref --format='%(refname:short)' 'refs/heads/post/')
if [ -z "$BRANCHES" ]; then
    echo "no post/* branches to preview" >&2
    exit 1
fi

for branch in $BRANCHES; do
    if git -C "$PREVIEW" merge -q --no-edit "$branch" >/dev/null 2>&1; then
        echo "  + $branch"
    else
        git -C "$PREVIEW" merge --abort 2>/dev/null || true
        echo "  ! $branch does not merge cleanly, left out" >&2
    fi
done

exec make -C "$PREVIEW" serve PORT="$PORT"
