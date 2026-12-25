#!/bin/sh
# In a Factory agent's copy of a project, git runs this in place of each of the project's own hooks.
# It refuses a push that would overwrite commits or delete the main branch, then runs the project's own hook.

hook=${0##*/}
guard=${0%/*}

if [ "$hook" = pre-push ]; then
    # Git gives a line for each branch. A commit of all zeros means there is none.
    lines=$(cat)
    printf '%s\n' "$lines" | while read -r _ new branch old; do
        case $old in *[!0]*) ;; *) continue ;; esac  # a new branch
        case $new in
        *[!0]*)
            git merge-base --is-ancestor "$old" "$new" 2>/dev/null && continue
            echo "Push refused: $branch has commits that this push would overwrite, or that are not fetched here yet." >&2
            exit 1 ;;
        esac
        case $branch in refs/heads/main | refs/heads/master)
            echo "Push refused: it would delete $branch." >&2
            exit 1 ;;
        esac
    done || exit 1
fi

# The folder git would use without the guard. Settings that came with this one command are left out, because
# another guard may be attached that way, and it has already run.
own=$(unset GIT_CONFIG_COUNT GIT_CONFIG_PARAMETERS
    git config --type=path --get-all core.hooksPath | grep -vxF "$guard" | tail -n 1)
own=${own:-$(git rev-parse --git-common-dir)/hooks}/$hook
[ -f "$own" ] && [ -x "$own" ] || exit 0
[ "$hook" = pre-push ] || exec "$own" "$@"
printf '%s' "${lines:+$lines
}" | "$own" "$@"
