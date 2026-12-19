"""``services/wsp_partitions.py`` (021 FTID I5, I7) and the character unit it measures in."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pytest


def test_character_count_is_code_points_not_grapheme_clusters() -> None:
    """021 FTASKS 0.7 (R1A-D21): ``pc.utf8_length`` counts Unicode code points, Python's ``len``.

    An emoji with a skin-tone modifier is ONE grapheme cluster and TWO code points; a decomposed
    "e" + combining acute is two code points. The WSP ``length`` and ``min_chars`` promise
    "characters" in this unit (docs/versions.md)."""
    values = ["abc", "é", "é", "\U0001f44d\U0001f3fd", "日本語", ""]
    counted = pc.utf8_length(pa.array(values)).to_pylist()
    assert counted == [3, 1, 2, 2, 3, 0]
    assert counted == [len(v) for v in values]
    assert pc.binary_length(pa.array(values)).to_pylist() != counted  # not bytes either


def _write(path: Path, texts: list[str | None], keys: list[str] | None = None) -> Path:
    import pyarrow.parquet as pq

    path.parent.mkdir(parents=True, exist_ok=True)
    keys = keys or [f"{i:064x}" for i in range(len(texts))]
    pq.write_table(
        pa.table(
            {
                "_dw_row_key": pa.array(keys, pa.string()),
                "_dw_origin": pa.array(["source"] * len(texts), pa.string()),
                "text": pa.array(texts, pa.string()),
            }
        ),
        path,
    )
    return path


def test_measure_counts_code_points_with_the_lower_median(data_dir: Path) -> None:
    from src.services.wsp_partitions import measure

    path = _write(data_dir / "m.parquet", ["ab", "abcd", None, "\U0001f44d\U0001f3fd"])
    length, _ = measure(path, "text")
    assert length == {"unit": "characters", "min": 0, "max": 4, "median": 2}


def test_an_empty_written_wsp_split_is_refused(data_dir: Path) -> None:
    """FR-021.9: a marked split WRITTEN with no rows (a declared-empty held-out split of a
    behaviour plan) is refused like one the build never wrote (M-15)."""
    from src.services.assembly import BuildRefusal
    from src.services.wsp_partitions import check_finalize

    empty = _write(data_dir / "staging" / "hold.parquet", [])
    roles = {
        "hold": {
            "held_out": True,
            "wsp": {
                "role": "wsp_heldout",
                "set_kind": "everyday_text",
                "text_column": "text",
                "min_chars": 0,
            },
        }
    }
    with pytest.raises(BuildRefusal) as caught:
        check_finalize(None, [("hold", empty)], roles, [], roles_declared_by_step=True)
    assert caught.value.code == "wsp_partition_empty"
    assert caught.value.details["split"] == "hold"


# --- 021 A2: protected roles through check_finalize on real files (FR-021.34 test (b), (d)) -------

PROTECTED = ("wsp_heldout", "wsp_validation", "wsp_calibration", "wsp_hidden_regression")


def _mark(role: str, **extra: object) -> dict[str, object]:
    return {
        "role": role,
        "set_kind": "everyday_text",
        "text_column": "text",
        "min_chars": 0,
        **extra,
    }


def _write_rows(
    path: Path, keys: list[str], origin: str = "source", extra: dict[str, list] | None = None
) -> Path:
    import pyarrow.parquet as pq

    path.parent.mkdir(parents=True, exist_ok=True)
    cols = {
        "_dw_row_key": pa.array(keys, pa.string()),
        "_dw_origin": pa.array([origin] * len(keys), pa.string()),
        "text": pa.array([f"row {k}" for k in keys], pa.string()),
        **{k: pa.array(v) for k, v in (extra or {}).items()},
    }
    pq.write_table(pa.table(cols), path)
    return path


class _Session:
    """``session.get(Version, id)``: an input version with the given stored splits."""

    def __init__(self, splits: list[dict[str, object]]) -> None:
        self._splits = splits

    def get(self, _model: object, version_id: str) -> object:
        return type("V", (), {"id": version_id, "splits": self._splits})()


def _check(session, written, roles, inputs=(), declared=True):  # type: ignore[no-untyped-def]
    from src.services.assembly import BuildRefusal
    from src.services.wsp_partitions import check_finalize

    with pytest.raises(BuildRefusal) as caught:
        check_finalize(session, written, roles, list(inputs), roles_declared_by_step=declared)
    return caught.value


def _k(i: int) -> str:
    return f"{i:064x}"


@pytest.mark.parametrize("role", PROTECTED)
def test_check4_protected_split_shares_no_row(role: str, data_dir: Path) -> None:
    hold = _write_rows(data_dir / "s" / "hold.parquet", [_k(1), _k(2)])
    train = _write_rows(data_dir / "s" / "train.parquet", [_k(2), _k(3)])
    roles = {"hold": {"held_out": True, "wsp": _mark(role)}, "train": {"held_out": False}}
    err = _check(None, [("hold", hold), ("train", train)], roles)
    assert err.code == "wsp_heldout_shares_rows"
    assert err.details["splits"] == ["hold", "train"]
    # 027 FR-027.19: an exact-key proof says so and points to C-3 for near duplicates
    assert "no exact shared row" in err.message
    assert "near duplicates are checked by C-3" in err.message


def _input(data_dir: Path, role: str, keys: list[str]) -> list[dict[str, object]]:
    _write_rows(data_dir / "v1" / "hold.parquet", keys)
    return [{"name": "hold", "path": "v1/hold.parquet", "held_out": True, "wsp": _mark(role)}]


@pytest.mark.parametrize("role", PROTECTED)
def test_check5_inherited_protected_rows_never_leave(role: str, data_dir: Path) -> None:
    session = _Session(_input(data_dir, role, [_k(1), _k(2)]))
    hold = _write_rows(data_dir / "s" / "hold.parquet", [_k(1)])
    train = _write_rows(data_dir / "s" / "train.parquet", [_k(2)])
    roles = {"hold": {"held_out": True, "wsp": _mark(role)}, "train": {"held_out": False}}
    err = _check(session, [("hold", hold), ("train", train)], roles, ["v1"])
    assert err.code == "wsp_heldout_rows_left_heldout"
    assert (err.details["split"], err.details["into"]) == ("hold", "train")


@pytest.mark.parametrize("role", PROTECTED)
def test_check6_protected_split_holds_no_generated_row(role: str, data_dir: Path) -> None:
    hold = _write_rows(data_dir / "s" / "hold.parquet", [_k(1)], origin="generated")
    roles = {"hold": {"held_out": True, "wsp": _mark(role)}}
    err = _check(None, [("hold", hold)], roles)
    assert err.code == "wsp_heldout_contains_generated"
    assert (err.details["split"], err.details["sample_keys"]) == ("hold", [_k(1)])


@pytest.mark.parametrize("role", PROTECTED)
def test_check7_inherited_protected_split_does_not_grow(role: str, data_dir: Path) -> None:
    session = _Session(_input(data_dir, role, [_k(1)]))
    hold = _write_rows(data_dir / "s" / "hold.parquet", [_k(1), _k(9)])
    roles = {"hold": {"held_out": True, "wsp": _mark(role)}}
    err = _check(session, [("hold", hold)], roles, ["v1"])
    assert err.code == "wsp_heldout_grew"
    assert err.details["added"] == 1


@pytest.mark.parametrize(
    ("inherited", "declared"),
    [("wsp_heldout", "wsp_validation"), ("wsp_validation", "wsp_hidden_regression")],
)
def test_d_a_protected_split_keeps_its_role(inherited: str, declared: str, data_dir: Path) -> None:
    session = _Session(_input(data_dir, inherited, [_k(1)]))
    hold = _write_rows(data_dir / "s" / "hold.parquet", [_k(1)])
    roles = {"hold": {"held_out": True, "wsp": _mark(declared)}}
    err = _check(session, [("hold", hold)], roles, ["v1"])
    assert err.code == "wsp_protected_role_changed"
    assert {k: err.details[k] for k in ("split", "version_id", "inherited", "declared")} == {
        "split": "hold",
        "version_id": "v1",
        "inherited": inherited,
        "declared": declared,
    }


def test_d_same_role_redeclared_passes(data_dir: Path) -> None:
    from src.services.wsp_partitions import check_finalize

    session = _Session(_input(data_dir, "wsp_validation", [_k(1)]))
    hold = _write_rows(data_dir / "s" / "hold.parquet", [_k(1)])
    roles = {"hold": {"held_out": True, "wsp": _mark("wsp_validation")}}
    out = check_finalize(session, [("hold", hold)], roles, ["v1"], roles_declared_by_step=True)
    assert set(out) == {"hold"}


# --- A2 D31: the group key -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("values", "problem"),
    [
        (None, "do not carry"),
        (["a", None], "empty on 1"),
        (["a", ""], "empty on 1"),
        ([1.0, float("nan")], "NaN on 1"),
    ],
    ids=["missing", "null", "empty", "nan"],
)
def test_finalize_refuses_an_unfilled_group_column(
    values: list | None, problem: str, data_dir: Path
) -> None:
    extra = {"src": values} if values is not None else None
    hold = _write_rows(data_dir / "s" / "hold.parquet", [_k(1), _k(2)], extra=extra)
    group = {"kind": "source", "column": "src"}
    roles = {"hold": {"held_out": True, "wsp": _mark("wsp_heldout", group_key=group)}}
    err = _check(None, [("hold", hold)], roles)
    assert err.code == "wsp_group_column_invalid"
    assert (err.details["split"], err.details["group_key"]) == ("hold", group)
    assert problem in str(err)


def test_finalize_accepts_a_filled_group_column(data_dir: Path) -> None:
    from src.services.wsp_partitions import check_finalize

    hold = _write_rows(data_dir / "s" / "hold.parquet", [_k(1), _k(2)], extra={"src": ["a", "b"]})
    group = {"kind": "source", "column": "src"}
    roles = {"hold": {"held_out": True, "wsp": _mark("wsp_heldout", group_key=group)}}
    assert set(check_finalize(None, [("hold", hold)], roles, [], roles_declared_by_step=True)) == {
        "hold"
    }


def test_declared_marks_carry_the_group_key_only_when_declared() -> None:
    from src.services.wsp_partitions import declared_from_params

    params = {
        "split_names": ["train", "test", "val"],
        "wsp_roles": ["wsp_practice", "wsp_heldout", "wsp_validation"],
        "wsp_set_kinds": ["everyday_text"] * 3,
        "wsp_min_chars": [0, 0, 0],
        "wsp_text_column": "text",
        "wsp_group_keys": ["none", "source", "none"],
        "wsp_group_columns": ["", "src", ""],
    }
    marks = declared_from_params(params)
    assert "group_key" not in marks["train"] and "group_key" not in marks["val"]
    assert marks["test"]["group_key"] == {"kind": "source", "column": "src"}


def test_shipped_wsp_always_states_group_key(data_dir: Path) -> None:
    from src.services.wsp_partitions import shipped_wsp

    path = _write_rows(data_dir / "s" / "hold.parquet", [_k(1)], extra={"cam": ["c1"]})
    stored = {"name": "hold", "wsp": {**_mark("wsp_heldout"), "version_length": {}}}
    assert shipped_wsp(stored, path)["group_key"] is None
    grouped = {"kind": "camera", "column": "cam"}
    stored["wsp"]["group_key"] = grouped
    assert shipped_wsp(stored, path)["group_key"] == grouped


@pytest.mark.parametrize(
    ("extra", "suffix"),
    [
        (None, "parquet"),
        ({"cam": [None, "c1"]}, "parquet"),
        ({"cam": ["", "c1"]}, "parquet"),
        (None, "jsonl"),
    ],
)
def test_shipped_wsp_refuses_a_group_column_the_file_does_not_carry(
    data_dir: Path, extra: dict | None, suffix: str
) -> None:
    """A2 D31: the shipped file is what the scorer reads group ids from; a projection that drops
    or blanks the declared column is refused at ship, not discovered as a silent row resample."""
    import json

    from src.core.errors import AppError
    from src.services.wsp_partitions import shipped_wsp

    if suffix == "parquet":
        path = _write_rows(data_dir / "s" / "hold.parquet", [_k(1), _k(2)], extra=extra)
    else:
        path = data_dir / "s" / "hold.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps({"text": f"row {i}"}) + "\n" for i in range(2)))
    stored = {
        "name": "hold",
        "wsp": {
            **_mark("wsp_heldout"),
            "version_length": {},
            "group_key": {"kind": "camera", "column": "cam"},
        },
    }
    with pytest.raises(AppError) as info:
        shipped_wsp(stored, path)
    assert info.value.code == "wsp_group_column_invalid"
    assert info.value.details == {"split": "hold", "group_key": {"kind": "camera", "column": "cam"}}
