"""Recorded tool calls beyond each tool's one documented call (``EXPECTED_CALLS``).

ENH-014 PW0 Q-D2 (a): a field of a PATCH or PUT route counts on the MCP side only when a call of the
REAL tool, through the recording client, sends that key; "the guard may need one recorded call per
optional argument". A route a tool reaches only with one argument set (``dataworks_revise_recipe``
with ``lower_visibility_floor=true``) is shown the same way.

Each entry: ``name -> (tool, arguments, method, path relative to /api/v1)``. The guard drives the
tool on the deployed registry and requires exactly one recorded call with that method and path; the
keys of its JSON body are the fields it sends.
"""

from __future__ import annotations

from typing import Any

EXTRA_CALLS: dict[str, tuple[str, dict[str, Any], str, str]] = {
    # Train D4 (D4-Q1): the floor removal goes to its own gated route.
    "revise_recipe.lower_floor": (
        "dataworks_revise_recipe",
        {"recipe_id": "rcp_1", "body": {"steps": []}, "lower_visibility_floor": True},
        "POST",
        "/recipes/rcp_1/revisions/lower-floor",
    ),
    # Sweep miDataworks 21: the dataset's target type through the same PATCH.
    "update_dataset.target_type": (
        "dataworks_update_dataset",
        {"dataset_id": "ds_1", "target_type": "detector"},
        "PATCH",
        "/datasets/ds_1",
    ),
    # Sweep miDataworks 34, 37, 40: the detector-set fields the documented call leaves out.
    "update_detector_set.roles_ref_borrow": (
        "dataworks_update_detector_set",
        {
            "set_id": "dts_1",
            "positive_meaning": "the text shows it",
            "roles": [
                {
                    "role": "train",
                    "version_id": "ver_1",
                    "split": "train",
                    "input_column": "text",
                    "label_column": "label",
                    "label_mapping": {"a": "positive", "b": "negative"},
                }
            ],
            "monitored_ref": {"kind": "role", "role_index": 0},
            "borrows_from_set_id": "dts_2",
        },
        "PATCH",
        "/detector-sets/dts_1",
    ),
    # Sweep miDataworks 51: a price and its clear travel with the role write.
    "propose_endpoint_role.price": (
        "dataworks_propose_endpoint_role",
        {"role": "judge", "price_per_call_usd": 0.002},
        "PUT",
        "/endpoint-roles/judge",
    ),
    "propose_endpoint_role.clear_price": (
        "dataworks_propose_endpoint_role",
        {"role": "judge", "clear_price": True},
        "PUT",
        "/endpoint-roles/judge",
    ),
}
