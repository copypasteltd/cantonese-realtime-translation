"""Bounded, pure standard-library metrics for offline evaluation inputs only."""

import unicodedata


__all__ = [
    "MetricError",
    "normalize_source",
    "align_characters",
    "nearest_rank",
    "summarize_latency",
]

_MAX_TEXT_CODEPOINTS = 2_000
_MAX_VALUES = 100_000
_MAX_SAMPLE = 2**53 - 1
_MAX_CELLS = 4_000_000
_ERROR_CODES = ("metric_invalid_text", "metric_invalid_input", "metric_budget")


class MetricError(ValueError):
    """A validation failure exposing only a fixed, non-input-derived code."""

    def __init__(self, code: str = "metric_invalid_input") -> None:
        if type(code) is not str or code not in _ERROR_CODES:
            code = "metric_invalid_input"
        self.code = code
        super().__init__(code)


def normalize_source(text: str) -> str:
    """Remove all isspace codepoints, then apply NFC; preserve everything else.

    Both the original and normalized text are limited to 2,000 codepoints.
    Surrogates, format characters and non-whitespace controls are invalid.
    No punctuation, case, number, vocabulary or script conversion is applied.
    """
    if type(text) is not str or len(text) > _MAX_TEXT_CODEPOINTS:
        raise MetricError("metric_invalid_text")
    try:
        text.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        raise MetricError("metric_invalid_text") from None
    for character in text:
        category = unicodedata.category(character)
        if category in ("Cs", "Cf") or (category == "Cc" and not character.isspace()):
            raise MetricError("metric_invalid_text")
    normalized = unicodedata.normalize(
        "NFC", "".join(character for character in text if not character.isspace())
    )
    if len(normalized) > _MAX_TEXT_CODEPOINTS:
        raise MetricError("metric_invalid_text")
    return normalized


def align_characters(
    reference: str, hypothesis: str, *, max_cells: int = 1_000_000
) -> dict:
    """Return codepoint Levenshtein counts, not alignment strings or accuracy.

    Ties select diagonal, then deletion, then insertion. Only two rows of
    (distance, substitutions, deletions, insertions) are retained. The work
    budget counts normalized reference units times hypothesis units; an
    empty side requires zero DP cells. CER is distance/reference units and
    can exceed one; a zero denominator yields None.
    """
    if type(max_cells) is not int or not 1 <= max_cells <= _MAX_CELLS:
        raise MetricError("metric_invalid_input")
    reference = normalize_source(reference)
    hypothesis = normalize_source(hypothesis)
    reference_units = len(reference)
    hypothesis_units = len(hypothesis)
    if reference_units * hypothesis_units > max_cells:
        raise MetricError("metric_budget")

    if not reference_units or not hypothesis_units:
        distance = reference_units + hypothesis_units
        substitutions, deletions, insertions = 0, reference_units, hypothesis_units
    else:
        previous = [(column, 0, 0, column) for column in range(hypothesis_units + 1)]
        for row, reference_character in enumerate(reference, 1):
            current = [(row, 0, row, 0)]
            for column, hypothesis_character in enumerate(hypothesis, 1):
                diagonal = previous[column - 1]
                mismatch = int(reference_character != hypothesis_character)
                best = (
                    diagonal[0] + mismatch,
                    diagonal[1] + mismatch,
                    diagonal[2],
                    diagonal[3],
                )
                deletion = previous[column]
                if deletion[0] + 1 < best[0]:
                    best = (deletion[0] + 1, deletion[1], deletion[2] + 1, deletion[3])
                insertion = current[column - 1]
                if insertion[0] + 1 < best[0]:
                    best = (insertion[0] + 1, insertion[1], insertion[2], insertion[3] + 1)
                current.append(best)
            previous = current
        distance, substitutions, deletions, insertions = previous[-1]

    return {
        "reference_units": reference_units,
        "hypothesis_units": hypothesis_units,
        "substitutions": substitutions,
        "deletions": deletions,
        "insertions": insertions,
        "distance": distance,
        "cer": distance / reference_units if reference_units else None,
    }


def _validate_values(values: list[int] | tuple[int, ...]) -> None:
    if type(values) not in (list, tuple) or len(values) > _MAX_VALUES:
        raise MetricError("metric_invalid_input")
    for value in values:
        if type(value) is not int or not 0 <= value <= _MAX_SAMPLE:
            raise MetricError("metric_invalid_input")


def nearest_rank(values: list[int] | tuple[int, ...], percentile: int) -> int | None:
    """Return a fresh-sort nearest rank for exactly p50, p95 or p99.

    At most 100,000 actual integers in [0, 2**53 - 1] are accepted; inputs
    are never mutated. An empty input has no quantile and returns None.
    """
    _validate_values(values)
    if type(percentile) is not int or percentile not in (50, 95, 99):
        raise MetricError("metric_invalid_input")
    if not values:
        return None
    ordered = sorted(values)
    index = (percentile * len(ordered) + 99) // 100 - 1
    return ordered[index]


def summarize_latency(values: list[int] | tuple[int, ...]) -> dict:
    """Summarize validated millisecond samples without reading any clock."""
    p50 = nearest_rank(values, 50)
    p95 = nearest_rank(values, 95)
    p99 = nearest_rank(values, 99)
    count = len(values)
    return {
        "count": count,
        "p50_ms": p50,
        "p95_ms": p95,
        "p99_ms": p99,
        "min_ms": min(values) if count else None,
        "max_ms": max(values) if count else None,
    }
