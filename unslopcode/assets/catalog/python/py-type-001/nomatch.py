from typing import Any


def load(raw: str) -> object:
    return raw


def store(value: object, other: int) -> None:
    pass


def untyped(value):
    return value


def listing(items: list[Any]) -> dict[str, Any]:
    return {"items": items}


settings: Any = None
Payload = dict[str, Any]
