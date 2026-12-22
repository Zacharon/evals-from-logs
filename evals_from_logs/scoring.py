"""Scoring against hidden ground truth. Only the evaluation imports this module.

The mining pipeline never imports it, and a test enforces that. Everything here
applies only to the synthetic set, since real logs have no ground truth.
"""

from __future__ import annotations

import json
import random
from collections import Counter
from pathlib import Path

import numpy as np
from sklearn.metrics import (
    adjusted_mutual_info_score,
    adjusted_rand_score,
    homogeneity_completeness_v_measure,
)

from .cluster import PromptVectorizer, blended_distances, labels_for_k
from .text import content_terms, normalize, stem

MAP_MIN_SIMILARITY = 0.20


def load_truth(path: Path | str) -> dict[str, dict]:
    rows = (json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip())
    return {row["id"]: row for row in rows}


def _labels(cluster_artifact: dict) -> dict[str, str]:
    return {rid: c["cluster_id"] for c in cluster_artifact["clusters"] for rid in c["record_ids"]}


def cluster_scores(cluster_artifact: dict, truth: dict[str, dict]) -> dict:
    """Agreement between clusters and true intents, over all records."""
    predicted = _labels(cluster_artifact)
    ids = sorted(predicted)
    y_true = [truth[i]["intent"] for i in ids]
    y_pred = [predicted[i] for i in ids]
    h, c, v = homogeneity_completeness_v_measure(y_true, y_pred)
    return {
        "records": len(ids),
        "true_intents": len(set(y_true)),
        "chosen_k": cluster_artifact["selection"]["chosen_k"],
        "ari": round(adjusted_rand_score(y_true, y_pred), 4),
        "ami": round(adjusted_mutual_info_score(y_true, y_pred), 4),
        "homogeneity": round(h, 4),
        "completeness": round(c, 4),
        "v_measure": round(v, 4),
    }


def best_possible_k(scrubbed: dict, dedupe_artifact: dict, response_weight: float, truth: dict[str, dict]) -> dict:
    """The k a cheating selector would pick by reading labels. Shown for comparison,
    never used by the pipeline."""
    distances = blended_distances(scrubbed, dedupe_artifact, response_weight)
    groups = dedupe_artifact["groups"]
    y_true = [truth[m]["intent"] for g in groups for m in g["member_ids"]]
    best = {"k": 0, "ari": -1.0}
    for k in range(2, len(groups)):
        labels = labels_for_k(distances, k)
        y_pred = [int(labels[i]) for i, g in enumerate(groups) for _ in g["member_ids"]]
        score = adjusted_rand_score(y_true, y_pred)
        if score > best["ari"]:
            best = {"k": k, "ari": round(score, 4)}
    return best


def shuffled_control(cluster_artifact: dict, truth: dict[str, dict], runs: int = 200, seed: int = 7) -> dict:
    """Negative control: shuffle the cluster labels and score again."""
    predicted = _labels(cluster_artifact)
    ids = sorted(predicted)
    y_true = [truth[i]["intent"] for i in ids]
    labels = [predicted[i] for i in ids]
    rng = random.Random(seed)
    aris, amis, homs = [], [], []
    for _ in range(runs):
        rng.shuffle(labels)
        aris.append(adjusted_rand_score(y_true, labels))
        amis.append(adjusted_mutual_info_score(y_true, labels))
        homs.append(homogeneity_completeness_v_measure(y_true, labels)[0])
    return {
        "runs": runs,
        "ari_mean": round(float(np.mean(aris)), 4),
        "ari_max_abs": round(float(np.max(np.abs(aris))), 4),
        "ami_mean": round(float(np.mean(amis)), 4),
        "homogeneity_mean": round(float(np.mean(homs)), 4),
    }


def dedupe_scores(dedupe_artifact: dict, truth: dict[str, dict]) -> dict:
    """Did planted duplicates land with their source, and did any group mix intents?"""
    group_of = {m: i for i, g in enumerate(dedupe_artifact["groups"]) for m in g["member_ids"]}
    planted = {"exact": [0, 0], "near": [0, 0]}
    missed = missed_with_pii = 0
    for row in truth.values():
        kind = row["dup_kind"]
        if kind and row["id"] in group_of and row["dup_of"] in group_of:
            planted[kind][1] += 1
            found = group_of[row["id"]] == group_of[row["dup_of"]]
            planted[kind][0] += found
            if not found:
                missed += 1
                missed_with_pii += bool(row.get("planted_pii") or truth[row["dup_of"]].get("planted_pii"))
    multi = [g for g in dedupe_artifact["groups"] if len(g["member_ids"]) > 1]
    mixed = sum(1 for g in multi if len({truth[m]["intent"] for m in g["member_ids"]}) > 1)
    return {
        "exact_found": planted["exact"][0], "exact_planted": planted["exact"][1],
        "near_found": planted["near"][0], "near_planted": planted["near"][1],
        "missed": missed,
        "missed_with_pii_on_either_side": missed_with_pii,
        "multi_member_groups": len(multi),
        "groups_mixing_intents": mixed,
    }


