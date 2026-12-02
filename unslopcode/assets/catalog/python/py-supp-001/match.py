# Agent-written fixture.
import os  # noqa  # hit

PORT: int = os.environ.get("PORT")  # type: ignore  # hit
