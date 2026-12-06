"""Fake session store for the unit tests: in memory, and it records the improve calls."""

from customer360.domain.session import ImproveSummary


class MemorySessionStore:
    def __init__(self) -> None:
        self.lines_by_key: dict[str, list[str]] = {}
        self.improved_session_keys: list[str] = []

    async def write_session_entry(self, customer_id: str, session_key: str, json_line: str) -> None:
        self.lines_by_key.setdefault(session_key, []).append(json_line)

    async def read_session_entries(self, customer_id: str, session_key: str) -> tuple[str, ...]:
        return tuple(self.lines_by_key.get(session_key, []))

    async def improve_session(self, customer_id: str, session_key: str) -> ImproveSummary:
        self.improved_session_keys.append(session_key)
        return ImproveSummary(stage_statuses={"persist_session_qa": "completed"})
