"""Dataset names: one dataset per customer, so two customers never share a name (INV-2)."""

import re

from customer360.adapters.cognee_store import dataset_name_for


def test_a_dataset_name_is_stable_and_has_a_fixed_shape() -> None:
    """The same customer always gets the same dataset."""
    assert dataset_name_for("CUST-JP-1042") == dataset_name_for("CUST-JP-1042")
    assert re.fullmatch(r"customer_[0-9a-f]{16}", dataset_name_for("CUST-JP-1042"))


def test_ids_that_differ_only_in_case_or_hyphen_get_different_datasets() -> None:
    """INV-2: C-1 and c_1 are two customers. A readable mapping would merge them."""
    names = {dataset_name_for(customer_id) for customer_id in ("C-1", "c_1", "C_1", "c-1")}
    assert len(names) == 4
