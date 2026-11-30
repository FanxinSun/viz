#!/bin/bash
# Install the two viz privacy hooks (commit-msg, pre-push) into the checkout it is run in.
#
#   tools/install-git-hooks.sh          (no arguments; run inside a checkout)
#
# commit-msg: refuses a commit whose message matches a private pattern.
# pre-push:   refuses a push whose commit messages, or the lines and file names that any one commit adds, match one.
# Both call tools/check_private.py of the checkout they run in, and both let
# everything pass on a machine that has no patterns file (the checker exits 0).
# Exit: 0 installed, 1 refused or failed, 2 usage or not in a checkout.
set -u

MARK='# viz check_private hook'

if [ "$#" -ne 0 ]; then
    echo "usage: tools/install-git-hooks.sh   (no arguments; run it inside a checkout)" >&2
    exit 2
fi
if ! git rev-parse --git-dir >/dev/null 2>&1; then
    echo "install-git-hooks: not inside a git checkout" >&2
    exit 2
fi

hooks_dir=$(git rev-parse --git-path hooks) || exit 1
case "$hooks_dir" in
    /*) ;;
    *) hooks_dir="$PWD/$hooks_dir" ;;
esac
mkdir -p "$hooks_dir" || exit 1

# Refuse before writing anything if one of the two is a hook that this script did not write.
for h in commit-msg pre-push; do
    f="$hooks_dir/$h"
    if [ -e "$f" ] || [ -L "$f" ]; then
        if ! grep -qxF "$MARK" "$f" 2>/dev/null; then
            echo "install-git-hooks: $f exists and is not a viz check_private hook: not overwritten, nothing installed" >&2
            exit 1
        fi
    fi
done

write_hook() {  # write_hook NAME  (the hook text is on standard input)
    local f="$hooks_dir/$1"
    cat > "$f.partial" || { rm -f "$f.partial"; return 1; }
    chmod 755 "$f.partial" && mv -f "$f.partial" "$f" || { rm -f "$f.partial"; return 1; }
}

write_hook commit-msg <<'HOOK' || exit 1
#!/bin/bash
# viz check_private hook
# Written by tools/install-git-hooks.sh. Refuses a commit message that matches a private pattern.
top=$(git rev-parse --show-toplevel) || exit 1
checker="$top/tools/check_private.py"
if [ ! -f "$checker" ]; then
    echo "viz commit-msg hook: $checker is missing: commit refused" >&2
    exit 1
fi
PY=/usr/bin/python3
[ -x "$PY" ] || PY=$(command -v python3) || { echo "viz commit-msg hook: no python3: commit refused" >&2; exit 1; }
"$PY" -I "$checker" --message "$1" || { echo "viz commit-msg hook: commit refused" >&2; exit 1; }
HOOK

write_hook pre-push <<'HOOK' || exit 1
#!/bin/bash
# viz check_private hook
# Written by tools/install-git-hooks.sh. Refuses a push whose commit messages or added lines match a private pattern.
ZERO=0000000000000000000000000000000000000000
top=$(git rev-parse --show-toplevel) || exit 1
checker="$top/tools/check_private.py"
if [ ! -f "$checker" ]; then
    echo "viz pre-push hook: $checker is missing: push refused" >&2
    exit 1
fi
PY=/usr/bin/python3
[ -x "$PY" ] || PY=$(command -v python3) || { echo "viz pre-push hook: no python3: push refused" >&2; exit 1; }
tmp=$(mktemp -d) || exit 1
trap 'rm -rf "$tmp"' EXIT
status=0
while read -r local_ref local_sha remote_ref remote_sha; do
    [ -n "$local_sha" ] || continue
    case "$local_sha" in *[!0]*) ;; *) continue ;; esac   # all zeros: a deleted ref, nothing to check
    base=$remote_sha
    case "$base" in *[!0]*) ;; *) base="" ;; esac           # all zeros: a new branch
    if [ -n "$base" ] && ! git cat-file -e "$base^{commit}" 2>/dev/null; then
        base=""                                              # the remote commit is not here: check everything
    fi
    if [ -n "$base" ]; then
        range="$base..$local_sha"
    else
        range="$local_sha"
    fi
    if ! git log --format=%B "$range" > "$tmp/commit-messages"; then
        echo "viz pre-push hook: cannot list the commits of $range: push refused" >&2
        status=1; continue
    fi
    "$PY" -I "$checker" --message "$tmp/commit-messages" || { echo "viz pre-push hook: commit messages of $local_ref refused" >&2; status=1; }
    # every commit of the range on its own: a line that one commit adds and a later one removes is still found
    if ! git rev-list "$range" > "$tmp/commits"; then
        echo "viz pre-push hook: cannot list the commits of $range: push refused" >&2
        status=1; continue
    fi
    while read -r sha; do
        if ! git -c core.quotepath=false show --format= -m --no-ext-diff --no-textconv --no-color --unified=0 \
                --src-prefix=a/ --dst-prefix=b/ "$sha" > "$tmp/changes.diff"; then
            echo "viz pre-push hook: cannot show commit $sha: push refused" >&2
            status=1; continue
        fi
        "$PY" -I "$checker" --diff < "$tmp/changes.diff" || { echo "viz pre-push hook: added lines or file names of commit $sha ($local_ref) refused" >&2; status=1; }
    done < "$tmp/commits"
done
exit $status
HOOK

echo "installed commit-msg and pre-push in $hooks_dir"
