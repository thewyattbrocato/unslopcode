"""Check a value against the JSON Schema keywords that rules.schema.json uses.

The standard library has no JSON Schema validator. This one supports exactly:
$ref to #/$defs, type (object, array, string, integer, boolean), enum, properties,
required, additionalProperties (false or a schema), items, minItems, minLength,
maxLength, pattern (the whole string must match), minimum, maximum, and
format date. Any other keyword in a schema is an error, so the schema file can
never promise a constraint that is not enforced. Messages carry the path to the
value, and the schema's "description" as a hint where it helps.
"""
from __future__ import annotations

import datetime
import re
from typing import Any

SUPPORTED = frozenset(
    {
        "$ref", "$defs", "$schema", "title", "description", "type", "enum", "properties",
        "required", "additionalProperties", "items", "minItems", "minLength", "maxLength",
        "pattern", "minimum", "maximum", "format",
    }
)
TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
}
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _is_date(text: str) -> bool:
    if not DATE.fullmatch(text):
        return False
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _describe(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= 60 else text[:57] + "..."


def _resolve(root: dict, ref: str) -> dict:
    prefix = "#/$defs/"
    if not ref.startswith(prefix) or ref[len(prefix):] not in root.get("$defs", {}):
        raise ValueError(f"unsupported or unknown $ref {ref!r}")
    return root["$defs"][ref[len(prefix):]]


def validate(root: dict, value: Any, schema: dict = None, path: str = "") -> list:
    """Return a list of 'path: problem' strings; empty means valid."""
    schema = root if schema is None else schema
    unknown = set(schema) - SUPPORTED
    if unknown:
        raise ValueError(f"schema keyword not supported by schemalite: {sorted(unknown)}")
    if "$ref" in schema:
        return validate(root, value, _resolve(root, schema["$ref"]), path)
    where = path or "document"
    hint = f" ({schema['description']})" if "description" in schema else ""
    if "type" in schema and not TYPES[schema["type"]](value):
        return [f"{where}: expected {schema['type']}, got {type(value).__name__}"]
    if "enum" in schema and value not in schema["enum"]:
        return [f"{where}: {_describe(value)} is not one of {', '.join(map(str, schema['enum']))}"]
    errors: list = []
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errors.append(f"{where}: must not be empty")
        if len(value) > schema.get("maxLength", len(value)):
            errors.append(f"{where}: {len(value)} characters, limit is {schema['maxLength']}")
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            errors.append(f"{where}: {_describe(value)} is not valid{hint}")
        if schema.get("format") == "date" and not _is_date(value):
            errors.append(f"{where}: {_describe(value)} is not a valid date; use YYYY-MM-DD")
    elif isinstance(value, int) and not isinstance(value, bool):
        if value < schema.get("minimum", value) or value > schema.get("maximum", value):
            low, high = schema.get("minimum", "any"), schema.get("maximum", "any")
            errors.append(f"{where}: {value} is outside the range {low} to {high}")
    elif isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{where}: needs at least {schema['minItems']} item(s), has {len(value)}")
        for index, item in enumerate(value):
            errors += validate(root, item, schema.get("items", {}), f"{path}[{index}]")
    elif isinstance(value, dict):
        prefix = f"{path}." if path else ""
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{prefix}{key}: required field is missing")
        properties = schema.get("properties", {})
        extra = schema.get("additionalProperties", True)
        for key in sorted(value):
            if key in properties:
                errors += validate(root, value[key], properties[key], prefix + key)
            elif extra is False:
                errors.append(f"{prefix}{key}: unknown field")
            elif isinstance(extra, dict):
                errors += validate(root, value[key], extra, prefix + key)
    return errors
