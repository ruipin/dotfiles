"""Install matching skills with author-prefixed names."""

import argparse
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple

CAPITALIZATION = {
    "aws": "AWS",
    "azure": "Azure",
    "devops": "DevOps",
    "gcp": "GCP",
    "iot": "IoT",
    "ml": "ML",
    "ms365": "MS365",
    "qa": "QA",
    "secops": "SecOps",
    "tdd": "TDD",
}


class Skill(NamedTuple):
    """An upstream directory, its declared name and its installed title."""

    source: Path
    name: str
    title: str


def declared_name(document: str) -> str:
    """Read a simple skill name from the opening YAML frontmatter."""
    header = document.split("---\n", 2)
    if len(header) != 3 or header[0]:
        raise ValueError("Missing YAML frontmatter")

    match = re.search(r"""^name:\s*["']?([\w-]+)["']?\s*$""", header[1], re.MULTILINE)
    if not match:
        raise ValueError("Expected a skill name in the frontmatter")

    return match[1]


def discover_skills(path, excluded, author_label, alias):
    """Index skills by installation folder. An alias selects only the root skill."""
    if alias:
        entry = path / "SKILL.md"
        if not entry.is_file() or not re.fullmatch(r"\w+(?:-\w+)*", alias):
            raise ValueError("--as requires a single skill directory and a hyphen-separated folder name")
        entries = [entry]
    else:
        entries = sorted(path.rglob("SKILL.md"))

    catalog = {}
    for entry in entries:
        folder = alias or entry.parent.name
        if folder in excluded:
            continue
        if folder in catalog:
            raise ValueError(f"Duplicate skill folder: {folder}")

        name = declared_name(entry.read_text())
        words = (alias or name).split("-")
        title = " ".join(CAPITALIZATION.get(word, word.title()) for word in words)
        catalog[folder] = Skill(entry.parent, name, f"{author_label} {title}")

    if not catalog:
        raise ValueError(f"No skills found in {path}")

    return catalog


def build_reference_rewriter(path, catalog, display_path):
    """Build a reusable Markdown rewriter for an installed skill collection.

    Upstream skills refer to each other by their original names and directory layout.
    Installation changes both, so the returned function updates copied documentation:

    - Replace collection-relative skill paths with installed paths.
    - Replace invocations and Markdown link labels with author-prefixed titles.
    - Update catalog rows with installed titles and paths or mark unavailable skills.

    Compile the patterns once for all documents in the collection.
    """
    # Upstream documentation uses both collection/skill and collection/skills/skill.
    # Match through the skill folder so paths within the skill survive relocation.
    folders = "|".join(map(re.escape, catalog))
    prefix = re.escape(path.name)
    if path.name == "skills":
        prefix = re.escape(path.parent.name) + r"(?:/skills)?"
    paths = re.compile(rf"(?<![\w/.-]){prefix}/({folders})(?![\w-])")

    # Both $skill and namespace:skill resolve to the same installed title.
    # Read the namespace from the plugin manifest because it can differ from
    # the directory name (e.g. engineering-skills in engineering-team).
    titles = {skill.name: skill.title for skill in catalog.values()}
    names = "|".join(map(re.escape, titles))
    invocation = r"\$"
    manifest = path.parent / ".claude-plugin/plugin.json"
    if manifest.is_file():
        namespace = json.loads(manifest.read_text()).get("name")
        if namespace:
            invocation += "|" + re.escape(namespace + ":")

    # Avoid matching a skill name at the start of a longer name.
    # Match only the Markdown link label here. Path substitution handles the destination.
    references = re.compile(rf"(?:{invocation})({names})(?![\w-])")
    labels = re.compile(rf"\[({names})\](?=\()")

    # Restrict row substitutions to skill catalogs. Other tables may list
    # unrelated folders in the same column format.
    catalog_table = re.compile(r"^\| Skill \| Folder \|[^\n]*(?:\n\|[^\n]*)+", re.MULTILINE)
    catalog_row = re.compile(r"^\| [^|\n]+ \| `([\w-]+)/` \|", re.MULTILINE)

    def format_catalog_row(match):
        """Identify skills by folder because table labels can differ from declared names."""
        folder = match[1]
        if folder not in catalog:
            return match[0].replace(f"`{folder}/`", "Not installed")

        return f"| {catalog[folder].title} | `{display_path}/{folder}/` |"

    def rewrite(text: str) -> str:
        """Rewrite references throughout a document but only change rows in skill tables."""
        text = paths.sub(lambda match: f"{display_path}/{match[1]}", text)
        text = references.sub(lambda match: titles[match[1]], text)
        text = labels.sub(lambda match: f"[{titles[match[1]]}]", text)
        return catalog_table.sub(lambda table: catalog_row.sub(format_catalog_row, table[0]), text)

    return rewrite


def stage_skill(skill: Skill, staged: Path, rewrite_references):
    """Copy the skill, update Markdown references and rename only its root entry."""
    shutil.copytree(skill.source, staged)
    for document in staged.rglob("*.md"):
        original = document.read_text()
        updated = rewrite_references(original)
        if document == staged / "SKILL.md":
            updated = re.sub(r"^name:.*$", f"name: {skill.title}", updated, count=1, flags=re.MULTILINE)

        if updated != original:
            document.write_text(updated)


def install_staged_skill(staged: Path, target: Path, force: bool):
    """Install a new skill or require an identical directory unless replacement is forced."""
    if target.is_symlink():
        raise SystemExit(f"Conflicting symlink: {target}")
    if not target.exists():
        staged.rename(target)
        return
    if not target.is_dir():
        raise SystemExit(f"Conflicting file: {target}")

    if not force:
        result = subprocess.run(["diff", "-qr", staged, target], check=False, capture_output=True, text=True)
        if result.returncode == 1:
            raise SystemExit(f"Installed skill differs: {target}\nMove it aside to keep your edits, or rerun with --force to discard them.")
        if result.returncode:
            raise SystemExit(result.stderr.strip() or f"Could not compare {target}")
        return

    # Keep the original in the staging directory until the replacement succeeds.
    previous = staged.parent / ".previous"
    target.rename(previous)
    try:
        staged.rename(target)
    except OSError:
        previous.rename(target)
        raise
    shutil.rmtree(previous)


def install(author, path, excluded, alias=None, force=False):
    """Stage and install one skill at a time under the author's directory."""
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", author):
        raise ValueError(f"Invalid author folder: {author}")

    author_label = author[0].upper() + author[1:]
    catalog = discover_skills(path, excluded, author_label, alias)
    display_path = f"~/.agents/skills/{author}"
    rewrite_references = build_reference_rewriter(path, catalog, display_path)

    # Stage on the destination filesystem so renames cannot cross devices.
    destination = Path.home() / ".agents/skills" / author
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination, prefix=".install-") as temp:
        for folder, skill in catalog.items():
            staged = Path(temp) / folder
            stage_skill(skill, staged, rewrite_references)
            install_staged_skill(staged, destination / folder, force)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", type=Path, required=True, help="Directory to search recursively for skills")
    parser.add_argument("--author", required=True)
    parser.add_argument("--exclude", action="append", default=[], metavar="FOLDER")
    parser.add_argument("--as", dest="alias", metavar="FOLDER", help="Rename a single skill folder and title")
    parser.add_argument("--force", action="store_true", help="Replace installed skill directories, discarding local edits")
    args = parser.parse_args()

    install(args.author, args.path.resolve(), args.exclude, args.alias, args.force)
