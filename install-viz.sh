#!/usr/bin/env bash
# install-viz.sh: puts `viz` on the PATH and installs the `viz` skill, on this machine. Idempotent; exit 0.
#   install-viz.sh              $HOME/.local/bin/viz becomes a symlink to this repository's bin/viz, and skill/SKILL.md is copied to
#                               <the brand's folder>/skills/viz/SKILL.md for each AI brand whose folder exists on the machine;
#   install-viz.sh --uninstall  removes that symlink and the skill folders it made.
# The brands' folders are those of AI-management's general/guides/colab-local-control/install-colab-cli-skill.sh:
#   Claude Code ${CLAUDE_HOME:-$HOME/.claude}, Codex ${CODEX_HOME:-$HOME/.codex}, agy ${GEMINI_CONFIG_DIR:-$HOME/.gemini/config}.
# Exit codes: 0 done; 1 an unknown argument, a missing source file, or a $HOME/.local/bin/viz that is not a symlink (never replaced).
set -euo pipefail

repo="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
target="$repo/bin/viz"
skill="$repo/skill/SKILL.md"
link="$HOME/.local/bin/viz"

brands=("Claude Code" "Codex" "agy")
folders=("${CLAUDE_HOME:-$HOME/.claude}" "${CODEX_HOME:-$HOME/.codex}" "${GEMINI_CONFIG_DIR:-$HOME/.gemini/config}")

mode="install"
case "${1:-}" in
    "") ;;
    --uninstall) mode="uninstall" ;;
    *) echo "install-viz.sh: unknown argument: $1 (usage: install-viz.sh [--uninstall])" >&2; exit 1 ;;
esac
if [ "$#" -gt 1 ]; then
    echo "install-viz.sh: one argument at most (usage: install-viz.sh [--uninstall])" >&2
    exit 1
fi

if [ "$mode" = "install" ]; then
    for req in "$target" "$skill"; do
        if [ ! -f "$req" ]; then
            echo "install-viz.sh: missing $req" >&2
            exit 1
        fi
    done
    if [ -e "$link" ] && [ ! -L "$link" ]; then
        echo "install-viz.sh: $link exists and is not a symlink: not replaced" >&2
        exit 1
    fi
    mkdir -p "$HOME/.local/bin"
    ln -sfn "$target" "$link"
    echo "linked: $link -> $target"
    for i in "${!brands[@]}"; do
        folder="${folders[$i]}"
        if [ -d "$folder" ]; then
            mkdir -p "$folder/skills/viz"
            cp "$skill" "$folder/skills/viz/SKILL.md"
            echo "installed the skill for ${brands[$i]}: $folder/skills/viz/SKILL.md"
        else
            echo "skipped ${brands[$i]}: $folder does not exist (not on this machine)"
        fi
    done
    exit 0
fi

# --uninstall: only what this script makes
if [ -L "$link" ] && [ "$(readlink -f "$link")" = "$(readlink -f "$target")" ]; then
    rm -f "$link"
    echo "removed: $link"
else
    echo "nothing to remove: $link is not a symlink to $target"
fi
for i in "${!brands[@]}"; do
    dir="${folders[$i]}/skills/viz"
    if [ -f "$dir/SKILL.md" ] && grep -qx "name: viz" "$dir/SKILL.md"; then
        rm -f "$dir/SKILL.md"
        if rmdir "$dir" 2>/dev/null; then
            echo "removed the skill for ${brands[$i]}: $dir"
        else
            echo "removed the skill for ${brands[$i]}: $dir/SKILL.md ($dir holds other files: kept)"
        fi
    else
        echo "nothing to remove for ${brands[$i]}: no viz skill in $dir"
    fi
done
exit 0
