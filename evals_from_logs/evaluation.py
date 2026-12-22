"""Evaluate a mined suite on the synthetic set: coverage, controls and held-out check."""

from __future__ import annotations

import random
import statistics
from collections.abc import Callable

from .cluster import cluster
from .dedupe import dedupe
from .logs import LogRecord
from .models import get_model
from .pii import scrub
from .pipeline import mine
from .scoring import (
    IntentMapper,
    best_possible_k,
    cluster_scores,
    coverage,
    dedupe_scores,
    pii_scores,
    response_flag_scores,
    rubric_behaviour_scores,
    rubric_poison,
    shuffled_control,
    test_behaviour_scores,
)
from .suite import held_back_stats, live_tests, run_suite

# Fixed before the first scored run. A failed control fails the demo.
GOOD_BAD_MIN_GAP = 0.30
SHUFFLED_MAX_ABS_ARI = 0.05
MOCK_MODELS = ("mock-good", "mock-bad", "mock-echo", "mock-refuse", "mock-offtopic")
HOLDOUT_SHARE = 0.30
HOLDOUT_SEEDS = tuple(range(1, 11))
ROBUSTNESS_SEEDS = (1, 2, 3, 4, 5)
THRESHOLDS = (0.10, 0.20, 0.30, 0.40)
RANDOM_RUNS = 200


def _mapper(records: list[LogRecord], truth: dict[str, dict]) -> IntentMapper:
    scrubbed = scrub(records)["records"]
    return IntentMapper([r["prompt"] for r in scrubbed], [truth[r["id"]]["intent"] for r in scrubbed])


def _map_tests(tests: list[dict], mapper: IntentMapper, threshold: float) -> set[str]:
    return {i for i in (mapper.map(t["prompt"], threshold) for t in tests) if i is not None}


def _direct(tests: list[dict], truth: dict[str, dict]) -> set[str]:
    return {truth[t["source_record_id"]]["intent"] for t in tests}


def _budget_tests(mined_tests: list[dict], n: int) -> list[dict]:
    """The first n tests when picking medoids in traffic order, then the extra samples."""
    ordered = sorted(mined_tests, key=lambda t: (t["role"] != "medoid", -t["weight"], t["id"]))
    return ordered[:n]


def _agreement(pairs: list[tuple[str | None, str | None]]) -> float:
    return round(sum(a == b for a, b in pairs) / len(pairs), 4)


def coverage_comparison(
    records: list[LogRecord],
    truth: dict[str, dict],
    mined_suite: dict,
    baseline: dict,
    hand_map: dict[str, str | None],
) -> dict:
    """Before and after coverage, measured two ways.

    By label: a mined test takes its source record's true intent, and a hand-written
    test takes its documented intent. By mapper: both go through the same nearest
    neighbour rule. The mapper is mechanical but often wrong, and the agreement
    figures show how often.
    """
    rows = [truth[r.id] for r in records]
    mapper = _mapper(records, truth)
    mined = mined_suite["tests"]
    hand = baseline["tests"]
    budget = _budget_tests(mined, len(hand))
    mapping_rows = [
        {"test": t["id"], "prompt": t["prompt"], "mapped_intent": mapper.nearest(t["prompt"])[0],
         "similarity": mapper.nearest(t["prompt"])[1]}
        for t in hand
    ]
    hand_labels = {i for i in hand_map.values() if i is not None}
    rng = random.Random(11)
    rand_same_n: list[dict] = []
    rand_budget: list[dict] = []
    for _ in range(RANDOM_RUNS):
        rand_same_n.append(coverage({truth[r.id]["intent"] for r in rng.sample(records, min(len(mined), len(records)))}, rows))
        rand_budget.append(coverage({truth[r.id]["intent"] for r in rng.sample(records, min(len(hand), len(records)))}, rows))

    def mean_of(items: list[dict], key: str) -> float:
        return round(statistics.mean(item[key] for item in items), 4)

    sensitivity = [
        {
            "threshold": threshold,
            "handwritten_intent_coverage": coverage(_map_tests(hand, mapper, threshold), rows)["intent_coverage"],
            "mined_intent_coverage": coverage(_map_tests(mined, mapper, threshold), rows)["intent_coverage"],
        }
        for threshold in THRESHOLDS
    ]
    return {
        "mapper_leave_one_out_accuracy": mapper.leave_one_out_accuracy(),
        "mapper_agrees_with_source_label_on_mined_tests": _agreement(
            [(mapper.map(t["prompt"]), truth[t["source_record_id"]]["intent"]) for t in mined]
        ),
        "mapper_agrees_with_documented_map_on_handwritten_tests": _agreement(
            [(mapper.map(t["prompt"]), hand_map[t["id"]]) for t in hand]
        ),
        "handwritten_documented": coverage(hand_labels, rows),
        "handwritten_tests": len(hand),
        "mined_tests": len(mined),
        "handwritten": coverage(_map_tests(hand, mapper, 0.20), rows),
        "mined_mapped": coverage(_map_tests(mined, mapper, 0.20), rows),
        "mined_source_label": coverage(_direct(mined, truth), rows),
        "mined_live_tests": len(live_tests(mined_suite)),
        "mined_live_source_label": coverage(_direct(live_tests(mined_suite), truth), rows),
        "mined_equal_budget_mapped": coverage(_map_tests(budget, mapper, 0.20), rows),
        "mined_equal_budget_source_label": coverage(_direct(budget, truth), rows),
        "random_logs_equal_to_mined_size": {
            "intent_coverage_mean": mean_of(rand_same_n, "intent_coverage"),
            "traffic_coverage_mean": mean_of(rand_same_n, "traffic_coverage"),
            "runs": RANDOM_RUNS,
        },
        "random_logs_equal_to_handwritten_size": {
            "intent_coverage_mean": mean_of(rand_budget, "intent_coverage"),
            "traffic_coverage_mean": mean_of(rand_budget, "traffic_coverage"),
            "runs": RANDOM_RUNS,
        },
        "threshold_sensitivity": sensitivity,
        "handwritten_mapping": mapping_rows,
    }


