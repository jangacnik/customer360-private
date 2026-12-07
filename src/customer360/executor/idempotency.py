# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: The exact idempotency key formula of brief 5.3.
# WHY: Same customer + action + target + params + session -> same key -> the executor replays
#   instead of executing twice (INV-6).
# ======================================================================

"""Idempotency key: the exact formula of brief 5.3."""

import hashlib
import json

from customer360.domain.contract.actions import ActionParams
from customer360.domain.vocabulary import ActionType

IDEMPOTENCY_KEY_LENGTH = 32


# NOTE: Sorted keys, compact separators, UTF-8; None -> "" (the brief does not define null, so this
#   is our documented choice).
def canonical_json(params: ActionParams) -> str:
    params_without_nulls = {
        name: "" if value is None else value
        for name, value in params.model_dump(mode="json").items()
    }
    return json.dumps(
        params_without_nulls,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def make_idempotency_key(
    *,
    customer_id: str,
    action_type: ActionType,
    target_resource_id: str | None,
    params: ActionParams,
    active_session_id: str | None,
) -> str:
    """sha256(customer_id|action_type|target|canonical_json(params)|session), first 32 hex.

    A null value is the empty string, also inside params. The brief does not define null.
    """
    joined_fields = "|".join(
        (
            customer_id,
            action_type.value,
            target_resource_id or "",
            canonical_json(params),
            active_session_id or "",
        )
    )
    return hashlib.sha256(joined_fields.encode("utf-8")).hexdigest()[:IDEMPOTENCY_KEY_LENGTH]
