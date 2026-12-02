"""Classify only diagnoses supported by the collected probes."""


def classify(*, candidates, k, user_rows, hnsw, iterative_rows=0, iterative_hnsw=False,
             original_recall=None, policy_missed=0):
    if policy_missed and user_rows == k and original_recall == 1.0:
        return "FILTER_SEMANTICS_MISMATCH"
    if candidates < k:
        return "CANDIDATE_INSUFFICIENT"
    if hnsw and iterative_hnsw and user_rows < k and iterative_rows >= k:
        return "ANN_BUDGET_EXHAUSTED"
    return "UNCLASSIFIED"


def classify_signals(*, candidates, k, user_rows, hnsw, iterative_rows=0,
                     iterative_hnsw=False, original_recall=None, policy_missed=0,
                     iterative_recall=None, repaired_policy_recall=None):
    """Keep SQL semantics and approximate retrieval evidence independently visible."""
    candidate_insufficient = candidates < k
    semantics_mismatch = policy_missed > 0
    ann_recall_loss = hnsw and any(
        recall is not None and recall < 1.0
        for recall in (original_recall, repaired_policy_recall)
    )
    achievable = min(candidates, k)
    iteration_improved = (
        original_recall < 1.0 and iterative_recall == 1.0
        if original_recall is not None and iterative_recall is not None
        else user_rows < achievable
    )
    iterative_recovered = bool(
        hnsw and iterative_hnsw and achievable > 0
        and iterative_rows >= achievable and iteration_improved
    )
    if semantics_mismatch:
        primary = "FILTER_SEMANTICS_MISMATCH"
    elif candidate_insufficient:
        primary = "CANDIDATE_INSUFFICIENT"
    elif iterative_recovered:
        primary = "ANN_BUDGET_EXHAUSTED"
    else:
        primary = "UNCLASSIFIED"
    return dict(primary_diagnosis=primary, candidate_insufficient=candidate_insufficient,
                semantics_mismatch=semantics_mismatch, ann_recall_loss=ann_recall_loss,
                iterative_recovered=iterative_recovered)
