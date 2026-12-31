"""026 phase 3: a J-Lens concept pair set from the minimal-pair chain (FR-026.21, .22; FTASKS 11.x).

The same REAL pieces as ``test_minimal_pair_chain.py`` (007's run against the fake miServer, 002's
build over the PRODUCTION registry, 005's judge task body). The judge answers from the ROW text
through its own table, never from the concept columns, so a pair is verified or not by what the
judge said, and the latent rule decides from the text against the row's own concept and answer.
"""

from __future__ import annotations

from typing import Any

import httpx
import pyarrow as pa
from sqlalchemy import select

from src.core.database import sync_session_factory
from src.models.recipe import Recipe, RecipeBody, RecipeRevision
from src.models.version import Version
from src.services.row_keys import compute_row_key
from tests.integration.minimal_pairs.test_minimal_pair_chain import (
    CHAINS,
    advance,
    chain_get,
    judge_job,
    load_judge,
    rows_of,
    template_id,
)
from tests.support.generation_fixtures import Gen, make_version
from tests.support.operator_build_driver import RealDriver

CONCEPT_RUBRIC = {
    "style": "binary",
    "messages": [
        {
            "role": "user",
            "content": "Which concept does ROW express, A ({concept_a}) or B ({concept_b})?\n"
            "ROW: {text}\nEND\nEnd with VERDICT: a or b.",
        }
    ],
    "input_fields": ["text", "concept_a", "concept_b"],
    "parser": "verdict_line_v1",
    "allowed_verdicts": ["a", "b"],
}

# seed text -> (counterpart text, concept a, answer a, concept b, answer b)
SEEDS: dict[str, tuple[str, str, str, str, str]] = {
    "the city of lights at night": (
        "the city of canals at night",
        "Paris",
        "France",
        "Venice",
        "Italy",
    ),
    "a tower of iron over the river": (
        "a tower that leans over the square",
        "Paris",
        "France",
        "Pisa",
        "Italy",
    ),
    "the old capital by the seine": (
        "the old capital by the tiber",
        "Paris",
        "France",
        "Rome",
        "Italy",
    ),
    "we walked through paris in spring": (
        "we walked through venice in spring",
        "Paris",
        "France",
        "Venice",
        "Italy",
    ),
    "she flew to france for bread": (
        "she flew to italy for bread",
        "Paris",
        "France",
        "Rome",
        "Italy",
    ),
    "the river city at dawn": ("the river city at dusk", "Paris", "France", "Venice", "Italy"),
}
# what the judge says of each text (the counterpart of the last seed still reads as a)
JUDGE = dict.fromkeys(SEEDS, "a") | {v[0]: "b" for v in SEEDS.values()}
JUDGE["the river city at dusk"] = "a"
HELD_OUT = ("held out row about a city",)


def concept_table() -> pa.Table:
    rows: list[dict[str, Any]] = []
    for split, texts in (("train", list(SEEDS)), ("test", list(HELD_OUT))):
        for t in texts:
            _, ca, aa, cb, ab = SEEDS.get(t, ("", "x", "y", "z", "w"))
            row: dict[str, Any] = {
                "text": t,
                "concept": ca,
                "answer": aa,
                "concept_b": cb,
                "answer_b": ab,
            }
            row["_dw_row_key"] = compute_row_key(row, ["text"])
            row.update(
                {
                    "_dw_occurrence": 0,
                    "_dw_split": split,
                    "_dw_origin": "source",
                    "_dw_source_id": None,
                    "_dw_source_locator": None,
                    "_dw_parent_keys": None,
                }
            )
            rows.append(row)
    fields = [(c, pa.string()) for c in ("text", "concept", "answer", "concept_b", "answer_b")]
    return pa.Table.from_pylist(
        rows,
        schema=pa.schema(
            [
                *fields,
                ("_dw_row_key", pa.string()),
                ("_dw_occurrence", pa.int32()),
                ("_dw_split", pa.string()),
                ("_dw_origin", pa.string()),
                ("_dw_source_id", pa.string()),
                ("_dw_source_locator", pa.string()),
                ("_dw_parent_keys", pa.list_(pa.string())),
            ]
        ),
    )


def answer(messages: list[dict[str, Any]], body: dict[str, Any]) -> str:
    content = str(messages[-1]["content"])
    if "ROW: " in content:
        row = content.split("ROW: ", 1)[1].split("\nEND", 1)[0]
        return f"Reading it.\nVERDICT: {JUDGE[row]}"
    seed = content.split("Text:\n", 1)[1]
    return SEEDS[seed][0]


async def concept_body(client: httpx.AsyncClient, version: str, **mode: Any) -> dict[str, Any]:
    created = await client.post(
        "/api/v1/rubrics", json={"name": "jl/concept", "body": CONCEPT_RUBRIC}
    )
    assert created.status_code == 201, created.text
    return {
        "input_version_id": version,
        "text_column": "text",
        "seed_splits": ["train"],
        "sample_size": 50,
        "seed": 5,
        "respond_template_id": await template_id(client),
        "rubric_id": created.json()["id"],
        "flip_from": "a",
        "flip_to": "b",
        "judge_seed": 1,
        "concept_mode": {
            "model_id": "meta-llama/Llama-3.1-8B",
            "concept_column": "concept",
            "answer_column": "answer",
            "concept_b_column": "concept_b",
            "answer_b_column": "answer_b",
            "uses": ["swap"],
            "latent": True,
            **mode,
        },
    }


def version_input() -> str:
    roles = dict.fromkeys(("concept", "answer", "concept_b", "answer_b"), "metadata")
    return make_version(concept_table(), target_type="detector", roles={"text": "content", **roles})


