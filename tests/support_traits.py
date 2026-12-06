"""The session SESSION-LINE-88 as turns, and the answer of a good reader (D1)."""

import json
from datetime import datetime
from pathlib import Path

from customer360.domain.session import SessionTurn
from customer360.domain.trait_extraction import ExtractedTrait, ExtractedTraits, ExtractedValueField
from customer360.domain.vocabulary import TraitKey

SESSIONS = json.loads(Path("data/sessions.json").read_text(encoding="utf-8"))
CUSTOMER_ID = "CUST-JP-1042"
RECORDED_AT = datetime.fromisoformat("2026-11-18T12:00:00+09:00")
TURNS = tuple(
    SessionTurn.model_validate(
        {
            "turn_ref": raw["turn_ref"],
            "ts": raw["ts"],
            "speaker": raw["speaker"],
            "text": raw["text"],
        }
    )
    for raw in SESSIONS["SESSION-LINE-88"]["turns"]
)


def extracted(
    trait_key: TraitKey, turn_number: int, value: tuple[ExtractedValueField, ...] = ()
) -> ExtractedTrait:
    return ExtractedTrait(
        trait_key=trait_key, turn_ref=f"SESSION-LINE-88#{turn_number}", value=value
    )


GOOD_ANSWER = ExtractedTraits(
    traits=(
        extracted(TraitKey.POST_LASIK_DISTANCE_PLANO, 1),
        extracted(TraitKey.NO_REUSE_PRE_LASIK_RX, 1),
        extracted(TraitKey.AVOID_METAL_NOSE_PADS, 2),
        extracted(
            TraitKey.FRAME_PREFERENCE,
            2,
            (
                ExtractedValueField(name="material", text="Ultem resin", items=()),
                ExtractedValueField(name="weight", text="featherweight", items=()),
                ExtractedValueField(name="bridge", text=None, items=("keyhole", "saddle")),
            ),
        ),
        extracted(TraitKey.SCREEN_GLARE_FATIGUE, 2),
        extracted(TraitKey.PLANO_BLUE_LIGHT_SUGGESTION, 3),
    )
)
