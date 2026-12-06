"""Start-up check: the code vocabularies match the `vocabulary` section of the YAML."""

from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict

from customer360.domain.vocabulary import (
    TRAIT_CATEGORY_AND_STATUS,
    ApprovalCode,
    Predicate,
    TraitKey,
    ViolationCode,
)


def describe_set_difference(name: str, in_yaml: set[str], in_code: set[str]) -> tuple[str, ...]:
    missing_in_code = tuple(
        f"{name}: '{value}' is in the YAML but not in code" for value in sorted(in_yaml - in_code)
    )
    missing_in_yaml = tuple(
        f"{name}: '{value}' is in code but not in the YAML" for value in sorted(in_code - in_yaml)
    )
    return missing_in_code + missing_in_yaml


def describe_trait_key_drift(yaml_trait_keys: Mapping[str, Mapping[str, str]]) -> tuple[str, ...]:
    key_drift = describe_set_difference(
        "trait_keys", set(yaml_trait_keys), {member.value for member in TraitKey}
    )
    category_and_status_drift = tuple(
        f"trait_keys: '{trait_key.value}' is {category.value}/{status.value} in code "
        f"but {yaml_trait_keys[trait_key.value].get('category')}/"
        f"{yaml_trait_keys[trait_key.value].get('status')} in the YAML"
        for trait_key, (category, status) in TRAIT_CATEGORY_AND_STATUS.items()
        if trait_key.value in yaml_trait_keys
        and (
            yaml_trait_keys[trait_key.value].get("category"),
            yaml_trait_keys[trait_key.value].get("status"),
        )
        != (category.value, status.value)
    )
    return key_drift + category_and_status_drift


class YamlVocabulary(BaseModel):
    """The `vocabulary` section of expected_results.yaml, as far as code checks it."""

    model_config = ConfigDict(frozen=True)

    predicates: dict[str, str]
    violation_codes: list[str]
    approval_codes: list[str]
    trait_keys: dict[str, dict[str, str]]


def find_vocabulary_drift(yaml_vocabulary: Mapping[str, object]) -> tuple[str, ...]:
    """Compare the code vocabularies with the `vocabulary` section of the YAML."""
    vocabulary = YamlVocabulary.model_validate(yaml_vocabulary)
    return (
        describe_set_difference(
            "predicates", set(vocabulary.predicates), {member.value for member in Predicate}
        )
        + describe_set_difference(
            "violation_codes",
            set(vocabulary.violation_codes),
            {member.value for member in ViolationCode},
        )
        + describe_set_difference(
            "approval_codes",
            set(vocabulary.approval_codes),
            {member.value for member in ApprovalCode},
        )
        + describe_trait_key_drift(vocabulary.trait_keys)
    )
