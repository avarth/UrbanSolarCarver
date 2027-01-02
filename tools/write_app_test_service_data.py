"""Write the replies of the local service that the app tests read.

The app tests run without the service. They read its replies from
service_data_for_test.json in app/src/api_client, which this script writes:

    python tools/write_app_test_service_data.py

Run it after a change of a setting, a mode, `CRITERION_KEYS`, a call of
`report_issue` or an error code of `SettingsCheckError`, and commit the file.
tests/test_local_web_api_types.py fails if the file is out of date.

The file contains:

schema, modes, criterion_keys
    The replies of the routes in `ROUTES`: the settings with their limits and
    defaults, the carving modes, and the settings that belong to a criterion.
    The script calls the functions of the routes and starts no server.
issues
    Each warning of the package with the names of its values. An app test fails
    if the app has no text for a warning, unless the test lists it as one
    without a text. It also fails if a value is missing that the text needs.
setting_error_codes
    The codes of the errors in settings (`SettingsCheckError`). An app test
    compares them with the errors that the app knows.
"""
import ast
import json
from pathlib import Path

from fastapi.encoders import jsonable_encoder
from fastapi.routing import APIRoute

from urbansolarcarver.local_web_service.server import create_app

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "urbansolarcarver"
SERVICE_DATA_FILE = ROOT / "app" / "src" / "api_client" / "service_data_for_test.json"
# Route of each reply by its key in the file.
ROUTES = {"schema": "/api/schema", "modes": "/api/modes", "criterion_keys": "/api/criterion-keys"}


def _api_routes(routes, prefix: str = ""):
    """Yield the full path and the route of each function of the service.

    FastAPI from 0.140 lists the routers of an app in place of their routes. The
    paths of these routes do not contain the prefix of the router.
    """
    for route in routes:
        if isinstance(route, APIRoute):
            yield prefix + route.path, route
        elif getattr(route, "original_router", None) is not None:
            yield from _api_routes(route.original_router.routes, prefix + route.include_context.prefix)


def _written_code(argument: ast.expr) -> str:
    """Return the code of a warning or error as it is written in a call.

    A part that is filled in when the program runs is returned as its expression
    in angle brackets, such as <name>.

    Raises
    ------
    ValueError
        If the code is not written as a text in the call.
    """
    if isinstance(argument, ast.Constant):
        return argument.value
    if isinstance(argument, ast.JoinedStr):
        return "".join(part.value if isinstance(part, ast.Constant) else f"<{ast.unparse(part.value)}>" for part in argument.values)
    raise ValueError(f"write the code as a text, so that it can be found: {ast.unparse(argument)}")


def reported_issues() -> list[dict]:
    """Return every call of `report_issue` in the package, without repetitions.

    Returns
    -------
    list of dict
        Each has the `code` of the warning and its `values` by name. A value is
        None if it is calculated when the program runs.
    """
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "report_issue"):
                continue
            values = {keyword.arg: keyword.value.value if isinstance(keyword.value, ast.Constant) else None for keyword in node.keywords}
            call = {"code": _written_code(node.args[0]), "values": values}
            if call not in found:
                found.append(call)
    return sorted(found, key=lambda call: (call["code"], json.dumps(call["values"], sort_keys=True)))


def setting_error_codes() -> list[str]:
    """Return the codes with which the package raises `SettingsCheckError`."""
    codes = set()
    for path in sorted(PACKAGE.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "SettingsCheckError":
                written = node.args[2:3] + [keyword.value for keyword in node.keywords if keyword.arg == "code"]
                codes.update(_written_code(argument) for argument in written)
    return sorted(codes)


def service_data() -> dict:
    """Return the content of the file (see the module docstring)."""
    app = create_app(Path("."), "x", 0)
    endpoints = {path: route.endpoint for path, route in _api_routes(app.routes)}
    return {**{key: jsonable_encoder(endpoints[path]()) for key, path in ROUTES.items()}, "issues": reported_issues(),
            "setting_error_codes": setting_error_codes()}


def service_data_text() -> str:
    """Return the text of `SERVICE_DATA_FILE` as this script writes it."""
    return json.dumps(service_data(), indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    """Write the file."""
    SERVICE_DATA_FILE.write_text(service_data_text(), encoding="utf-8", newline="\n")
    print(f"Wrote {SERVICE_DATA_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
