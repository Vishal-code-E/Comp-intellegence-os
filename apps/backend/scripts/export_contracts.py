"""Export API contracts as JSON Schema into apps/backend/contracts/schemas/, plus
the full OpenAPI document of the API service."""

import inspect
import json
import sys
from pathlib import Path

from pydantic import BaseModel

from comi_contracts import account, admin, analyze, api, assistant, discovery, plans, telemetry, tenant, workspace

OUT = Path(__file__).resolve().parents[1] / "contracts" / "schemas"


def models():
    for module in (account, api, tenant, plans, admin, discovery, workspace, analyze, assistant,
                   telemetry):
        for name, obj in vars(module).items():
            if inspect.isclass(obj) and issubclass(obj, BaseModel) and obj.__module__ == module.__name__:
                yield name, obj


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, model in sorted(models()):
        (OUT / f"{name}.json").write_text(json.dumps(model.model_json_schema(), indent=2) + "\n")
        print("wrote", name)
    if "--no-openapi" not in sys.argv:
        from comi_api.main import app

        (OUT.parent / "openapi.json").write_text(json.dumps(app.openapi(), indent=2) + "\n")
        print("wrote openapi.json")
