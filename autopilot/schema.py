"""Tiny JSON-schema subset validator (type, required, properties, items,
minItems, maxItems, maxLength, minimum, maximum, enum). No extra dependency."""
from __future__ import annotations

from typing import Any

_TYPES = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float), "boolean": bool}


def validate(data: Any, schema: dict, path: str = "$") -> list[str]:
    errs: list[str] = []
    t = schema.get("type")
    if t:
        ok = isinstance(data, _TYPES[t]) and not (t in ("integer", "number") and isinstance(data, bool))
        if not ok:
            return [f"{path}: expected {t}, got {type(data).__name__}"]
    if "enum" in schema and data not in schema["enum"]:
        errs.append(f"{path}: {data!r} not in {schema['enum']}")
    if isinstance(data, str) and "maxLength" in schema and len(data) > schema["maxLength"]:
        errs.append(f"{path}: {len(data)} chars > maxLength {schema['maxLength']}")
    if isinstance(data, (int, float)):
        if "minimum" in schema and data < schema["minimum"]:
            errs.append(f"{path}: {data} < {schema['minimum']}")
        if "maximum" in schema and data > schema["maximum"]:
            errs.append(f"{path}: {data} > {schema['maximum']}")
    if isinstance(data, dict):
        for key in schema.get("required", []):
            if key not in data:
                errs.append(f"{path}: missing '{key}'")
        for key, sub in schema.get("properties", {}).items():
            if key in data:
                errs += validate(data[key], sub, f"{path}.{key}")
    if isinstance(data, list):
        if "minItems" in schema and len(data) < schema["minItems"]:
            errs.append(f"{path}: {len(data)} items < minItems {schema['minItems']}")
        if "maxItems" in schema and len(data) > schema["maxItems"]:
            errs.append(f"{path}: {len(data)} items > maxItems {schema['maxItems']}")
        if "items" in schema:
            for i, item in enumerate(data):
                errs += validate(item, schema["items"], f"{path}[{i}]")
    return errs