def split_by_duplicate_group(records: list[LogRecord], seed: int, held_share: float = HOLDOUT_SHARE) -> tuple[list[LogRecord], list[LogRecord]]:
    """Split so that no duplicate group straddles train and held-out."""
    by_id = {r.id: r for r in records}
    groups = [g["member_ids"] for g in dedupe(records)["groups"]]
    random.Random(seed).shuffle(groups)
    target = round(len(records) * (1 - held_share))
    train: list[LogRecord] = []
    held: list[LogRecord] = []
    for members in groups:
        (train if len(train) < target else held).extend(by_id[m] for m in members)
    return train, held


def holdout_one(
    records: list[LogRecord], truth: dict[str, dict], baseline: dict, hand_map: dict[str, str | None], seed: int
) -> dict:
    train, held = split_by_duplicate_group(records, seed)
    suite = mine(train, name=f"holdout-{seed}")["suite"]
    held_rows = [truth[r.id] for r in held]
    mapper = _mapper(train, truth)
    return {
        "seed": seed,
        "train_records": len(train),
        "held_records": len(held),
        "mined_tests": len(suite["tests"]),
        "mined": coverage(_direct(suite["tests"], truth), held_rows),
        "handwritten": coverage({i for i in hand_map.values() if i is not None}, held_rows),
        "handwritten_mapper": coverage(_map_tests(baseline["tests"], mapper, 0.20), held_rows),
    }


def holdout_summary(
    records: list[LogRecord], truth: dict[str, dict], baseline: dict, hand_map: dict[str, str | None]
) -> dict:
    runs = [holdout_one(records, truth, baseline, hand_map, seed) for seed in HOLDOUT_SEEDS]

    def stat(side: str, key: str) -> dict:
        values = [run[side][key] for run in runs]
        return {"mean": round(statistics.mean(values), 4), "min": min(values), "max": max(values)}

    return {
        "train_share": 1 - HOLDOUT_SHARE,
        "splits": len(runs),
        "note": "Split by duplicate group. Mined tests take their source record's label, hand-written tests their documented label.",
        "first_split": runs[0],
        "mined_intent_coverage": stat("mined", "intent_coverage"),
        "mined_traffic_coverage": stat("mined", "traffic_coverage"),
        "handwritten_intent_coverage": stat("handwritten", "intent_coverage"),
        "handwritten_traffic_coverage": stat("handwritten", "traffic_coverage"),
    }


def run_models(suite: dict) -> dict[str, dict]:
    return {name: run_suite(suite, get_model(name)) for name in MOCK_MODELS}


def _strip_results(run: dict) -> dict:
    return {k: v for k, v in run.items() if k != "results"}


