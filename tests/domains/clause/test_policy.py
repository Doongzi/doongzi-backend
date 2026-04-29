import pytest

from app.domains.clause.exceptions import ClauseInvalidInputException
from app.domains.clause.policy import (
    MAX_CLAUSE_COUNT,
    MAX_CLAUSE_TEXT_LENGTH,
    normalize_clause_analysis_targets,
    normalize_clause_texts,
)


def test_normalize_clause_texts_trims_drops_empty_and_dedupes():
    clauses = ["  A  ", "", "A", " B "]

    assert normalize_clause_texts(clauses) == ["A", "B"]


def test_normalize_clause_texts_allows_empty_for_storage():
    assert normalize_clause_texts(["", "   "], allow_empty=True) == []


def test_normalize_clause_texts_rejects_empty_for_analysis():
    with pytest.raises(ClauseInvalidInputException):
        normalize_clause_texts(["", "   "])


def test_normalize_clause_texts_rejects_too_many_clauses():
    clauses = [f"clause-{idx}" for idx in range(MAX_CLAUSE_COUNT + 1)]

    with pytest.raises(ClauseInvalidInputException):
        normalize_clause_texts(clauses)


def test_normalize_clause_texts_rejects_too_long_clause():
    clauses = ["x" * (MAX_CLAUSE_TEXT_LENGTH + 1)]

    with pytest.raises(ClauseInvalidInputException):
        normalize_clause_texts(clauses)


def test_normalize_clause_analysis_targets_allows_saved_subset():
    clauses = ["  B  ", "B"]
    saved_clauses = [" A ", "B", ""]

    assert normalize_clause_analysis_targets(clauses, saved_clauses) == (
        ["B"],
        ["A", "B"],
    )


def test_normalize_clause_analysis_targets_rejects_unsaved_clause():
    with pytest.raises(ClauseInvalidInputException):
        normalize_clause_analysis_targets(["B"], ["A"])
