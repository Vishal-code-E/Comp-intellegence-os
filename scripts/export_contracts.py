"""Export API contracts as JSON Schema into packages/contracts/schemas/."""

import json
from pathlib import Path

from comi_contracts import api

OUT = Path(__file__).resolve().parents[1] / "packages" / "contracts" / "schemas"

if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ("SourceCreate", "SourceOut", "ObservationOut", "EventOut", "CheckOut", "CostRow", "ErrorOut",
                 "AnalyzeIn", "AnalysisOut", "TrackIn", "TrackOut"):
        schema = getattr(api, name).model_json_schema()
        (OUT / f"{name}.json").write_text(json.dumps(schema, indent=2) + "\n")
        print("wrote", name)
