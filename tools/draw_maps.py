"""Draw maps of the imports in the Python package and in the app.

An import is the use of one file by another. The maps show whether the parts of
the program depend on each other only in the planned direction.

    python tools/draw_maps.py              # the first two maps
    python tools/draw_maps.py --modules    # all three maps

They are SVG files in build/maps/, which git ignores:

python_layers.svg
    Layers of the Python package and the number of imports between them. A
    layer is a group of modules that must not import from the layers above it.
    Imports that go up are red. They must be listed as exceptions. Imports
    within a layer are not shown.
app_folders.svg
    Folders and single files in app/src and the number of imports between them.
    Tests are left out. Two folders that import each other are joined in red.
python_modules.svg
    All modules of the Python package and their imports.

The layers are set in pyproject.toml and the rules for the app in
app/.dependency-cruiser.cjs. docs/project-map.md explains both.

The script needs the program Graphviz, the Python packages for developers
(`pip install -e .[dev]`), and the packages of the app (`npm install` in app/).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build" / "maps"
APP = ROOT / "app"
PACKAGE = "urbansolarcarver"
# Folder of Graphviz if winget installed it. Terminals that were open during the
# installation do not have it on PATH.
GRAPHVIZ_BIN = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Graphviz" / "bin"
# Files that are not in the map of the app: tests and their helpers, styles and
# data.
APP_LEFT_OUT = re.compile(r"[.]test[.]|_for_test|[.]css$|[.]json$")
RED = "#c0392b"


def _dot() -> str:
    """Return the path of dot, the program of Graphviz that draws a graph.

    Its folder is added to PATH, because pydeps calls dot by its name.

    Raises
    ------
    SystemExit
        If Graphviz is not installed.
    """
    found = shutil.which("dot") or shutil.which("dot", path=str(GRAPHVIZ_BIN))
    if found is None:
        sys.exit("Graphviz's dot was not found: install it with `winget install Graphviz.Graphviz`.")
    os.environ["PATH"] = str(Path(found).parent) + os.pathsep + os.environ["PATH"]
    return found


def _render(dot: str, source: str, target: Path) -> Path:
    """Draw a graph to the SVG file `target` and return its path."""
    subprocess.run([dot, "-Tsvg", "-o", str(target)], input=source, check=True, text=True)
    return target


def _count_graph(name: str, boxes: dict, counts: Counter, red: set) -> str:
    """Return a graph with numbers on its arrows, in the language of Graphviz.

    Parameters
    ----------
    name : str
        Name of the graph.
    boxes : dict
        Label of each box by its key.
    counts : Counter
        Number of imports by pair of keys (from, to).
    red : set
        Pairs to draw in red. They do not influence the positions of the boxes.
    """
    lines = [f"digraph {name} {{", '  rankdir=TB; node [shape=box, style="rounded,filled", fillcolor="#f4f4f0",'
             ' fontname="Helvetica", fontsize=11]; edge [color="#888888", fontname="Helvetica", fontsize=10];']
    keys = {key: f"n{index}" for index, key in enumerate(boxes)}
    lines += [f'  {keys[key]} [label="{label}"];' for key, label in boxes.items()]
    for (source, target), number in sorted(counts.items()):
        style = f', color="{RED}", fontcolor="{RED}", constraint=false' if (source, target) in red else ""
        lines.append(f'  {keys[source]} -> {keys[target]} [label="{number}"{style}];')
    lines.append("}")
    return "\n".join(lines)


def _layers() -> tuple[list[list[str]], list[str]]:
    """Return the layers in pyproject.toml and the imports that are exceptions.

    They are read from the first contract of the type "layers", which must be
    that of the whole package. The highest layer comes first. Each layer is a
    list of module names, without the name of the package.
    """
    import tomllib
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["importlinter"]
    contract = next(c for c in config["contracts"] if c["type"] == "layers")
    layers = [[tail.strip() for tail in layer.replace("|", ":").split(":")] for layer in contract["layers"]]
    return layers, list(contract.get("ignore_imports", []))


def _layer_source() -> str:
    """Return the graph of the layers, in the language of Graphviz."""
    import grimp
    sys.path.insert(0, str(ROOT / "src"))
    graph = grimp.build_graph(PACKAGE)
    layers, ignored = _layers()
    layer_of = {}
    for index, layer in enumerate(layers):
        for tail in layer:
            for module in graph.find_descendants(f"{PACKAGE}.{tail}") | {f"{PACKAGE}.{tail}"}:
                layer_of[module] = index
    counts = Counter()
    for importer, index in layer_of.items():
        for imported in graph.find_modules_directly_imported_by(importer):
            target = layer_of.get(imported)
            if target is not None and target != index:
                counts[index, target] += 1
    boxes = {index: f"layer {index + 1}\\n\\n" + "\\n".join(sorted(layer)) for index, layer in enumerate(layers)}
    if ignored:
        print("listed exceptions:", ", ".join(ignored))
    return _count_graph("python_layers", boxes, counts, {pair for pair in counts if pair[1] < pair[0]})


def _app_source() -> str:
    """Return the graph of the folders of the app, in the language of Graphviz.

    Raises
    ------
    SystemExit
        If Node.js or dependency-cruiser, which lists the imports, is missing.
    """
    node, cruiser = shutil.which("node"), APP / "node_modules" / "dependency-cruiser" / "bin" / "dependency-cruiser.mjs"
    if node is None or not cruiser.exists():
        sys.exit("node or dependency-cruiser was not found: install Node.js and run `npm install` in app/.")
    # The program is started with node and not with npx. On Windows npx is a
    # .cmd file, which subprocess does not find under the name npx.
    found = json.loads(subprocess.run([node, str(cruiser), "src", "--config", ".dependency-cruiser.cjs", "--output-type",
                                       "json"], cwd=APP, capture_output=True, text=True, encoding="utf-8").stdout)

    def box(path: str):
        """Return the box of a file, or None if the file is left out."""
        if not path.startswith("src/") or APP_LEFT_OUT.search(path):
            return None
        parts = path.split("/")
        return parts[1] + "/" if len(parts) > 2 else parts[1]

    counts = Counter()
    for module in found["modules"]:
        source = box(module["source"])
        for dependency in module["dependencies"] if source else ():
            target = box(dependency["resolved"])
            if target and target != source:
                counts[source, target] += 1
    names = sorted({name for pair in counts for name in pair}, key=lambda n: (not n.endswith("/"), n))
    two_way = {(a, b) for a, b in counts if (b, a) in counts}
    return _count_graph("app_folders", {name: name for name in names}, counts, two_way)


def _python_modules() -> Path:
    """Draw the map of all modules and return its path."""
    target = OUT / "python_modules.svg"
    subprocess.run([sys.executable, "-m", "pydeps", str(ROOT / "src" / PACKAGE), "--only", PACKAGE, "--cluster",
                    "--rankdir", "BT", "--noshow", "-T", "svg", "-o", str(target)], check=True, cwd=ROOT)
    return target


def main() -> None:
    """Draw the maps."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--modules", action="store_true", help="also draw every Python module (pydeps)")
    arguments = parser.parse_args()
    dot = _dot()
    OUT.mkdir(parents=True, exist_ok=True)
    written = [_render(dot, _layer_source(), OUT / "python_layers.svg"),
               _render(dot, _app_source(), OUT / "app_folders.svg")]
    if arguments.modules:
        written.append(_python_modules())
    for path in written:
        print(path)


if __name__ == "__main__":
    main()