def evaluate_synthetic(
    records: list[LogRecord],
    truth: dict[str, dict],
    artifacts: dict,
    baseline: dict,
    mined_runs: dict[str, dict],
    baseline_runs: dict[str, dict],
    hand_map: dict[str, str | None],
    generate: Callable[[int], tuple[list[dict], list[dict]]],
) -> dict:
    """Everything the synthetic report states, as one dictionary."""
    scrub_a = artifacts["scrub"]
    dedupe_a = artifacts["dedupe"]
    cluster_a = artifacts["cluster"]
    rubric_a = artifacts["rubrics"]
    suite = artifacts["suite"]
    prompt_only = cluster(scrub_a, dedupe_a, response_weight=0.0)
    shuffle = shuffled_control(cluster_a, truth)
    good = mined_runs["mock-good"]["pass_rate"]
    bad = mined_runs["mock-bad"]["pass_rate"]
    thin = [t for t in suite["tests"] if not t["rubric"]["must_mention"]["terms"] and t["rubric"]["required_behaviour"] != "refuse"]

    robustness = []
    for seed in ROBUSTNESS_SEEDS:
        logs, truth_rows = generate(seed)
        recs = [LogRecord(x["id"], x["prompt"], x["response"], x["ts"], x["source"]) for x in logs]
        seed_truth = {row["id"]: row for row in truth_rows}
        mined = mine(recs)
        comparison = coverage_comparison(recs, seed_truth, mined["suite"], baseline, hand_map)
        scores = cluster_scores(mined["cluster"], seed_truth)
        robustness.append({
            "generator_seed": seed,
            "chosen_k": scores["chosen_k"],
            "ari": scores["ari"],
            "handwritten_documented": comparison["handwritten_documented"]["intent_coverage"],
            "mined_source_label": comparison["mined_source_label"]["intent_coverage"],
            "handwritten_mapper": comparison["handwritten"]["intent_coverage"],
            "mined_mapper": comparison["mined_mapped"]["intent_coverage"],
            "mock_good_pass_rate": run_suite(mined["suite"], get_model("mock-good"))["pass_rate"],
            "mock_bad_pass_rate": run_suite(mined["suite"], get_model("mock-bad"))["pass_rate"],
        })

    return {
        "data": "SYNTHETIC",
        "records": len(records),
        "dedupe": {**dedupe_a["stats"], **dedupe_scores(dedupe_a, truth)},
        "pii": {**scrub_a["stats"], **pii_scores(scrub_a, truth)},
        "clustering": cluster_scores(cluster_a, truth),
        "clustering_prompt_only": cluster_scores(prompt_only, truth),
        "clustering_best_k_by_cheating": best_possible_k(scrub_a, dedupe_a, cluster_a["response_weight"], truth),
        "rubrics": {
            **rubric_a["stats"],
            "tests": len(suite["tests"]),
            "tests_without_content_terms": len(thin),
            **held_back_stats(suite),
        },
        "bad_response_flags": response_flag_scores(rubric_a, truth),
        "rubric_poison": rubric_poison(scrub_a, cluster_a, rubric_a, truth),
        "rubric_behaviour": rubric_behaviour_scores(cluster_a, rubric_a, truth),
        "test_behaviour": test_behaviour_scores(suite, truth),
        "coverage": coverage_comparison(records, truth, suite, baseline, hand_map),
        "holdout": holdout_summary(records, truth, baseline, hand_map),
        "models_on_mined_suite": {k: _strip_results(v) for k, v in mined_runs.items()},
        "models_on_handwritten_suite": {k: _strip_results(v) for k, v in baseline_runs.items()},
        "negative_controls": {
            "bad_model": {
                "good_pass_rate": good,
                "bad_pass_rate": bad,
                "gap": round(good - bad, 4),
                "required_gap": GOOD_BAD_MIN_GAP,
                "passed": good - bad >= GOOD_BAD_MIN_GAP,
            },
            "shuffled_labels": {
                **shuffle,
                "required_max_abs_ari": SHUFFLED_MAX_ABS_ARI,
                "passed": abs(shuffle["ari_mean"]) <= SHUFFLED_MAX_ABS_ARI,
            },
        },
        "generator_seed_robustness": robustness,
    }


def summarize_other_logs(artifacts: dict, runs: dict[str, dict], pii_scan: dict) -> dict:
    """What can be said about logs with no ground truth: only structure."""
    return {
        "data": "scripted demos of sibling repositories; contains no real usage",
        "records": artifacts["dedupe"]["input_records"],
        "pii_shaped_strings_found_before_scrub": pii_scan,
        "dedupe": artifacts["dedupe"]["stats"],
        "clusters": artifacts["cluster"]["stats"],
        "chosen_k": artifacts["cluster"]["selection"]["chosen_k"],
        "rubrics": artifacts["rubrics"]["stats"],
        "tests": len(artifacts["suite"]["tests"]),
        **held_back_stats(artifacts["suite"]),
        "models": {k: _strip_results(v) for k, v in runs.items()},
        "caveat": "Too small to conclude anything, no ground truth, and the mock models know nothing about these products, so their scores are meaningless here.",
    }
