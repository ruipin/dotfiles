"""Install matching skills with author-prefixed names."""

import argparse
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

CAPITALIZATION = dict(aws="AWS", azure="Azure", gcp="GCP", ml="ML", qa="QA",
                      iot="IoT", devops="DevOps", secops="SecOps", tdd="TDD", ms365="MS365")


def declared_name(document):
    header = document.split("---\n", 2)
    if len(header) != 3 or header[0]:
        raise ValueError("Missing YAML frontmatter")

    match = re.search(r"""^name:\s*["']?([\w-]+)["']?\s*$""", header[1], re.MULTILINE)
    if not match:
        raise ValueError("Expected a skill name in the frontmatter")
    return match[1]


def discover_skills(path, excluded, author_label, alias):
    if alias and (not (path / "SKILL.md").is_file() or not re.fullmatch(r"[\w]+(?:-[\w]+)*", alias)):
        raise ValueError("--as requires a single skill directory and a hyphen-separated folder name")

    catalog = {}
    entries = [path / "SKILL.md"] if alias else sorted(path.rglob("SKILL.md"))
    for entry in entries:
        folder = alias or entry.parent.name
        if folder in excluded:
            continue
        if folder in catalog:
            raise ValueError(f"Duplicate skill folder: {folder}")

        name = declared_name(entry.read_text())
        title = " ".join(CAPITALIZATION.get(word, word.title()) for word in (alias or name).split("-"))
        catalog[folder] = (entry.parent, name, f"{author_label} {title}")

    if not catalog:
        raise ValueError(f"No skills found in {path}")

    return catalog


def install(author, path, excluded, alias=None, force=False):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", author):
        raise ValueError(f"Invalid author folder: {author}")

    destination = Path.home() / ".agents/skills" / author
    display_path = f"~/.agents/skills/{author}"
    author_label = author[0].upper() + author[1:]

    catalog = discover_skills(path, excluded, author_label, alias)

    # Resolve both collection/skill and collection/skills/skill references.
    folders = "|".join(map(re.escape, catalog))
    prefix_pattern = re.escape(path.name)
    if path.name == "skills":
        prefix_pattern = re.escape(path.parent.name) + r"(?:/skills)?"
    paths = re.compile(rf"(?<![\w/.-]){prefix_pattern}/({folders})(?![\w-])")

    # Map upstream invocations and Markdown link labels to the installed titles.
    names = {name: title for _, name, title in catalog.values()}
    names_pattern = "|".join(map(re.escape, names))
    invocation = r"\$"
    manifest = path.parent / ".claude-plugin/plugin.json"
    namespace = json.loads(manifest.read_text()).get("name") if manifest.is_file() else None
    if namespace:
        invocation += "|" + re.escape(namespace + ":")
    references = re.compile(rf"(?:{invocation})({names_pattern})(?![\w-])")
    labels = re.compile(rf"\[({names_pattern})\](?=\()")

    # Upstream catalog rows identify skills by their folder, even when the
    # human-readable label differs from the declared name.
    catalog_table = re.compile(r"^\| Skill \| Folder \|[^\n]*(?:\n\|[^\n]*)+", re.M)
    catalog_row = re.compile(r"^\| [^|\n]+ \| `([\w-]+)/` \|", re.M)

    def format_catalog_row(match):
        folder = match[1]
        if folder not in catalog:
            return match[0].replace(f"`{folder}/`", "Not installed")
        title = catalog[folder][2]
        return f"| {title} | `{display_path}/{folder}/` |"

    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination, prefix=".install-") as temp:
        for folder, (source, _, title) in catalog.items():
            copy = Path(temp) / folder
            shutil.copytree(source, copy)

            for doc in copy.rglob("*.md"):
                original = doc.read_text()
                text = paths.sub(lambda m: f"{display_path}/{m[1]}", original)
                text = references.sub(lambda m: names[m[1]], text)
                text = labels.sub(lambda m: f"[{names[m[1]]}]", text)
                text = catalog_table.sub(lambda table: catalog_row.sub(format_catalog_row, table[0]), text)

                if doc == copy / "SKILL.md":
                    text = re.sub(r"^name:.*$", f"name: {title}", text, count=1, flags=re.M)
                if text != original:
                    doc.write_text(text)

            # Keep the old directory available until its replacement is in place.
            target = destination / folder
            if target.is_symlink():
                raise SystemExit(f"Conflicting symlink: {target}")
            if target.exists() and not target.is_dir():
                raise SystemExit(f"Conflicting file: {target}")
            if force and target.is_dir():
                previous = Path(temp) / ".previous"
                target.rename(previous)
                try:
                    copy.rename(target)
                except OSError:
                    previous.rename(target)
                    raise
                shutil.rmtree(previous)
            elif target.exists():
                result = subprocess.run(["diff", "-qr", copy, target], capture_output=True, text=True)
                if result.returncode == 1:
                    raise SystemExit(f"Installed skill differs: {target}\nMove it aside to keep your edits, or rerun with --force to discard them.")
                if result.returncode:
                    raise SystemExit(result.stderr.strip() or f"Could not compare {target}")
            else:
                copy.rename(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", type=Path, required=True, help="Directory to search recursively for skills")
    parser.add_argument("--author", required=True)
    parser.add_argument("--exclude", action="append", default=[], metavar="FOLDER")
    parser.add_argument("--as", dest="alias", metavar="FOLDER", help="Rename a single skill folder and title")

    parser.add_argument("--force", action="store_true", help="Replace installed skill directories, discarding local edits")
    args = parser.parse_args()
    install(args.author, args.path.resolve(), args.exclude, args.alias, args.force)
