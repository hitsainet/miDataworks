"""ENH-011 DW-2 (train D1 review, D1-DEBT-1): the floor DW-2 refuses on is readable.

DW-2 refuses a call when a version's ``visibility_floor`` is ``private_only``, but no route
answered that column, so an operator or agent could learn it only from the refusal. ``GET
/api/v1/versions/{id}`` now answers it (and its ``fields`` trim can ask for it alone). Control:
the ``visibility_floor=`` line of ``version_read_service.version_out`` removed turns this red.
"""

from __future__ import annotations

from pathlib import Path

import httpx

from tests.integration.endpoint_locality.helpers import make_version


async def test_a_versions_floor_is_answered_by_its_read(
    client: httpx.AsyncClient, clean_db: None, data_dir: Path
) -> None:
    marked = make_version(data_dir, ["a", "b"], floor="private_only")
    plain = make_version(data_dir, ["c", "d"], sensitivity="sensitive")
    for version_id, floor in ((marked, "private_only"), (plain, None)):
        whole = await client.get(f"/api/v1/versions/{version_id}")
        assert whole.status_code == 200, whole.text
        assert whole.json()["visibility_floor"] == floor
        trimmed = await client.get(
            f"/api/v1/versions/{version_id}", params={"fields": "visibility_floor"}
        )
        assert trimmed.status_code == 200, trimmed.text
        body = trimmed.json()
        assert body["visibility_floor"] == floor
        assert set(body) == {
            "id",
            "dataset_id",
            "dataset_name",
            "number",
            "state",
            "sensitivity",
            "visibility_floor",
        }
