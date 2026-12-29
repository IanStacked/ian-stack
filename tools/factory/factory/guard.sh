#!/bin/sh
# Git runs this in place of each of a project's own hooks: in a Factory agent's copy of the project, and in your chats
# with the push-guard add-on.
# It refuses a push that would overwrite commits or delete the main branch, and a commit or push that adds a secret.
# Then it runs the project's own hook.

hook=${0##*/}
guard=${0%/*}

secret='(-----BEGIN [A-Z0-9 ]*PRIVATE KEY'
secret="$secret|gh[pos]_[A-Za-z0-9_]{20}|github_pat_[A-Za-z0-9_]{20}|[^A-Za-z0-9]sk-(ant|proj)-[A-Za-z0-9_-]{20}"
secret="$secret|AKIA[0-9A-Z]{16}|[sr]k_live_[A-Za-z0-9]{16})"

# check <Commit or Push> <how git marks an added line> <the git command that shows what is new>
check() {
    what=$1 mark=$2
    shift 2
    # Each `(` before a pattern is for the sh on a Mac, which can't read a `case` inside `$()` without it.
    file=$("$@" --name-only -z --diff-filter=ACMR | tr '\0' '\n' | while IFS= read -r path; do
        case ${path##*/} in
        (.env*.example | .env*.sample | .env*.template) ;;
        (.env | .env.* | *.pem | *.key | id_rsa | id_ed25519 | serviceAccountKey.json | telegram.toml | .secrets.sh)
            printf '%s\n' "$path"
            break ;;
        esac
    done)
    if [ -n "$file" ]; then
        echo "$what refused: $file is a kind of file that holds secrets. Take it out of the commits, not only out of the folder." >&2
        exit 1
    fi
    # The name of the file is kept from the line above its changes, and printed if one of them has a secret.
    file=$("$@" -p -U0 --text --no-prefix --no-color --no-ext-diff --no-textconv | LC_ALL=C sed -nE "
        /^$mark/{
            /$secret/{
                g
                p
                q
            }
        }
        /^\+\+\+ /h")
    if [ -n "$file" ]; then
        echo "$what refused: a line added to ${file#+++ } looks like a live key or token. Take it out of the commits, not only out of the file." >&2
        exit 1
    fi
}

# For a merge, git leaves out changes that .gitattributes hides, even with --text. So git runs where there is no such
# file: in the guard's own folder, with no index.
elsewhere() {
    GIT_INDEX_FILE=$guard/none git -C "$guard" --git-dir="$(git rev-parse --absolute-git-dir)" --work-tree="$guard" "$@"
}

if [ "$hook" = pre-commit ]; then
    if git rev-parse -q --verify MERGE_HEAD >/dev/null; then
        # In a merge, a line that neither side had is marked twice.
        check Commit '\+\+' elsewhere diff --cc "$(git write-tree)" HEAD MERGE_HEAD
    else
        check Commit '\+' git diff --cached
    fi
fi

if [ "$hook" = pre-push ]; then
    # Git gives a line for each branch. A commit of all zeros means there is none.
    lines=$(cat)
    printf '%s\n' "$lines" | while read -r _ new branch old; do
        case $old in *[!0]*) ;; *) old= ;; esac  # a new branch
        case $new in
        *[!0]*)
            if [ "$old" ] && ! git merge-base --is-ancestor "$old" "$new" 2>/dev/null; then
                echo "Push refused: $branch has commits that this push would overwrite, or that are not fetched here yet." >&2
                exit 1
            fi
            check Push '\+' git log --format= --no-merges "$new" --not --remotes="$1" $old
            check Push '\+\+' elsewhere log --format= --merges --cc "$new" --not --remotes="$1" $old
            continue ;;
        esac
        case $old$branch in ?*refs/heads/main | ?*refs/heads/master)
            echo "Push refused: it would delete $branch." >&2
            exit 1 ;;
        esac
    done || exit 1
    # What add-ons say at a push. They can't stop it.
    for program in "$HOME"/.config/shared-memory/at-push/*; do
        [ -x "$program" ] && printf '%s\n' "$lines" | "$program" "$1" >&2 || :
    done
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
