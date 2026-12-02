from typing import Any, Optional


def load(raw: str) -> Any:  # hit
    return raw


def store(value: Any) -> None:  # hit
    pass


def forward(*args: Any, **kwargs: Any) -> None:  # hit
    pass


def maybe(value: Optional[Any]) -> object:  # hit
    return value


class Cache:
    def put(self, key: str, value: Any) -> int:  # hit
        return 1
