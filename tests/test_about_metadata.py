"""The app's About dialog reads app/src/about/about.json; its author, links and DOIs must agree with CITATION.cff and pyproject.toml."""

import json
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
ABOUT = json.loads((ROOT / "app/src/about/about.json").read_text(encoding="utf-8"))
CITATION = yaml.safe_load((ROOT / "CITATION.cff").read_text(encoding="utf-8"))
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]


def test_author_agrees_with_citation_and_pyproject():
    cited = CITATION["authors"][0]
    author = ABOUT["author"]
    assert author["name"] == f"{cited['given-names']} {cited['family-names']}"
    assert author["affiliation"] == cited["affiliation"]
    assert author["orcid"] == cited["orcid"]
    assert {"name": author["name"], "email": author["email"]} in PROJECT["authors"]


def test_links_agree_with_pyproject():
    urls = PROJECT["urls"]
    links = ABOUT["links"]
    assert links["docs"] == urls["Documentation"]
    assert links["repository"] == urls["Repository"]
    assert links["issues"] == urls["Issues"]
    assert links["license"].startswith(urls["Repository"] + "/")


def test_dois_agree_with_citation():
    software_doi = next(item["value"] for item in CITATION["identifiers"] if item["type"] == "doi")
    assert ABOUT["citation"]["software_doi_url"] == f"https://doi.org/{software_doi}"
    assert ABOUT["citation"]["paper_doi_url"] == f"https://doi.org/{CITATION['preferred-citation']['doi']}"
    assert CITATION["preferred-citation"]["title"] in ABOUT["citation"]["paper"]


def test_licence_agrees_with_pyproject():
    assert ABOUT["license_name"] == PROJECT["license"]
