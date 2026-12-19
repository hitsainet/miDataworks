"""026 FTASKS 20.3: no fixture sentence in any refusal, log record, warning or answer, plain or encoded.

Every annotation row carries one sentinel sentence (its label and its top tokens). The routes are
driven through a refusal of each kind the rows can cause, a build, judging with independence
warnings, the labels build and the set read; every answer body and every log record is then
searched for the sentence as written, JSON-escaped and base64-encoded (memory
``leak-tests-must-look-for-the-encoded-form``). The MCP tools relay these route bodies unchanged.
"""

from __future__ import annotations

import base64
import json
import logging
from typing import Any

import httpx
import pytest

from tests.support.operator_build_driver import RealDriver

from .test_annotation_sets import (
    MODEL,
    OVERRIDE,
    J,
    _operators,
    built,
    dataset,
    feature,
    judges,
    real_driver,
    rows_of,
    standalone,
    workbench,
)

__all__ = ["_operators", "real_driver", "standalone", "workbench"]

SECRET = "Quentin's violet harbour lantern sings at noon"


def forms(text: str) -> list[str]:
    """The text as written, JSON-escaped, and base64 at each of the three byte alignments it can
    take inside a larger encoded value (the edge groups, which mix in neighbouring bytes, dropped).
    """
    out = [text, json.dumps(text)[1:-1]]
    for k in range(3):
        for enc in (base64.b64encode, base64.urlsafe_b64encode):
            core = enc(b"\0" * k + text.encode()).decode()
            out.append(core[4 if k else 0 : -4])
    return out


def secret_row(i: int, **kw: Any) -> dict[str, Any]:
    row = feature(i, **kw)
    row["existing_label"] = f"{SECRET} {i}"
    row["top_tokens"] = json.dumps([SECRET])
    return row


def assert_clean(where: str, blob: str) -> None:
    for form in forms(SECRET):
        assert form not in blob, f"{where} carries the row text ({form[:24]}...)"


async def test_no_row_text_in_refusals_warnings_answers_or_logs(
    client: httpx.AsyncClient,
    operator_name: str,
    real_driver: RealDriver,
    standalone: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    bodies: list[tuple[str, str]] = []
    ds = await dataset(client)

    async def post(path: str, body: dict[str, Any]) -> httpx.Response:
        r = await client.post(path, json=body)
        bodies.append((f"POST {path} {r.status_code}", r.text))
        return r

    # refusals: a row of another model, a closed gate with no override
    other = secret_row(1)
    other["model_id"] = "other/model"
    r = await post(
        f"{J}/annotation-features",
        {"dataset_id": ds, "rows": [secret_row(0), other], "model_id": MODEL},
    )
    assert r.status_code >= 400, r.text
    r = await post(
        f"{J}/annotation-features",
        {"dataset_id": ds, "rows": [secret_row(0), secret_row(1, gate="no_go")], "model_id": MODEL},
    )
    assert r.json()["error"]["code"] == "jlens_lens_ungated_unacknowledged", r.text

    # a build, judging with warnings, a same-family refusal, labels, the set reads
    rows = [secret_row(i) for i in range(4)] + [secret_row(4, gate="no_go", override=OVERRIDE)]
    r = await post(
        f"{J}/annotation-features",
        {"dataset_id": ds, "rows": rows, "model_id": MODEL, "subject_model": MODEL},
    )
    assert r.status_code == 202, r.text
    version = built(real_driver, r.json())
    assert any(
        SECRET in str(x["existing_label"]) for x in rows_of(version)
    )  # the row text is there
    ids = judges(version, ["openai/gpt-4o", "meta-llama/Llama-3.1-8B-Instruct"], [{}, {}])
    r = await post(
        f"{J}/annotation-runs",
        {
            "features_version_id": str(version.id),
            "judge_label_run_ids": ids,
            "families": ["q", "q"],
        },
    )
    assert r.json()["error"]["code"] == "jlens_judges_same_family", r.text
    r = await post(
        f"{J}/annotation-runs",
        {
            "features_version_id": str(version.id),
            "judge_label_run_ids": ids,
            "families": ["openai", "llama"],
        },
    )
    assert r.status_code == 201 and r.json()["independence_warnings"], r.text
    r = await post(
        f"{J}/annotation-labels",
        {"dataset_id": ds, "features_version_id": str(version.id), "judge_label_run_ids": ids},
    )
    assert r.status_code == 202, r.text
    labels = built(real_driver, r.json())
    for vid in (version.id, labels.id):
        g = await client.get(f"{J}/sets/{vid}")
        bodies.append((f"GET sets/{vid}", g.text))
        assert g.status_code == 200 and g.json()["caveats"] is not None
    marks = json.dumps([version.splits, labels.splits])
    bodies.append(("split marks", marks))

    for where, blob in bodies:
        assert_clean(where, blob)
    for rec in caplog.records:
        text = rec.getMessage() + " " + json.dumps(rec.__dict__, default=str)
        assert_clean(f"log {rec.name}", text)


def test_the_check_sees_every_form() -> None:
    """The negative control of the search itself: each encoded form is found."""
    for form in forms(SECRET):
        with pytest.raises(AssertionError):
            assert_clean("control", f"prefix {form} suffix")
    for prefix in ("", "[", '["', "ab", "abc"):
        embedded = base64.b64encode(f'{prefix}{SECRET} tail"]'.encode()).decode()
        with pytest.raises(AssertionError):
            assert_clean("control", embedded)
