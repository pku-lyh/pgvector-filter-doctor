import pytest

from pgv_doctor.classifier import classify, classify_signals


@pytest.mark.parametrize(("overrides", "expected"), [
    (dict(candidates=4, user_rows=1), "CANDIDATE_INSUFFICIENT"),
    (dict(user_rows=0, iterative_rows=10, iterative_hnsw=True), "ANN_BUDGET_EXHAUSTED"),
    (dict(policy_missed=8, original_recall=1), "FILTER_SEMANTICS_MISMATCH"),
    (dict(user_rows=2, iterative_rows=10, iterative_hnsw=False), "UNCLASSIFIED"),
    (dict(user_rows=2, iterative_rows=10, iterative_hnsw=True, hnsw=False), "UNCLASSIFIED"),
    (dict(user_rows=2, iterative_rows=9, iterative_hnsw=True), "UNCLASSIFIED"),
    (dict(policy_missed=8, original_recall=.9), "UNCLASSIFIED"),
    ({}, "UNCLASSIFIED"),
])
def test_classify(overrides, expected):
    inputs = dict(candidates=500, k=10, user_rows=10, hnsw=True)
    assert classify(**(inputs | overrides)) == expected


def test_predicate_and_approximation_can_both_lose_neighbors():
    signals = classify_signals(candidates=32, k=10, user_rows=10, hnsw=True,
                               original_recall=1.0, policy_missed=8, repaired_policy_recall=.8)
    assert signals == dict(primary_diagnosis="FILTER_SEMANTICS_MISMATCH",
                           candidate_insufficient=False, semantics_mismatch=True,
                           ann_recall_loss=True, iterative_recovered=False)


def test_candidate_shortfall_can_coexist_with_semantics_and_iteration():
    signals = classify_signals(candidates=4, k=10, user_rows=1, hnsw=True,
                               original_recall=.25, policy_missed=2, iterative_rows=4,
                               iterative_hnsw=True, iterative_recall=1.0)
    assert signals == dict(primary_diagnosis="FILTER_SEMANTICS_MISMATCH",
                           candidate_insufficient=True, semantics_mismatch=True,
                           ann_recall_loss=True, iterative_recovered=True)


def test_filling_k_without_recovering_exact_neighbors_does_not_count_as_recovered():
    signals = classify_signals(candidates=500, k=10, user_rows=1, hnsw=True,
                               original_recall=.1, iterative_rows=10,
                               iterative_hnsw=True, iterative_recall=.9)
    assert signals["ann_recall_loss"]
    assert not signals["iterative_recovered"]
    assert signals["primary_diagnosis"] == "UNCLASSIFIED"
