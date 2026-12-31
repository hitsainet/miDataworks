"""Model families for judge independence (027 FR-027.6; ENH-018 BR-401, F03; FTID §6).

A judge may not grade text written by a model of its own family. Steering, revision, size,
quantisation and chat tuning do not make the same weights a different model, so the family key
strips them: ``meta-llama/Llama-3.1-8B-Instruct``, ``bartowski/Llama-3.1-8B-Instruct-GGUF`` and
``meta-llama/Llama-3.1-70B-Instruct`` all give ``llama-3.1``; ``Qwen/Qwen2.5-7B-Instruct`` gives
``qwen2.5``.

**Aliases (TD-027-1, operator decision 2026-12-18).** The operator may say that one key is another
family (``my-finetune`` -> ``llama-3.1``) on the Settings screen or through an approved MCP request.
This module stays pure: every function takes ``aliases`` (a key -> family mapping, ``None`` for
none), and the callers pass the table loaded from ``dw_model_family_aliases`` by
``services/generation/family_aliases.load`` at the moment they decide, so the API and the workers
read one table and no module-level state can drift between processes. An alias applies once to
the stripped key (never chained) and to a distilled model's teacher and student keys alike.

Review 027 F2 widened the key to the other common id forms of one model: an Ollama ``:tag``
(``qwen2.5:7b-instruct-q4_K_M``), a release date (``gpt-4o-2024-08-06``, ``-20241022``),
``-latest``, a ``-vN(.N)`` revision, a context length (``-4k``, ``-128k``), a mixture-of-experts
active size (``-a3b``) and a size word (``mini``, ``small`` ...). A name written without its
separator gets one (``llama3.1`` -> ``llama-3.1``, ``gemma2`` -> ``gemma-2``), except Qwen, whose
own spelling is ``qwen2.5``. The version stays: ``llama-3.1`` and ``llama-3.2``, ``qwen2.5`` and
``qwen3``, ``gpt-4o`` and ``gpt-4.1`` are different families.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

Aliases = Mapping[str, str] | None

QUANT_SUFFIXES: tuple[str, ...] = (
    "gguf",
    "awq",
    "gptq",
    "exl2",
    "mlx",
    "fp8",
    "fp16",
    "bf16",
    "int4",
    "int8",
    "bnb-4bit",
    "4bit",
    "8bit",
)
#: A superset of ``services/jlens/independence.JLENS_CHAT_SUFFIXES``.
CHAT_SUFFIXES: tuple[str, ...] = ("instruct", "it", "chat", "base", "hf")
SIZE = re.compile(r"[-_](\d+(\.\d+)?|\d+x\d+)[bm]$")
#: Size words, release tags and revisions that name a variant of one family (review 027 F2).
VARIANT_SUFFIXES: tuple[str, ...] = ("latest", "mini", "small", "medium", "large", "nano", "tiny")
_VARIANT = re.compile(
    r"v\d+(\.\d+)*"  # revision: v0.3
    r"|\d+k"  # context length: 4k, 128k
    r"|a\d+(\.\d+)?b"  # mixture-of-experts active size: a3b
    r"|\d{8}"  # release date: 20241022
    r"|2\d(0[1-9]|1[0-2])"  # release month, YYMM: 2501 (round 2, F-A)
)
#: Round 2 decisions (F-A): a size word is part of a Mistral model's name (``mistral-small`` and
#: ``mistral-large`` are different models), and DeepSeek's ``-vN`` is a generation, not a revision.
SIZE_WORD_FAMILIES: tuple[str, ...] = ("mistral",)
VERSIONED_V_FAMILIES: tuple[str, ...] = ("deepseek",)
_SIZE_WORDS = frozenset(VARIANT_SUFFIXES) - {"latest"}
_NO_V = re.compile(r"\d+k|a\d+(\.\d+)?b|\d{8}|2\d(0[1-9]|1[0-2])")
#: ``anthropic.``, ``us.anthropic.``, ``meta.``: Bedrock's region and vendor prefixes.
_DOT_PREFIX = re.compile(r"^(?:[a-z][a-z0-9]*\.)+(?=[a-z])")
#: ``3-5`` -> ``3.5`` (``claude-3-5-sonnet`` and OpenRouter's ``claude-3.5-sonnet``; Bedrock's
#: ``llama3-1``): one spelling of a version.
_DASHED_VERSION = re.compile(r"(?<=\d)-(\d)(?=$|-)")
_DISTILL = "-distill-"
_DASHED_DATE = re.compile(r"[-_.]\d{4}-\d{2}-\d{2}$")
_JOINED_VERSION = re.compile(r"^([a-z]+)(\d)")
#: Families whose own spelling joins name and version (``qwen2.5``); every other gets a ``-``.
JOINED_FAMILIES: tuple[str, ...] = ("qwen",)

_SEPARATORS = "-_."
_GGUF_QUANT = re.compile(r"q\d(_k(_[sml])?)?(_\d)?")


def _strip_token(key: str, tokens: tuple[str, ...], pattern: re.Pattern[str] | None = None) -> str:
    """``key`` without one trailing separator-delimited token from ``tokens`` (or ``pattern``)."""
    for token in tokens:
        if len(key) > len(token) and key.endswith(token) and key[-len(token) - 1] in _SEPARATORS:
            return key[: -len(token) - 1]
    if pattern is not None:
        for i in range(len(key) - 1, 0, -1):
            if key[i - 1] in _SEPARATORS and pattern.fullmatch(key[i:]):
                return key[: i - 1]
    return key


def _key(segment: str, aliases: Aliases = None) -> str:
    key = _DOT_PREFIX.sub("", segment)
    while True:
        before = key
        key = _DASHED_DATE.sub("", key)
        key = _strip_token(key, QUANT_SUFFIXES, _GGUF_QUANT)
        key = _strip_token(key, CHAT_SUFFIXES)
        words = VARIANT_SUFFIXES
        if key.startswith(SIZE_WORD_FAMILIES):
            words = tuple(w for w in VARIANT_SUFFIXES if w not in _SIZE_WORDS)
        key = _strip_token(key, words, _NO_V if key.startswith(VERSIONED_V_FAMILIES) else _VARIANT)
        key = SIZE.sub("", key)
        if key == before or not key:
            break
    key = key or segment
    key = _canonical_join(_DASHED_VERSION.sub(r".\1", key))
    return aliases.get(key, key) if aliases else key


def _segment(model_id: str) -> str:
    return str(model_id).strip().lower().rsplit("/", 1)[-1].split(":", 1)[0]


def _parts(model_id: str, aliases: Aliases = None) -> tuple[str, str | None]:
    """The model's own key and, for a distilled model (``DeepSeek-R1-Distill-Qwen-7B``), its
    student's base family (``qwen``)."""
    segment = _segment(model_id)
    if _DISTILL in segment:
        teacher, student = segment.split(_DISTILL, 1)
        return _key(teacher, aliases), _key(student, aliases)
    return _key(segment, aliases), None


