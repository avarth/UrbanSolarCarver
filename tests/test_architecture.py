"""The package keeps the layering written in pyproject.toml ([tool.importlinter]), and every module says what it is for.

docs/project-map.md explains the layers; the module docstrings are the description of each file.
"""
import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "urbansolarcarver"


def test_the_imports_keep_the_layers_written_in_pyproject():
    from importlinter.application.use_cases import lint_imports
    from importlinter.configuration import configure
    configure()  # what the lint-imports command does first: the readers of the config file
    # Prints the report; a broken rule names the import that breaks it.
    assert lint_imports(config_filename=str(ROOT / "pyproject.toml"), cache_dir=None, no_logo=True), (
        "an import breaks a rule in pyproject.toml [tool.importlinter]: see the report above; "
        "run `lint-imports` from the repository for the same report")


def test_ruff_finds_no_mistakes():
    """The rules are in pyproject.toml [tool.ruff.lint]: unused imports and names, undefined names and the like, not style."""
    result = subprocess.run([sys.executable, "-m", "ruff", "check", "--output-format", "concise", str(ROOT)],
                            capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stdout + result.stderr


# Design notes and specs that are not in the repository: files of design/, and section numbers of the old interface spec
# ("UX 8.2") and of its second round ("R2 7.4")
PRIVATE_NOTE = re.compile(r"\bdesign/[\w./-]+\.md|\bUX \d|\bR2 \d")
# Who asked for something and when, "(user, 2026-11-09)"; a decision is noted as "(decided 2026-11-09)"
WHO_ASKED = re.compile(r"\b(?:user|author),? 20\d\d-\d\d", re.IGNORECASE)


# A text looked for in the message of an error ("no windows" in str(error)) or in the description of a setting
READS_A_MESSAGE = re.compile(
    r"""["'] (?:not )?in (?:str\(|message\b|detail\b|description\b)"""
    r"""|\bstr\(\w+\)\.(?:startswith|endswith|removeprefix|split|find)\("""
    r"""|\.(?:test|exec)\((?:\w+\.)*(?:message|detail|description)\b"""
    r"""|\b(?:message|detail|description)\.(?:match|search|includes|startsWith|endsWith)\(["'`/A-Z]""")


def _source_lines_with(pattern: re.Pattern) -> list[str]:
    folders = (PACKAGE, ROOT / "app" / "src", ROOT / "tests", ROOT / "tools")
    sources = [path for folder in folders for path in sorted(folder.rglob("*"))
               if path.suffix in {".py", ".ts", ".tsx", ".css"} and "ui_static" not in path.parts and path != Path(__file__).resolve()]
    assert len(sources) > 500, "the folders of the sources moved"
    return [f"{path.relative_to(ROOT).as_posix()}:{number}: {line.strip()[:120]}" for path in sources
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1) if pattern.search(line)]


def test_no_comment_sends_the_reader_to_a_note_that_is_not_in_the_repository():
    """A comment gives the reason itself: whoever clones the repository cannot open the author's design notes."""
    found = _source_lines_with(PRIVATE_NOTE)
    assert not found, "say the reason in the comment instead of naming the note:\n" + "\n".join(found)


def test_no_comment_says_who_asked():
    """A comment says what was decided and why, not who asked for it."""
    found = _source_lines_with(WHO_ASKED)
    assert not found, 'write "decided" and the date, and the reason:\n' + "\n".join(found)


def test_no_code_finds_out_what_happened_by_reading_an_error_message():
    """A message is for people and can be reworded; code goes by the class of an error, or by its code and values."""
    found = [line for line in _source_lines_with(READS_A_MESSAGE) if not line.startswith("tests/") and ".test.ts" not in line]
    assert not found, "give the error a class, or a code and values, and go by those:\n" + "\n".join(found)


def test_every_module_starts_with_a_docstring():
    missing = [str(path.relative_to(PACKAGE)) for path in sorted(PACKAGE.rglob("*.py"))
               if not {"ui_static", "example_projects"} & set(path.parts)
               and not ast.get_docstring(ast.parse(path.read_text(encoding="utf-8")))]
    assert not missing, f"modules without a docstring saying what they are for: {missing}"


def test_the_files_that_answer_requests_stay_short():
    """A new request goes to the file of its subject in request_handlers/, and a file that grows too long is split."""
    service = PACKAGE / "local_web_service"
    files = [service / "server.py", *sorted((service / "request_handlers").glob("*.py"))]
    assert len(files) > 10, "the files that answer requests moved"
    lengths = {path.name: len(path.read_text(encoding="utf-8").splitlines()) for path in files}
    too_long = {name: length for name, length in lengths.items() if length > 400}
    assert not too_long, f"more than 400 lines: {too_long}"


def test_the_files_that_store_a_project_stay_short():
    """A new operation on a project goes to the file of its subject (docs/project-map.md), not into the class ProjectStore."""
    service = PACKAGE / "local_web_service"
    limits = {"projects.py": 400, **{f"{name}.py": 550 for name in (
        "joined_files", "project_config", "project_location", "surface_sets", "criterion_changes", "study_changes", "site_changes",
        "context_block_changes", "view_feature_changes", "input_file_changes", "stored_files", "new_projects")}}
    lengths = {name: len((service / name).read_text(encoding="utf-8").splitlines()) for name in limits}
    too_long = {name: length for name, length in lengths.items() if length > limits[name]}
    assert not too_long, f"longer than the limits {limits}: {too_long}"
