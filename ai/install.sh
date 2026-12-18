#!/usr/bin/env bash
set -euo pipefail

if (( $# > 1 )) || [[ $# == 1 && $1 != --force ]]; then
    echo "Usage: $0 [--force]" >&2
    exit 2
fi

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
skills="$HOME/.agents/skills"
mkdir -p -- "$HOME/.codex" "$skills"

# Keep links relocatable and let ln report a conflict if a destination is occupied.
link_relative() {
    if [[ ! -L "$2" || ! "$2" -ef "$1" ]]; then
        ln -srT -- "$1" "$2"
    fi
}

link_relative "$root/AGENTS.md" "$HOME/.codex/AGENTS.md"

# Use the upstream revisions pinned by this dotfiles checkout.
git -C "$root" submodule update --init -- upstream/

# The converted Anthropic skill already declares its installed name.
mkdir -p -- "$skills/anthropic"
link_relative "$root/skills/anthropic/code-simplifier" "$skills/anthropic/code-simplifier"

# Keep author-specific names and cross-references in installed copies.
python3 "$root/lib/install_renamed_skills.py" "$@" \
    --path "$root/upstream/alirezarezvani/engineering-team/skills" --author alirezarezvani

python3 "$root/lib/install_renamed_skills.py" "$@" \
    --path "$root/upstream/dkstm95-code-simplifier/skills/simplify" --author dkstm95 --as code-simplifier
