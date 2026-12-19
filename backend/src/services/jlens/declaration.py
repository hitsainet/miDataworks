"""The recipe's J-Lens declaration, checked before a build starts (feature 026, FR-026.9;
FTID I5; PD-026-22, T-B2).

``check_request`` holds the cheap checks a build would otherwise fail at finalize: the declaration
parses, a fitting corpus's inputs are not sensitive, its declared ``n`` reaches the fitting floor
(R7), its band was read or entered (``band_basis``, R6), and at most 15 overlap versions are named.
It never calls miWorkbench: the plan and build routes fill ``band_basis`` before it runs, so a
rebuild and finalize stay standalone. Finalize re-runs it (``jlens_finalize.check``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import TypeAdapter, ValidationError
from sqlalchemy.orm import Session

from ...core.errors import AppError
from ...schemas.jlens import MAX_OVERLAP_VERSIONS, JlensDeclaration
from .fit_corpus import JLENS_FIT_MIN_ROWS
from .sensitive import refuse_sensitive_fit_corpus

_ADAPTER: TypeAdapter[Any] = TypeAdapter(JlensDeclaration)


def parse(recipe_body: Mapping[str, Any]) -> Any:
    """The body's declaration as its model, or ``None`` when the recipe declares none."""
    raw = recipe_body.get("jlens")
    if raw is None:
        return None
    try:
        return _ADAPTER.validate_python(raw)
    except ValidationError as exc:
        raise AppError(
            "The recipe's J-Lens declaration is not valid.",
            code="jlens_set_unformable",
            status_code=422,
            details={"problem": "declaration_invalid", "errors": exc.errors(include_input=False)},
        ) from None


def check_request(
    session: Session,
    recipe_body: Mapping[str, Any],
    inputs: Sequence[Mapping[str, Any]],
    bindings: Sequence[Mapping[str, Any]] = (),
    *,
    when: str = "request_build",
) -> Any:
    """Refuse a build whose declaration cannot form its set; returns the parsed declaration."""
    decl = parse(recipe_body)
    if decl is None:
        return None
    if len(decl.overlap_with) > MAX_OVERLAP_VERSIONS:
        raise AppError(
            f"At most {MAX_OVERLAP_VERSIONS} evaluation versions can be checked for overlap.",
            code="jlens_set_unformable",
            status_code=422,
            details={
                "problem": "overlap_with_too_many",
                "count": len(decl.overlap_with),
                "cap": MAX_OVERLAP_VERSIONS,
            },
        )
    if decl.set_kind != "fit_corpus":
        return decl
    refuse_sensitive_fit_corpus(session, when, inputs=inputs, bindings=bindings)
    n = decl.params.n
    if n < JLENS_FIT_MIN_ROWS:
        raise AppError(
            f"A fitting corpus needs at least {JLENS_FIT_MIN_ROWS} rows; this one declares {n}.",
            code="jlens_fit_corpus_too_small",
            status_code=422,
            details={"n": n, "floor": JLENS_FIT_MIN_ROWS},
        )
    if decl.params.max_chars < decl.params.min_chars:
        raise AppError(
            "The fitting band's maximum is below its minimum.",
            code="jlens_set_unformable",
            status_code=422,
            details={
                "problem": "band_inverted",
                "min_chars": decl.params.min_chars,
                "max_chars": decl.params.max_chars,
            },
        )
    if decl.params.band_basis is None:
        raise AppError(
            "The fitting corpus's character band has no basis: read it from miWorkbench or enter "
            "it with the measurement it comes from. Plan the corpus first.",
            code="jlens_band_unmeasured",
            status_code=422,
            details={
                "model_id": decl.model_id,
                "next": {
                    "tool": "dataworks_plan_fit_corpus",
                    "args": {"model_id": decl.model_id},
                    "why": "the plan reads the band from miWorkbench or takes the operator's entry",
                },
            },
        )
    return decl