def family_key(model_id: str, aliases: Aliases = None) -> str:
    return _parts(model_id, aliases)[0]


def family_keys(model_id: str, aliases: Aliases = None) -> set[str]:
    """Every family a model belongs to: a distilled model is both its teacher's and its
    student's (round 2, F-A)."""
    own, student = _parts(model_id, aliases)
    return {own} if student is None else {own, student}


def _canonical_join(key: str) -> str:
    """``llama3.1`` -> ``llama-3.1``; ``qwen-2.5`` -> ``qwen2.5`` (each family's own spelling)."""
    for name in JOINED_FAMILIES:
        if key.startswith(name + "-") and key[len(name) + 1 : len(name) + 2].isdigit():
            return name + key[len(name) + 1 :]
    match = _JOINED_VERSION.match(key)
    if match and match.group(1) not in JOINED_FAMILIES:
        return f"{match.group(1)}-{key[len(match.group(1)):]}"
    return key


def _keys_match(x: str, y: str) -> bool:
    if x == y:
        return True
    short, long = sorted((x, y), key=len)
    return bool(short) and (long.endswith("-" + short) or long.endswith("." + short))


def _student_match(student: str, other: str) -> bool:
    """A distilled model's student family is named without its version (``qwen``): it matches
    every version of that family (``qwen2.5``, ``llama-3.1``)."""
    if other == student or other.startswith(student + "-"):
        return True
    return other.startswith(student) and other[len(student) : len(student) + 1].isdigit()


def same_family(a: str, b: str, aliases: Aliases = None) -> bool:
    """Equal keys, or the longer ends with ``-`` or ``.`` + the shorter (a publisher prefix,
    ``meta-llama-3.1`` and ``llama-3.1``; the rule of ``services/jlens/independence``); a
    distilled model matches its teacher's family and every version of its student's. ``aliases``:
    the operator's alias table (see the module docstring)."""
    (x, xs), (y, ys) = _parts(a, aliases), _parts(b, aliases)
    if _keys_match(x, y):
        return True
    return (xs is not None and _student_match(xs, y)) or (ys is not None and _student_match(ys, x))
