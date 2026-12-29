"""Write what the local service gives the app when it starts, for the app tests to import.

    python tools/write_app_test_service_data.py

The app asks the service for the settings schema (GET /api/schema), the modes (GET /api/modes) and the names of the settings
that belong to a criterion (GET /api/criterion-keys), and the settings form reads its bounds, defaults and descriptions from
them. The app tests run without the service, so they read these replies from app/src/api_client/service_data_for_test.json,
which this script writes by calling the functions of those routes (no server is started).

The file also lists every call of report_issue in the package with the names of its values, so that the app test of the warnings
(issue_text.test.ts) fails when a warning is added, or loses a value the app's sentence needs; and the codes a check of a config
gives (SettingsCheckError), for the app test of the errors of the settings (engine_errors.test.ts).

Run it after changing UserConfig, a mode, CRITERION_KEYS, a call of report_issue or the code of a check, and commit the file;
tests/test_local_web_api_types.py fails while the file is out of date.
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
# The key of each reply in the file and the route that gives it.
ROUTES = {"schema": "/api/schema", "modes": "/api/modes", "criterion_keys": "/api/criterion-keys"}


def _api_routes(routes, prefix: str = ""):
    """The (full path, route) of every API route. FastAPI before 0.140 lists an included router's routes in the app with their
    prefix; later versions list the included router, whose routes carry the path without it."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield prefix + route.path, route
        elif getattr(route, "original_router", None) is not None:
            yield from _api_routes(route.original_router.routes, prefix + route.include_context.prefix)


def _written_code(argument: ast.expr) -> str:
    """The code a report_issue or SettingsCheckError call is written with: its text, with "<name>" for the part filled in at run time."""
    if isinstance(argument, ast.Constant):
        return argument.value
    if isinstance(argument, ast.JoinedStr):
        return "".join(part.value if isinstance(part, ast.Constant) else f"<{ast.unparse(part.value)}>" for part in argument.values)
    raise ValueError(f"write the code as a text, so that it can be found: {ast.unparse(argument)}")


def reported_issues() -> list[dict]:
    """Every call of report_issue in the package, without repeats: its code and its values, each with the text or the truth value
    written in the call, or None for one worked out at run time."""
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
    """The codes with which the package raises SettingsCheckError: its third argument, or ``code=``."""
    codes = set()
    for path in sorted(PACKAGE.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "SettingsCheckError":
                written = node.args[2:3] + [keyword.value for keyword in node.keywords if keyword.arg == "code"]
                codes.update(_written_code(argument) for argument in written)
    return sorted(codes)


def service_data() -> dict:
    """The replies of the routes in ROUTES, as the service sends them (JSON values), the package's issues and its setting errors."""
    app = create_app(Path("."), "x", 0)
    endpoints = {path: route.endpoint for path, route in _api_routes(app.routes)}
    return {**{key: jsonable_encoder(endpoints[path]()) for key, path in ROUTES.items()}, "issues": reported_issues(),
            "setting_error_codes": setting_error_codes()}


def service_data_text() -> str:
    """The text of SERVICE_DATA_FILE as this script writes it."""
    return json.dumps(service_data(), indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    SERVICE_DATA_FILE.write_text(service_data_text(), encoding="utf-8", newline="\n")
    print(f"Wrote {SERVICE_DATA_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