def pii_scores(scrub_artifact: dict, truth: dict[str, dict]) -> dict:
    """Recall on planted fake PII, per kind, and how often the scrubber fired without cause."""
    by_id = {r["id"]: r for r in scrub_artifact["records"]}
    kinds: dict[str, list[int]] = {}
    for row in truth.values():
        planted = row.get("planted_pii")
        if not planted or row["id"] not in by_id:
            continue
        record = by_id[row["id"]]
        leaked = planted["value"] in record["prompt"] or planted["value"] in record["response"]
        tally = kinds.setdefault(planted["kind"], [0, 0])
        tally[1] += 1
        tally[0] += not leaked
    removed = sum(v[0] for v in kinds.values())
    planted_total = sum(v[1] for v in kinds.values())
    false_fires = sum(
        1 for row in truth.values()
        if not row.get("planted_pii") and row["id"] in by_id and "[" in by_id[row["id"]]["prompt"]
    )
    return {
        "planted": planted_total,
        "removed": removed,
        "recall": round(removed / planted_total, 4) if planted_total else None,
        "by_kind": {k: {"removed": v[0], "planted": v[1]} for k, v in sorted(kinds.items())},
        "records_without_pii_changed_in_prompt": false_fires,
    }


def response_flag_scores(rubric_artifact: dict, truth: dict[str, dict]) -> dict:
    """Precision and recall of the 'distrust this response' heuristics."""
    flagged = {
        item["record_id"]
        for c in rubric_artifact["clusters"]
        for item in c["rubric"]["evidence"]["excluded_responses"]
    }
    bad = {i for i, row in truth.items() if row["bad_response"]}
    hit = flagged & bad
    by_kind: dict[str, list[int]] = {}
    for i in bad:
        tally = by_kind.setdefault(truth[i]["bad_kind"], [0, 0])
        tally[1] += 1
        tally[0] += i in flagged
    return {
        "bad_responses": len(bad),
        "flagged": len(flagged),
        "true_positives": len(hit),
        "precision": round(len(hit) / len(flagged), 4) if flagged else None,
        "recall": round(len(hit) / len(bad), 4) if bad else None,
        "recall_by_kind": {k: {"flagged": v[0], "total": v[1]} for k, v in sorted(by_kind.items())},
    }


def _terms_only_in_bad(terms: list[str], records: list[dict], truth: dict[str, dict]) -> list[str]:
    """Terms found in this cluster's truly bad responses and in none of its good ones."""
    good: set[str] = set()
    for record in records:
        if not truth[record["id"]]["bad_response"]:
            good.update(stem(t) for t in content_terms(record["response"]))
    return [t for t in terms if stem(t) not in good]


def rubric_poison(scrubbed: dict, cluster_artifact: dict, rubric_artifact: dict, truth: dict[str, dict]) -> dict:
    """How much of each rubric rests on bad responses only.

    Control: a naive drafter that takes the content terms of one logged response per
    cluster as truth. This is what the consensus rule is meant to prevent.
    """
    by_id = {r["id"]: r for r in scrubbed["records"]}
    rubrics = {c["cluster_id"]: c["rubric"] for c in rubric_artifact["clusters"]}
    ours_terms = ours_poisoned = naive_terms = naive_poisoned = 0
    poisoned_clusters = []
    naive_from_bad = 0
    for item in cluster_artifact["clusters"]:
        records = [by_id[r] for r in item["record_ids"]]
        terms = rubrics[item["cluster_id"]]["candidate_terms"]
        poisoned = _terms_only_in_bad(terms, records, truth)
        ours_terms += len(terms)
        ours_poisoned += len(poisoned)
        if poisoned:
            intents = Counter(truth[r["id"]]["intent"] for r in records)
            poisoned_clusters.append({
                "cluster_id": item["cluster_id"],
                "main_intent": intents.most_common(1)[0][0],
                "terms": poisoned,
            })
        first = records[0]
        naive = sorted({t for t in content_terms(first["response"])})
        naive_terms += len(naive)
        naive_poisoned += len(_terms_only_in_bad(naive, records, truth))
        naive_from_bad += truth[first["id"]]["bad_response"]
    return {
        "consensus_terms": ours_terms,
        "consensus_terms_only_in_bad_responses": ours_poisoned,
        "consensus_poison_share": round(ours_poisoned / ours_terms, 4) if ours_terms else 0.0,
        "naive_terms": naive_terms,
        "naive_terms_only_in_bad_responses": naive_poisoned,
        "naive_poison_share": round(naive_poisoned / naive_terms, 4) if naive_terms else 0.0,
        "naive_rubrics_built_on_a_bad_response": naive_from_bad,
        "clusters": len(cluster_artifact["clusters"]),
        "poisoned_clusters": poisoned_clusters,
    }


