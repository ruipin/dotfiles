#!/usr/bin/env bash
# Link local skills and install renamed copies of pinned upstream skills.
set -euo pipefail

if (($# > 1)) || [[ $# == 1 && $1 != --force ]]; then
    echo "Usage: $0 [--force]" >&2
    exit 2
fi

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
skills="$HOME/.agents/skills"

# Keep links relocatable and let ln report a conflict if a destination is occupied.
link_relative() {
    local source_path=$1 destination=$2

    if [[ ! -L "$destination" || ! "$destination" -ef "$source_path" ]]; then
        ln -srT -- "$source_path" "$destination"
    fi
}

mkdir -p -- "$HOME/.codex" "$skills"
link_relative "$root/AGENTS.md" "$HOME/.codex/AGENTS.md"

git -C "$root" submodule update --init -- upstream/

# Local skills already declare their installed names.
for skill in anthropic/code-simplifier ruipin/adversarial-engineering-team ruipin/readable-code; do
    mkdir -p -- "$skills/${skill%/*}"
    link_relative "$root/skills/$skill" "$skills/$skill"
done

# Upstream copies need author-specific names and matching cross-references.
python3 "$root/lib/install_renamed_skills.py" "$@" \
    --author alirezarezvani \
    --path "$root/upstream/alirezarezvani/engineering-team/skills"

python3 "$root/lib/install_renamed_skills.py" "$@" \
    --author dkstm95 --as code-simplifier \
    --path "$root/upstream/dkstm95-code-simplifier/skills/simplify"
