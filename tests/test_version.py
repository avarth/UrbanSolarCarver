"""The version is written once, in pyproject.toml; everything else reads or matches it.

CITATION.cff names a release: the last one until the next is made. Between two releases pyproject.toml has a higher number that is
never released (0.12.4 after 0.12.3), so a result made in between is not taken for one of the last release.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _pyproject_version():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    return re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE).group(1)


def test_the_package_reports_the_pyproject_version():
    import urbansolarcarver
    assert urbansolarcarver.__version__ == _pyproject_version(), (
        f"the installed metadata says {urbansolarcarver.__version__}: an editable "
        f"install keeps the version it was installed with; refresh it with "
        f"`pip install -e . --no-deps` from the repository")


def _cited_version():
    citation = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    return re.search(r'^version:\s*"([^"]+)"', citation, re.MULTILINE).group(1)


def _numbers(version):
    return tuple(int(part) for part in version.split("."))


def test_the_citation_file_names_this_release_or_between_releases_the_one_before():
    cited, current = _cited_version(), _pyproject_version()
    assert _numbers(cited) <= _numbers(current), f"{current} comes before the release {cited} that CITATION.cff names"


def test_after_a_release_the_version_moves_on():
    """With changes listed under [Unreleased] the version is past the last release: the released number would say the wrong thing."""
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    unreleased = changelog.split("## [Unreleased]", 1)[1].split("\n## [", 1)[0].strip()
    if unreleased:
        assert _numbers(_pyproject_version()) > _numbers(_cited_version()), (
            "raise the last digit of the version in pyproject.toml (CONTRIBUTING.md, Making a release)")


def test_the_cli_prints_the_package_version():
    from typer.testing import CliRunner
    import urbansolarcarver
    from urbansolarcarver.carver_cli import app
    result = CliRunner().invoke(app, ["--version"])
    assert result.exit_code == 0
    assert urbansolarcarver.__version__ in result.output