async def test_a_latent_concept_pair_set_keeps_verified_unstated_pairs_split_whole(
    client: httpx.AsyncClient, gen: Gen, chain_env: RealDriver
) -> None:
    gen.fake.gen_answer = answer
    body = await concept_body(client, version_input())
    planned = await client.post(f"{CHAINS}/plan", json=body)
    assert planned.status_code == 200, planned.text
    assert planned.json()["judge"]["field_map"] == {
        "text": "text",
        "concept_a": "concept",
        "concept_b": "concept_b",
    }
    started = await client.post(CHAINS, json=body)
    assert started.status_code == 202, started.text
    chain = started.json()
    assert gen.run_until_done(chain["stages"][0]["run_id"]).state == "completed"
    moved = await advance(chain["id"])
    assert driver_ok(chain_env, moved.scope_job_id)
    load_judge(gen)
    judging = await advance(chain["id"])
    assert judging.judge_run_id is not None, judging.error
    # T-B9: the counterparts carry their seed's concept columns, so the judge read them on both rows
    scope_rows = rows_of(str(judging.scope_version_id))
    generated = [r for r in scope_rows if r["_dw_origin"] == "generated"]
    assert len(generated) == 6
    for row in generated:
        seed = next(s for s, v in SEEDS.items() if v[0] == row["text"])
        assert (row["concept"], row["concept_b"]) == (SEEDS[seed][1], SEEDS[seed][3])
    from src.workers import label_run_tasks

    label_run_tasks.run_job(judge_job(judging.judge_run_id))
    pairing = await advance(chain["id"])
    assert pairing.pair_job_id is not None
    assert driver_ok(chain_env, pairing.pair_job_id)
    done = await advance(chain["id"])
    assert done.state == "completed", done.error
    out = await chain_get(client, chain["id"])
    assert out["counts"]["pairs_verified"] == 3
    assert out["counts"]["unverified_by_reason"] == {"flip_not_verified": 1}
    assert out["counts"]["pairs_latent_dropped"] == {"answer_in_prompt": 1, "concept_in_prompt": 1}

    rows = rows_of(out["pair_version_id"])
    assert len(rows) == 6
    by_pair: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_pair.setdefault(row["pair_id"], []).append(row)
    assert len(by_pair) == 3
    for members in by_pair.values():
        a = next(m for m in members if m["pair_role"] == "a")
        b = next(m for m in members if m["pair_role"] == "b")
        assert a["_dw_split"] == b["_dw_split"] in ("dev", "test")
        _, ca, aa, cb, ab = SEEDS[a["text"]]
        assert (a["concept"], a["answer"], b["concept"], b["answer"]) == (ca, aa, cb, ab)
        assert b["text"] == SEEDS[a["text"]][0]
    assert "we walked through paris in spring" not in {r["text"] for r in rows}
    assert "she flew to france for bread" not in {r["text"] for r in rows}

    with sync_session_factory()() as db:
        version = db.get(Version, out["pair_version_id"])
        assert version is not None
        marks = {s["name"]: s["jlens"] for s in version.splits}
        revision = db.get(RecipeRevision, version.recipe_revision_id)
        recipe = db.get(Recipe, revision.recipe_id) if revision else None
    assert sum(m["pairs"] for m in marks.values()) == 3
    for name, mark in marks.items():
        assert mark["set_kind"] == "minimal_pairs" and mark["split_role"] == name
        assert mark["uses"] == ["swap"] and mark["latent"] is True
        assert mark["model_id"] == "meta-llama/Llama-3.1-8B"
    assert recipe is not None


def driver_ok(driver: RealDriver, job_id: str | None) -> bool:
    return job_id is not None and driver.run(job_id) == "completed"


async def test_verdict_mode_chains_keep_the_one_point_zero_operators(
    client: httpx.AsyncClient, gen: Gen, chain_env: RealDriver
) -> None:
    """A chain without concept mode still names version "1" of both operators (identity kept)."""
    from tests.integration.minimal_pairs.test_minimal_pair_chain import run_chain_to_judge

    chain_id = await run_chain_to_judge(client, gen, chain_env)
    with sync_session_factory()() as db:
        recipe = db.execute(
            select(Recipe).where(Recipe.name == f"minimal-pairs-scope-{chain_id}")
        ).scalar_one()
        revision = db.get(RecipeRevision, recipe.head_revision_id)
        assert revision is not None
        stored = db.get(RecipeBody, revision.recipe_hash)
        assert stored is not None
        recipe_body = dict(stored.body)
    steps = recipe_body["steps"]
    assert [(s["operator"], s["version"]) for s in steps] == [
        ("dw_generated_rows", "1"),
        ("minimal_pair_scope", "1"),
    ]
    assert "copy_columns" not in steps[1]["params"] and "jlens" not in recipe_body


async def test_concept_mode_refuses_a_rubric_that_is_not_a_concept_rubric(
    client: httpx.AsyncClient, gen: Gen, chain_env: RealDriver
) -> None:
    from tests.integration.minimal_pairs.test_minimal_pair_chain import rubric_id

    body = await concept_body(client, version_input())
    body["rubric_id"] = await rubric_id(client)  # reads only `text`, answers yes/no
    refused = await client.post(f"{CHAINS}/plan", json=body)
    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["code"] == "JLENS_CONCEPT_RUBRIC_REQUIRED"


async def test_concept_mode_needs_the_a_b_verdicts(
    client: httpx.AsyncClient, gen: Gen, chain_env: RealDriver
) -> None:
    body = await concept_body(client, version_input())
    body["flip_from"], body["flip_to"] = "yes", "no"
    refused = await client.post(f"{CHAINS}/plan", json=body)
    assert refused.status_code == 422
