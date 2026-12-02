from __future__ import annotations

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["dump"]


def dump(data: dict, path: Path) -> None:
    path.write_text(json.dumps(data))
