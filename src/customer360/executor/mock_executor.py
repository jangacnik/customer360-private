# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: In-memory ledger: idempotency_key -> execution_id. A known key returns replayed=true and
#   does not grow the ledger.
# WHY: Brief 5.3 mock executor; the eval measures executor_delta from ledger_size.
# ISSUE: Ledger is in memory: lost on restart, so idempotency only holds within one process. Fine
#   for a mock; a real one needs a durable store with a unique key.
# ======================================================================

"""Mock executor. A ledger holds each executed action once, by idempotency key (brief 5.3)."""

from collections.abc import Sequence

from customer360.domain.contract.actions import ActionRequest, ExecutedAction

EXECUTION_ID_LENGTH = 12


class MockActionExecutor:
    def __init__(self) -> None:
        self._ledger: dict[str, str] = {}

    @property
    def ledger_size(self) -> int:
        return len(self._ledger)

    def execute(self, actions: Sequence[ActionRequest]) -> tuple[ExecutedAction, ...]:
        """The caller runs this only for an ALLOW verdict. A known key is a replay."""
        executed: list[ExecutedAction] = []
        for action in actions:
            known_execution_id = self._ledger.get(action.idempotency_key)
            execution_id = (
                known_execution_id or f"EXE-{action.idempotency_key[:EXECUTION_ID_LENGTH]}"
            )
            if known_execution_id is None:
                # STATE EDGE: the executor ledger is the only record of executed actions.
                self._ledger[action.idempotency_key] = execution_id
            executed.append(
                ExecutedAction(
                    action_id=action.action_id,
                    idempotency_key=action.idempotency_key,
                    execution_id=execution_id,
                    replayed=known_execution_id is not None,
                )
            )
        return tuple(executed)
