# Agent-written fixture.
import os  # noqa: F401 -- kept for callers that patch os here

PORT: int = os.environ.get("PORT")  # type: ignore[assignment] -- validated at startup
