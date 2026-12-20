#!/usr/bin/env bash
# Link local skills and install renamed copies of pinned upstream skills.
set -euo pipefail

if (($# > 1)) || [[ $# == 1 && $1 != --force ]]; then
    echo "Usage: $0 [--force]" >&2
    exit 2
fi

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
skills="$HOME/.agents/skills"

# Keep links relocatable and never replace an existing destination.
link_relative() {
    local source_path=$1 destination=$2

    if [[ -L "$destination" && "$destination" -ef "$source_path" ]]; then
        return 0
    fi

    # A dangling symlink occupies the destination even though -e is false.
    if [[ -e "$destination" || -L "$destination" ]]; then
        printf 'Expected %s to be a symlink to %s\n' "$destination" "$source_path" >&2
        return 1
    fi

    ln -srT -- "$source_path" "$destination"
}

# Set up directories
mkdir -p -- "$HOME/.codex" "$skills"

# Link the AGENTS.md file
link_relative "$root/AGENTS.md" "$HOME/.codex/AGENTS.md"

# Local skills already declare their installed names, and can be symlinked
for source_path in "$root/skills/anthropic/code-simplifier" "$root"/skills/ruipin/*; do
    [[ -f "$source_path/SKILL.md" ]] || continue

    skill=${source_path#"$root/skills/"}
    mkdir -p -- "$skills/${skill%/*}"
    link_relative "$source_path" "$skills/$skill"
done

# Upstream copies need author-specific names and matching cross-references.
git -C "$root" submodule update --init -- upstream/

python3 "$root/lib/install_renamed_skills.py" "$@" \
    --author alirezarezvani \
    --path "$root/upstream/alirezarezvani/engineering-team/skills"

python3 "$root/lib/install_renamed_skills.py" "$@" \
    --author dkstm95 --as code-simplifier \
    --path "$root/upstream/dkstm95-code-simplifier/skills/simplify"
