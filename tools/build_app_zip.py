"""Build the downloads of the app for a release.

    .venv/Scripts/python.exe tools/build_app_zip.py [--ref v0.12.0]
    gh release upload v0.12.0 build/UrbanSolarCarver-windows.zip
    gh release upload v0.12.0 build/UrbanSolarCarver-linux.tar.gz

Without --ref, the files are built from the tag of the version in
pyproject.toml. Between two releases this version has no tag, and the script
stops. The installation guide links to both files by name in the latest
release. Every release therefore needs both, with the same names.

A download contains only what the setup and the app need on one system: the
package with the built app and the example projects, the setup and start
scripts, and files such as the licence. The sources of the app, the tests and
the docs are in "Source code (zip)", which GitHub adds to each release and
Zenodo archives.

Notes
-----
`git archive` takes the files from the tag, so changes that are not committed
are left out. The Linux download is a tar file because it keeps the permission
to run the scripts. This permission is often lost if a zip is unpacked on Linux.
"""
import argparse
import re
import subprocess
import tomllib
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
ZIP_NAME = "UrbanSolarCarver-windows.zip"
LINUX_ARCHIVE_NAME = "UrbanSolarCarver-linux.tar.gz"
FOLDER_IN_ZIP = "UrbanSolarCarver"
COMMON_PATHS = ("src", "install", "pyproject.toml", "README.md", "LICENSE", "CITATION.cff", "CHANGELOG.md")
APP_PATHS = (*COMMON_PATHS, "setup-urbansolarcarver.bat", "start-urbansolarcarver.bat")
LINUX_PATHS = (*COMMON_PATHS, "setup-urbansolarcarver.sh", "start-urbansolarcarver.sh")


def tag_of(version: str, last_release: str) -> str:
    """Return the tag of a released version, such as "v0.12.0".

    Raises
    ------
    SystemExit
        If `version` is not the last release. A version between two releases has
        no tag.
    """
    if version != last_release:
        raise SystemExit(f"pyproject.toml is at {version}, and {version} is not a release: name the tag to build from, "
                         f"--ref v{last_release}")
    return f"v{version}"


def last_release() -> str:
    """Return the version of the last release, from CITATION.cff."""
    citation = (REPOSITORY / "CITATION.cff").read_text(encoding="utf-8")
    return re.search(r'^version:\s*"([^"]+)"', citation, re.MULTILINE).group(1)


def pyproject_version() -> str:
    """Return the version in pyproject.toml."""
    with open(REPOSITORY / "pyproject.toml", "rb") as file:
        return tomllib.load(file)["project"]["version"]


def _archive(ref: str, output: Path, archive_format: str, paths: tuple[str, ...]) -> Path:
    """Write files of the commit `ref` to an archive and return its path."""
    output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "archive", f"--format={archive_format}", f"--prefix={FOLDER_IN_ZIP}/", f"--output={output}", ref, *paths],
                   cwd=REPOSITORY, check=True)
    return output


def build_app_zip(ref: str, output: Path) -> Path:
    """Write the download for Windows and return its path.

    Parameters
    ----------
    ref : str
        Tag, branch or commit from which the files are taken.
    output : Path
        File to write.

    Raises
    ------
    subprocess.CalledProcessError
        If git fails, for example because `ref` does not exist.
    """
    return _archive(ref, output, "zip", APP_PATHS)


def build_linux_archive(ref: str, output: Path) -> Path:
    """Write the download for Linux (see `build_app_zip`)."""
    return _archive(ref, output, "tar.gz", LINUX_PATHS)


def main() -> None:
    """Build both downloads."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ref", help="the tag, branch or commit to build from (default: the tag of the pyproject.toml version)")
    parser.add_argument("--output-folder", type=Path, default=REPOSITORY / "build")
    arguments = parser.parse_args()
    ref = arguments.ref or tag_of(pyproject_version(), last_release())
    for written in (build_app_zip(ref, arguments.output_folder / ZIP_NAME),
                    build_linux_archive(ref, arguments.output_folder / LINUX_ARCHIVE_NAME)):
        print(f"{written} ({written.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
