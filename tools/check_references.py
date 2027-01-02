"""Report references in the docs and the vault to things that do not exist.

The vault is the folder with the notes of the project. It is not in git.

    .venv/Scripts/python.exe tools/check_references.py

In README.md and docs/, the script checks the text between backticks:

- a route of the local service, with its method if one is given;
- a path, with its line number if one is given (see `path_problems`);
- a name of several parts, such as voxel_size or SceneSpec. It must occur
  somewhere in the code. A name of one word, such as scores, is not checked.

In the vault, it checks paths, links between notes ([[note]]) and commits.
Names are not checked there, because a note can name something that is only
planned or that was removed.

Three places are left out: CHANGELOG.md, whose entries name what was removed,
and the older notes in docs/superpowers/ and vault/archive/.

Notes
-----
Run the script in the main folder of the repository. A git worktree does not
have the files that git ignores, such as design/. The notes in the vault name
them, and the script would report them as missing.

A line number is reported only if the file has fewer lines. The script does not
see that the text of a line has moved.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UNCHECKED_DOCS = "superpowers"
# Files that a script makes and git ignores. The docs name them.
NOT_IN_A_FRESH_CHECKOUT = {"app/openapi.json"}

CODE_FOLDERS = ("src", "app/src", "app/scripts", "configs", "tools", "tests", "install", "pyproject.toml", "mkdocs.yml")
# Files that can contain a name which the code no longer has: the results of a
# build, data, and this check with its test.
NOT_THE_CODE = ("ui_static/", "example_projects/", "generated_types.ts", "check_references.py", "test_docs_references.py")
CODE_TEXT = (".py", ".ts", ".tsx", ".mjs", ".yaml", ".yml", ".toml", ".json")
# Commands of other programs.
EXTERNAL_NAMES = {"nvidia-smi"}

TOP_FOLDERS = ("src/", "tests/", "tools/", "app/", "docs/", "examples/", "benchmarks/", "configs/", "design/")
CODE_FILES = (".py", ".ts", ".tsx", ".mjs", ".cjs", ".ipynb")
ROUTE_METHODS = "GET|POST|PUT|PATCH|DELETE"

ROUTE = re.compile(rf"`(?:(?P<method>{ROUTE_METHODS}) )?(?P<path>/[^`\s?]*)[^`]*`")
PATH = re.compile(r"`(?P<path>[\w./-]+?)(?::(?P<line>\d+))?`")
# Names of several parts: snake_case, kebab-case, camelCase and CamelCase.
NAME = re.compile(r"`([A-Za-z_][A-Za-z0-9_]*(?:[_-][A-Za-z0-9_]+)+|[a-z]+[A-Z]\w+|[A-Z][a-z]+[A-Z]\w+)`")
WIKILINK = re.compile(r"\[\[([^]|#]+)")
COMMIT = re.compile(r"`([0-9a-f]{7,40})`")


def git(*arguments: str) -> str:
    """Return the output of a git command.

    Raises
    ------
    subprocess.CalledProcessError
        If the command fails.
    """
    return subprocess.run(["git", *arguments], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True).stdout


def repository_names() -> dict[str, list[Path]]:
    """Return the names by which a text can refer to a file or folder.

    Files that are not yet in git count too, unless git ignores them.

    Returns
    -------
    dict of str to list of Path
        The files that a name can mean. A file is found by its path and by every
        ending of it, such as api_core/preprocessing.py and preprocessing.py. A
        folder is found only by its full path, and its list is empty.
    """
    names: dict[str, list[Path]] = {}
    for file in git("ls-files", "--cached", "--others", "--exclude-standard", "-z").split("\0"):
        if not file or not (ROOT / file).is_file():
            continue
        parts = file.split("/")
        for start in range(len(parts)):
            names.setdefault("/".join(parts[start:]), []).append(ROOT / file)
        for end in range(1, len(parts)):
            names.setdefault("/".join(parts[:end]), [])
    return names


def service_routes() -> dict[str, set[str]]:
    """Return the methods of each route of the local service."""
    from urbansolarcarver.local_web_service.server import openapi_document
    return {path: {method.upper() for method in methods} for path, methods in openapi_document()["paths"].items()}


def _segments(route: str) -> list[str]:
    """Return the parts of a route between its slashes.

    A placeholder such as <name> becomes {}. A missing /api is added.
    """
    route = re.sub(r"<[^>]+>", "{}", route.rstrip("/"))
    return (route if route.startswith("/api") else "/api" + route).split("/")


def _same_route(written: list[str], route: list[str]) -> bool:
    """Return whether a written route is this route of the service.

    A placeholder in the route of the service fits any text.
    """
    return len(written) == len(route) and all(a == b or b.startswith("{") for a, b in zip(written, route))


def route_problems(text: str, routes: dict[str, set[str]]) -> list[str]:
    """Return a message for each route in a text that the service does not have.

    Text between backticks is read as a route if it has a method, or if it
    starts with /api or /projects.
    """
    problems = []
    for match in ROUTE.finditer(text):
        method, written = match["method"], match["path"]
        if written == "/api" or not (method or written.startswith(("/api", "/projects"))):
            continue
        segments = _segments(written)
        found = [methods for route, methods in routes.items() if _same_route(segments, route.split("/"))]
        if not found:
            problems.append(f"no route {written}")
        elif method and not any(method in methods for methods in found):
            problems.append(f"route {written} has no {method}")
    return problems


def path_problems(text: str, names: dict[str, list[Path]]) -> list[str]:
    """Return a message for each path in a text that does not exist.

    Text between backticks is read as a path if it starts with one of
    `TOP_FOLDERS` or ends like one of `CODE_FILES`. A path that begins with a
    dot, such as ../tools, is not checked. A line number beyond the end of the
    file is reported too.
    """
    problems = []
    for match in PATH.finditer(text):
        token, line = match["path"].rstrip("/"), match["line"]
        if token.startswith(".") or not (match["path"].startswith(TOP_FOLDERS) or token.endswith(CODE_FILES)):
            continue
        if token in NOT_IN_A_FRESH_CHECKOUT:
            continue
        if token not in names and not (ROOT / token).exists():
            problems.append(f"no file {token}")
        elif line and token in names and names[token]:
            lengths = [len(file.read_text(encoding="utf-8", errors="replace").splitlines()) for file in names[token]]
            if int(line) > max(lengths):
                problems.append(f"{token}:{line} is past the end of the file ({max(lengths)} lines)")
    return problems


def code_words() -> set[str]:
    """Return all words in the files of the code."""
    words = set()
    for file in git("ls-files", "--cached", "--others", "--exclude-standard", *CODE_FOLDERS).splitlines():
        path = ROOT / file
        if file.endswith(CODE_TEXT) and not any(part in file for part in NOT_THE_CODE) and path.is_file():
            words |= set(re.findall(r"[A-Za-z_][\w-]*", path.read_text(encoding="utf-8", errors="replace")))
    return words


def name_problems(text: str, words: set[str]) -> list[str]:
    """Return a message for each name in a text that is not in `words`."""
    return [f"no name {name} in the code" for name in sorted(set(NAME.findall(text)) - words - EXTERNAL_NAMES)]


def wikilink_problems(text: str, vault: Path) -> list[str]:
    """Return a message for each link to a note that does not exist.

    A link must give the path of the note in the vault, such as
    [[progress/CURRENT]].
    """
    return [f"no note [[{name}]]" for name in WIKILINK.findall(text) if not (vault / f"{name.strip()}.md").exists()]


def commit_problems(text: str) -> list[str]:
    """Return a message for each commit in a text that does not exist."""
    hashes = sorted(set(COMMIT.findall(text)))
    if not hashes:
        return []
    answers = subprocess.run(["git", "cat-file", "--batch-check"], cwd=ROOT, input="\n".join(hashes) + "\n",
                             capture_output=True, text=True, check=True).stdout.splitlines()
    return [f"no commit {commit}" for commit, answer in zip(hashes, answers) if answer.endswith("missing")]


def docs_problems() -> list[str]:
    """Return the messages for README.md and docs/."""
    names, routes, words = repository_names(), service_routes(), code_words()
    pages = [ROOT / "README.md", *(p for p in sorted((ROOT / "docs").rglob("*.md")) if UNCHECKED_DOCS not in p.parts)]
    return [f"{page.relative_to(ROOT).as_posix()}: {problem}"
            for page in pages
            for text in [page.read_text(encoding="utf-8")]
            for problem in route_problems(text, routes) + path_problems(text, names) + name_problems(text, words)]


def vault_folder() -> Path:
    """Return the vault in the main folder of the repository.

    A git worktree, which is a second folder of the same repository, has no
    vault.
    """
    return Path(git("rev-parse", "--path-format=absolute", "--git-common-dir").strip()).parent / "vault"


def vault_problems(vault: Path) -> list[str]:
    """Return the messages for the vault."""
    names = repository_names()
    # The name of a branch can look like a path.
    names.update(dict.fromkeys(git("branch", "--format=%(refname:short)").splitlines(), []))
    notes = [note for note in sorted(vault.rglob("*.md")) if "archive" not in note.relative_to(vault).parts]
    return [f"vault/{note.relative_to(vault).as_posix()}: {problem}"
            for note in notes
            for text in [note.read_text(encoding="utf-8")]
            for problem in path_problems(text, names) + wikilink_problems(text, vault) + commit_problems(text)]


def main() -> int:
    """Print all messages and return 1 if there are any, else 0."""
    vault = vault_folder()
    problems = docs_problems() + (vault_problems(vault) if vault.is_dir() else [])
    print("\n".join(problems))
    print(f"{len(problems)} references do not resolve" + ("" if vault.is_dir() else " (docs only: no vault here)"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
