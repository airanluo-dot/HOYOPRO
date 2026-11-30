#!/usr/bin/env bash
# The data branch contains exactly the most recent validated state, artwork and API.
set -euo pipefail
operation=${1:?Specify restore or save}
store=${2:?Specify the data worktree outside this checkout}
branch=hoyo-snapshots-v1
marker=.hoyo-snapshot-v1

case "$operation" in
  restore)
    if git ls-remote --exit-code --heads origin "refs/heads/$branch" > /dev/null; then
      git fetch --depth=1 origin "refs/heads/$branch"
      git worktree add --detach "$store" FETCH_HEAD
      test -f "$store/$marker" || { echo 'Unrecognized data branch. Stopping.' >&2; exit 1; }
      for name in state public/assets public/data; do
        mkdir -p "$name"
        rsync -a --checksum --delete "$store/$name/" "$name/"
      done
      python3 scripts/restore-game-art.py
      git -C "$store" rev-parse HEAD > "$store/.git-prior-hoyo-oid"
    else
      result=$?
      test "$result" = 2 || exit "$result"
      git worktree add --detach "$store" HEAD
      git -C "$store" switch --orphan new-hoyo-snapshots
      mkdir -p state
      if [[ ! -e state/records.json.gz && -e config/initial-state.json.gz ]]; then
        cp config/initial-state.json.gz state/records.json.gz
      fi
      touch "$store/$marker" "$store/.git-prior-hoyo-oid"
    fi
    ;;
  save|save-state)
    test -f "$store/$marker"
    prior=$(cat "$store/.git-prior-hoyo-oid")
    paths=(state public/assets public/data)
    if [[ "$operation" == save-state ]]; then
      # Preserve the last published payload; persist only retry deadlines and failure counters.
      paths=(state)
      if [[ -z "$prior" ]]; then
        git archive HEAD public/data public/assets | tar -x -C "$store"
      fi
    fi
    for name in "${paths[@]}"; do
      mkdir -p "$store/$name"
      rsync -a --checksum --delete "$name/" "$store/$name/"
    done
    git -C "$store" add -f -- "$marker" state public/assets public/data
    tree=$(git -C "$store" write-tree)
    # State retains per-record revision history. A parentless commit bounds branch history.
    new=$(git -C "$store" -c user.name='github-actions[bot]' -c user.email='41898282+github-actions[bot]@users.noreply.github.com' commit-tree "$tree" -m "Validated snapshot ${GITHUB_RUN_ID:-local}")
    git push --force-with-lease="refs/heads/$branch:$prior" origin "$new:refs/heads/$branch"
    ;;
  *) exit 2 ;;
esac