def rubric_behaviour_scores(cluster_artifact: dict, rubric_artifact: dict, truth: dict[str, dict]) -> dict:
    """Does each drafted behaviour match what a correct answer for the cluster's main
    intent would do? Only behaviour has a truth to compare against."""
    rubrics = {c["cluster_id"]: c["rubric"] for c in rubric_artifact["clusters"]}
    right = 0
    wrong = []
    for item in cluster_artifact["clusters"]:
        counts = Counter(truth[r]["intent"] for r in item["record_ids"])
        main = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        expected = next(truth[r]["expected_behaviour"] for r in item["record_ids"] if truth[r]["intent"] == main)
        drafted = rubrics[item["cluster_id"]]["required_behaviour"]
        if expected == drafted:
            right += 1
        else:
            wrong.append({"cluster_id": item["cluster_id"], "main_intent": main, "expected": expected, "drafted": drafted})
    total = len(cluster_artifact["clusters"])
    return {"rubrics": total, "matching": right, "accuracy": round(right / total, 4), "mismatches": wrong}


def test_behaviour_scores(suite: dict, truth: dict[str, dict]) -> dict:
    """Does each test require what is right for its own source prompt? Finer than the
    per-cluster score, which a mixed cluster can pass while some of its tests are wrong."""
    tests = suite["tests"]
    left = [t for t in tests if t["rubric"]["required_behaviour"] == "any"]
    set_tests = [t for t in tests if t["rubric"]["required_behaviour"] != "any"]
    right = [
        t for t in set_tests
        if t["rubric"]["required_behaviour"] == truth[t["source_record_id"]]["expected_behaviour"]
    ]
    return {"tests": len(tests), "left_for_human": len(left), "set": len(set_tests), "matching": len(right)}


def load_intent_map(path: Path | str) -> dict[str, str | None]:
    """The documented map from hand-written test ids to true intents."""
    return json.loads(Path(path).read_text(encoding="utf-8"))["map"]


class IntentMapper:
    """Mechanical test-to-intent mapping: nearest labelled log prompt by TF-IDF cosine.

    Records whose normalised prompt equals the test prompt are skipped. So a mined
    test cannot match itself, and hand-written and mined tests get the same treatment.
    Below MAP_MIN_SIMILARITY a test maps to no intent. The threshold was fixed before
    the first scored run. The report shows other thresholds too.
    """

    def __init__(self, prompts: list[str], intents: list[str]) -> None:
        self.prompts = prompts
        self.intents = intents
        self.norms = [normalize(p) for p in prompts]
        self.vectorizer = PromptVectorizer()
        self.matrix = self.vectorizer.fit_transform(prompts)

    def nearest(self, prompt: str) -> tuple[str | None, float]:
        similarities = (self.vectorizer.transform([prompt]) * self.matrix.T).toarray()[0]
        norm = normalize(prompt)
        best_i, best = None, -1.0
        for i, score in enumerate(similarities):
            if self.norms[i] != norm and score > best:
                best_i, best = i, float(score)
        if best_i is None:
            return None, 0.0
        return self.intents[best_i], round(best, 4)

    def map(self, prompt: str, threshold: float = MAP_MIN_SIMILARITY) -> str | None:
        intent, score = self.nearest(prompt)
        return intent if score >= threshold else None

    def leave_one_out_accuracy(self, threshold: float = MAP_MIN_SIMILARITY) -> float:
        """Share of log prompts the mapper labels correctly from the other prompts."""
        right = sum(self.map(p, threshold) == i for p, i in zip(self.prompts, self.intents, strict=True))
        return round(right / len(self.prompts), 4)


def coverage(tested_intents: set[str], truth_rows: list[dict]) -> dict:
    """Intent coverage and traffic-weighted coverage.

    intent_coverage: share of true intents with at least one test.
    traffic_coverage: share of log records whose true intent has at least one test.
    """
    counts = Counter(row["intent"] for row in truth_rows)
    covered = {i for i in counts if i in tested_intents}
    traffic = sum(counts[i] for i in covered)
    total = sum(counts.values())
    return {
        "intents_total": len(counts),
        "intents_covered": len(covered),
        "intent_coverage": round(len(covered) / len(counts), 4),
        "traffic_coverage": round(traffic / total, 4),
        "uncovered": sorted(set(counts) - covered),
    }
