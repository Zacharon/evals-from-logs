"""Render results as text. The text and --json views come from the same dictionaries."""

from __future__ import annotations

NUMBERS_START = "<!-- numbers:start (written by demo.py, do not edit by hand) -->"
NUMBERS_END = "<!-- numbers:end -->"


def pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def points(value: float) -> str:
    return f"{value * 100:+.1f} points"


def p_text(p: float) -> str:
    return "p under 0.0001" if p < 0.0001 else f"p = {p:.4f}".rstrip("0").rstrip(".")


def _usage_rows(baseline: dict, current: dict) -> list[tuple[str, str, str]]:
    """Latency and tokens side by side, for the numbers either run recorded."""
    def cell(usage: dict, key: str, stat: str, unit: str) -> str:
        if key not in usage:
            return "not recorded"
        value = usage[key][stat]
        return f"{value / 1000:.1f} s" if unit == "s" else f"{value:,.0f}"

    rows = []
    for label, key, stat, unit in (
        ("Latency per reply, median", "latency_ms", "p50", "s"), ("Latency per reply, 95th percentile", "latency_ms", "p95", "s"),
        ("Output tokens per reply, median", "output_tokens", "p50", ""), ("Output tokens, total", "output_tokens", "total", ""),
        ("Prompt tokens, total", "prompt_tokens", "total", ""),
    ):
        if key in baseline["usage"] or key in current["usage"]:
            rows.append((label, cell(baseline["usage"], key, stat, unit), cell(current["usage"], key, stat, unit)))
    return rows


def _gate_facts(result: dict) -> list[str]:
    low, high = result["difference_95"]
    must = result["must_pass"]
    facts = [
        f"Change in pass rate: {points(result['difference'])} (95% interval {points(low)} to {points(high)}, exact McNemar {p_text(result['p_value'])})",
        f"Newly failing {len(result['newly_failing'])}, newly passing {len(result['newly_passing'])}, "
        f"unchanged {result['unchanged']['passing'] + result['unchanged']['failing']} "
        f"({result['unchanged']['passing']} passing, {result['unchanged']['failing']} failing)",
    ]
    if must["tests"]:
        facts.append(f"Must-pass tests: {must['tests']}, newly failing {len(must['newly_failing'])}, failing in both runs {len(must['failing_in_both'])}")
    if result["settings_changed"]:
        facts.append("Settings that differ: " + ", ".join(result["settings_changed"]))
    return facts


def render_gate(result: dict, max_rows: int = 20) -> str:
    base, now = result["baseline"], result["current"]
    lines = [
        f"Gate {'PASS' if result['ok'] else 'BLOCKED'}: {result['verdict']}",
        f"  why: {result['reason']}",
        *(f"  blocked because {reason}" for reason in result["blocked_by"]),
        f"  baseline {base['model']}: {base['passed']} of {base['tests']} ({pct(base['pass_rate'])})",
        f"  current  {now['model']}: {now['passed']} of {now['tests']} ({pct(now['pass_rate'])})",
        *(f"  {fact}" for fact in _gate_facts(result)),
        *(f"  {label}: {old} -> {new}" for label, old, new in _usage_rows(base, now)),
    ]
    for title, items in (
        ("newly failing", [f"{row['id']} ({', '.join(row['failed_checks'])})" for row in result["newly_failing"]]),
        ("newly passing", result["newly_passing"]),
    ):
        if items:
            more = f", and {len(items) - max_rows} more (see --json)" if len(items) > max_rows else ""
            lines.append(f"  {title}: {', '.join(items[:max_rows])}{more}")
    return "\n".join(lines)


def gate_markdown(result: dict, max_rows: int = 20) -> str:
    """A short section for a CI job summary."""
    base, now = result["baseline"], result["current"]
    lines = [
        f"## Eval gate: {'PASS' if result['ok'] else 'BLOCKED'}, {result['verdict']}",
        "",
        f"{result['reason'].capitalize()}." + "".join(f" **Blocked because {reason}.**" for reason in result["blocked_by"]),
        "",
        f"| | Baseline: {_cell(base['model'])} | Current: {_cell(now['model'])} |",
        "|---|---|---|",
        f"| Tests passed | {base['passed']} of {base['tests']} ({pct(base['pass_rate'])}) | {now['passed']} of {now['tests']} ({pct(now['pass_rate'])}) |",
        *(f"| {label} | {old} | {new} |" for label, old, new in _usage_rows(base, now)),
        "",
        *(f"- {fact}" for fact in _gate_facts(result)),
        "",
    ]
    if result["newly_failing"]:
        lines += ["| Newly failing | Failed checks |", "|---|---|"]
        lines += [f"| {_cell(row['id'])} | {', '.join(row['failed_checks'])} |" for row in result["newly_failing"][:max_rows]]
        if len(result["newly_failing"]) > max_rows:
            lines.append(f"| and {len(result['newly_failing']) - max_rows} more | |")
        lines.append("")
    return "\n".join(lines) + "\n"


def _cell(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def render_review(result: dict) -> str:
    """Show the saved decision and the revision needed for the next edit."""
    return "\n".join([
        f"Recorded {result['decision']} for test {result['id']}",
        *([f"Saved, but still held back and not counted: the new rubric {'; '.join(result['held_back'])}. "
           "Edit it again, or accept the test to count it as it is."] if result.get("held_back") else []),
        *(["The suite does not hold the logged replies that an earlier rubric of this test was tried on, "
           "so the new rubric was not tried on the logged replies to other prompts. It may pass some of them."] if result.get("not_tried_on_other_prompts") else []),
        *([f"It counts from now on, although it {'; '.join(result['accepted_although'])}. Every run that includes it will say so."] if result.get("accepted_although") else []),
        f"Suite SHA256: {result['revision']}",
        "Reviewer labels are local and unauthenticated; this does not establish human grading.",
    ])


def render_sessions(result: dict, max_unknown: int = 5) -> str:
    stats = result["stats"]
    kinds, commands = stats["candidates"], stats["commands"]
    lines = [
        f"Read {stats['lines']} lines in {sum(stats['files'].values())} session files ({', '.join(f'{n} {kind}' for kind, n in stats['files'].items())})",
        f"  requests written:      {stats['requests']} ({stats['requests_without_reply']} with no final reply)",
        f"  commands:              {commands['passed']} passed, {commands['failed']} failed, {commands['no_exit_code']} with no exit code",
        f"  failures to check:     {kinds['command_failed']} commands failed once, {kinds['repeated_failure']} failed repeatedly, "
        f"{kinds['user_correction']} turns were corrected by the user",
        f"  lines left out:        {', '.join(f'{n} {reason}' for reason, n in stats['lines_left_out'].items()) or 'none'}",
        f"  subagent files:        {stats['subagent_files_left_out']} left out",
        f"  lines not understood:  {stats['unknown_lines']}",
    ]
    for kind in result["unknown_lines"][:max_unknown]:
        lines.append(f"    {kind['count']} x {kind['what']}, first at {kind['first']['file']} line {kind['first']['line']}")
    lines += [
        f"  scrubbed:              {', '.join(f'{n} {kind}' for kind, n in stats['redactions'].items()) or 'nothing found'}",
        f"Failures to check: {result['review_path']}",
        f"Log for mine:      {result['log_path']}",
        "The scrub works by patterns and misses bare names. Read both files before you share them.",
        f"Next: evals-from-logs mine --input {result['log_path']}",
    ]
    return "\n".join(lines)


def render_mine(result: dict) -> str:
    stats = result["stats"]
    lines = [
        f"Mined {stats['records']} records from {', '.join(result['inputs'])}",
        f"  skipped invalid lines: {stats['skipped']}",
        f"  duplicate groups:      {stats['groups']} ({stats['exact_duplicates']} exact, {stats['near_duplicates']} near duplicates)",
        f"  clusters:              {stats['clusters']} (k chosen by silhouette, {stats['singletons']} with one record)",
        f"  tests written:         {stats['tests']}",
        f"  held back as too weak: {stats['tests_held_back']} ({pct(stats['traffic_held_back'])} of traffic); runs skip them until you accept or fix them",
        f"  tests with no content terms: {stats['tests_without_content_terms']}",
        f"  responses distrusted:  {stats['responses_excluded']}",
        f"Suite: {result['suite_path']}",
        "All rubrics are DRAFTS. Review them before trusting a score.",
    ]
    return "\n".join(lines)


def render_run(result: dict, max_failures: int = 10) -> str:
    lines = [
        f"Suite {result['suite']} on model {result['model']}",
        f"  passed {result['passed']} of {result['tests'] - result['errors']} ({pct(result['pass_rate'])})",
        f"  traffic-weighted pass rate: {pct(result['traffic_weighted_pass_rate'])}",
        f"  errors: {result['errors']}",
        f"  failed checks: {result['failed_checks'] or 'none'}",
    ]
    usage = result.get("usage") or {}
    if "latency_ms" in usage:
        lines.append(f"  latency per reply: median {usage['latency_ms']['p50'] / 1000:.1f} s, 95th percentile {usage['latency_ms']['p95'] / 1000:.1f} s")
    if "output_tokens" in usage:
        lines.append(
            f"  tokens: {usage.get('prompt_tokens', {}).get('total', 0):,.0f} in, {usage['output_tokens']['total']:,.0f} out; "
            f"{usage['cut_off_at_token_limit']} replies cut off at the token limit"
        )
    if result.get("sample"):
        lines.insert(1, f"  fixed random sample: {result['sample']['tests']} of {result['sample']['of']} tests, seed {result['sample']['seed']}")
    if result.get("skipped_held_back"):
        lines.insert(2, f"  skipped {result['skipped_held_back']} held back as too weak; they are not in the totals above")
    if n := result.get("weak_tests_counted"):
        lines.insert(2, f"  {n} of these tests {'is weak and counts' if n == 1 else 'are weak and count'} all the same: known_bad in the suite says what {'it accepts' if n == 1 else 'they accept'}")
    if result.get("skipped_rejected"):
        lines.insert(2, f"  skipped {result['skipped_rejected']} rejected in review; they are not in the totals above")
    errors = [r for r in result["results"] if "error" in r]
    if errors:
        lines.append("  INCOMPLETE: errors are not counted as passes or fails. Add --resume to ask only those tests again.")
        lines += [f"    {row['id']}: {row['error']}" for row in errors[:max_failures]]
    failed = [r for r in result["results"] if r["passed"] is False]
    if failed:
        lines.append(f"  first failures (up to {max_failures}):")
        for row in failed[:max_failures]:
            reasons = ", ".join(c["check"] for c in row["checks"] if not c["passed"])
            lines.append(f"    {row['id']}: {reasons}")
    if result["suite_status"].startswith("DRAFT"):
        lines.append("Rubrics are DRAFTS, so this score is provisional.")
    if result["model"].startswith("mock"):
        lines.append("Mock models know only the fictional product. Their scores mean nothing on other logs.")
    return "\n".join(lines)


def render_report(summary: dict) -> str:
    s = summary["synthetic"]
    cov = s["coverage"]
    nc = s["negative_controls"]
    runs = s["models_on_mined_suite"]
    base_runs = s["models_on_handwritten_suite"]
    hold = s["holdout"]
    pii = s["pii"]
    flags = s["bad_response_flags"]
    poison = s["rubric_poison"]
    lines = [
        "# Synthetic evaluation report",
        "",
        "**SYNTHETIC data.** Every number below describes a generated log for a fictional product. No real usage was tested.",
        "The same AI agent wrote the generator, the hand-written baseline and the mock models.",
        "",
        "## Pipeline",
        "",
        f"- Records: {s['records']}. Duplicate groups: {s['dedupe']['groups']}.",
        f"- Planted exact duplicates found: {s['dedupe']['exact_found']} of {s['dedupe']['exact_planted']}. Near duplicates found: {s['dedupe']['near_found']} of {s['dedupe']['near_planted']}. Groups mixing two intents: {s['dedupe']['groups_mixing_intents']}.",
        f"- Of the {s['dedupe']['missed']} planted duplicates not merged, {s['dedupe']['missed_with_pii_on_either_side']} have a PII sentence on one side, which changes the text dedupe compares.",
        f"- Fake PII removed: {pii['removed']} of {pii['planted']} ({pct(pii['recall'])}). By kind: "
        + ", ".join(f"{k} {v['removed']}/{v['planted']}" for k, v in pii["by_kind"].items()) + ".",
        f"- Prompts changed by the scrubber with no planted PII: {pii['records_without_pii_changed_in_prompt']}.",
        "",
        "## Clustering against hidden intents",
        "",
        "| Variant | k | ARI | AMI | Homogeneity | Completeness |",
        "|---|---|---|---|---|---|",
    ]
    for label, row in (("Prompts + responses (default)", s["clustering"]), ("Prompts only", s["clustering_prompt_only"])):
        lines.append(f"| {label} | {row['chosen_k']} | {row['ari']} | {row['ami']} | {row['homogeneity']} | {row['completeness']} |")
    lines += [
        "",
        f"True intents: {s['clustering']['true_intents']}. A selector that cheated by reading labels would reach ARI {s['clustering_best_k_by_cheating']['ari']} at k={s['clustering_best_k_by_cheating']['k']}.",
        "The default leans on response text, and generated responses track intents more closely than real ones may. The prompt-only row is the pessimistic reading.",
        "",
        "## Coverage before and after",
        "",
        "Intent coverage is the share of true intents with at least one test. Traffic coverage is the share of log records whose true intent has at least one test.",
        "",
        "Two ways of deciding which intent a test covers:",
        "",
        "- **Label.** A mined test takes the true intent of the log record it came from. A hand-written test takes its intent from `data/ground_truth/handwritten_intent_map.json`, a documented map written after the first scored run.",
        "- **Mapper.** Both kinds of test take the intent of the nearest labelled log prompt by TF-IDF cosine, skipping identical prompts, with a minimum similarity of 0.20. This was the planned measure. It is mechanical and symmetric, but it is often wrong.",
        "",
        f"How wrong: leave-one-out accuracy on the logs is {pct(cov['mapper_leave_one_out_accuracy'])}. It agrees with the source label on {pct(cov['mapper_agrees_with_source_label_on_mined_tests'])} of mined tests and with the documented map on {pct(cov['mapper_agrees_with_documented_map_on_handwritten_tests'])} of hand-written tests. So the mapper is least reliable on mined tests. One likely reason: identical prompts are skipped, so a rare intent's prompt can lose its only close neighbour.",
        "",
        "| Test set | Tests | Intents covered | Intent coverage | Traffic coverage |",
        "|---|---|---|---|---|",
    ]
    rows = (
        ("Hand-written (label)", cov["handwritten_tests"], cov["handwritten_documented"]),
        ("Mined (label)", cov["mined_tests"], cov["mined_source_label"]),
        ("Mined, without held-back tests (label)", cov["mined_live_tests"], cov["mined_live_source_label"]),
        ("Mined, same test count as hand-written (label)", cov["handwritten_tests"], cov["mined_equal_budget_source_label"]),
        ("Hand-written (mapper)", cov["handwritten_tests"], cov["handwritten"]),
        ("Mined (mapper)", cov["mined_tests"], cov["mined_mapped"]),
        ("Mined, same test count as hand-written (mapper)", cov["handwritten_tests"], cov["mined_equal_budget_mapped"]),
    )
    for label, n, row in rows:
        lines.append(f"| {label} | {n} | {row['intents_covered']} of {row['intents_total']} | {pct(row['intent_coverage'])} | {pct(row['traffic_coverage'])} |")
    rand_m = cov["random_logs_equal_to_mined_size"]
    rand_h = cov["random_logs_equal_to_handwritten_size"]
    lines += [
        f"| Random logs, same count as mined (mean of {rand_m['runs']}) | {cov['mined_tests']} | n/a | {pct(rand_m['intent_coverage_mean'])} | {pct(rand_m['traffic_coverage_mean'])} |",
        f"| Random logs, same count as hand-written (mean of {rand_h['runs']}) | {cov['handwritten_tests']} | n/a | {pct(rand_h['intent_coverage_mean'])} | {pct(rand_h['traffic_coverage_mean'])} |",
        "",
        f"Intents the hand-written set misses (label): {', '.join(cov['handwritten_documented']['uncovered']) or 'none'}.",
        f"Intents the mined set misses (label): {', '.join(cov['mined_source_label']['uncovered']) or 'none'}.",
        "",
        "Mapper threshold sensitivity (intent coverage):",
        "",
        "| Threshold | Hand-written | Mined |",
        "|---|---|---|",
    ]
    for row in cov["threshold_sensitivity"]:
        lines.append(f"| {row['threshold']:.2f} | {pct(row['handwritten_intent_coverage'])} | {pct(row['mined_intent_coverage'])} |")
    lines += [
        "",
        "**Limit:** the hand-written set was authored by the same AI to play the role of a typical hand-written set, and the same AI then wrote the generator knowing that set. The comparison illustrates the method. It does not measure a real team.",
        "",
        "How each hand-written test went through the mapper (mechanical, not corrected by hand):",
        "",
        "| Test | Prompt | Nearest intent | Similarity |",
        "|---|---|---|---|",
    ]
    for row in cov["handwritten_mapping"]:
        lines.append(f"| {row['test']} | {row['prompt']} | {row['mapped_intent']} | {row['similarity']} |")
    lines += [
        "",
        "## Held-out check",
        "",
        f"Suite mined from about {hold['train_share'] * 100:.0f}% of records, tested on the rest, over {hold['splits']} splits. {hold['note']}",
        "",
        "| Test set (label) | Intent coverage of held-out (mean, min, max) | Traffic coverage of held-out (mean, min, max) |",
        "|---|---|---|",
    ]
    for label, side in (("Mined", "mined"), ("Hand-written", "handwritten")):
        a, b = hold[f"{side}_intent_coverage"], hold[f"{side}_traffic_coverage"]
        lines.append(f"| {label} | {pct(a['mean'])}, {pct(a['min'])}, {pct(a['max'])} | {pct(b['mean'])}, {pct(b['min'])}, {pct(b['max'])} |")
    lines += [
        "",
        "## Models on the suites",
        "",
        "| Model | Mined suite pass rate | Traffic-weighted | Hand-written suite pass rate |",
        "|---|---|---|---|",
    ]
    for name, run in runs.items():
        lines.append(f"| {name} | {pct(run['pass_rate'])} | {pct(run['traffic_weighted_pass_rate'])} | {pct(base_runs[name]['pass_rate'])} |")
    lines += [
        "",
        f"Held back as too weak, and not in the mined pass rates: {s['rubrics']['tests_held_back']} of {s['rubrics']['tests']} tests, standing for {pct(s['rubrics']['traffic_held_back'])} of the log traffic. A draft that passes a reply which only repeats the prompt is always held back, so a mock-echo rate of zero is partly by construction. Read it with the held-back count.",
        "",
        f"Tests with only a behaviour check and no content terms: {s['rubrics']['tests_without_content_terms']} of {s['rubrics']['tests']}.",
        "",
        "## Negative controls",
        "",
        f"- Bad model: mock-good {pct(nc['bad_model']['good_pass_rate'])}, mock-bad {pct(nc['bad_model']['bad_pass_rate'])}, gap {nc['bad_model']['gap']}, required at least {nc['bad_model']['required_gap']}. {'PASSED' if nc['bad_model']['passed'] else 'FAILED'}.",
        f"- Shuffled cluster labels over {nc['shuffled_labels']['runs']} runs: mean ARI {nc['shuffled_labels']['ari_mean']}, largest absolute ARI {nc['shuffled_labels']['ari_max_abs']}, mean AMI {nc['shuffled_labels']['ami_mean']}. Required mean within {nc['shuffled_labels']['required_max_abs_ari']} of zero. {'PASSED' if nc['shuffled_labels']['passed'] else 'FAILED'}.",
        f"- Homogeneity on shuffled labels stays at {nc['shuffled_labels']['homogeneity_mean']}, because it is not corrected for chance. That is why ARI and AMI are the headline metrics.",
        "",
        "## Rubrics versus bad logged responses",
        "",
        f"- Responses flagged as untrustworthy: {flags['flagged']}. Truly bad responses: {flags['bad_responses']}. Precision {pct(flags['precision'])}, recall {pct(flags['recall'])}.",
        "- Recall by kind: " + ", ".join(f"{k} {v['flagged']}/{v['total']}" for k, v in flags["recall_by_kind"].items()) + ".",
        f"- Drafted behaviour matches the expected behaviour of the cluster's main intent: {s['rubric_behaviour']['matching']} of {s['rubric_behaviour']['rubrics']} ({pct(s['rubric_behaviour']['accuracy'])}).",
        f"- Test behaviour matches the expected behaviour of its own source prompt: {s['test_behaviour']['matching']} of {s['test_behaviour']['set']}. {s['test_behaviour']['left_for_human']} tests have too little evidence and are left for a human. They count in the pass rates only when their content terms can tell an answer from a non-answer.",
        f"- Rubric terms that appear only in bad responses: {poison['consensus_terms_only_in_bad_responses']} of {poison['consensus_terms']} ({pct(poison['consensus_poison_share'])}).",
        f"- Control, a naive drafter trusting one logged response per cluster: {poison['naive_terms_only_in_bad_responses']} of {poison['naive_terms']} ({pct(poison['naive_poison_share'])}), with {poison['naive_rubrics_built_on_a_bad_response']} of {poison['clusters']} rubrics built on a bad response.",
    ]
    if poison["poisoned_clusters"]:
        lines.append("- Clusters where a wrong answer still reached the draft: " + "; ".join(
            f"{c['cluster_id']} ({c['main_intent']}): {', '.join(c['terms'])}" for c in poison["poisoned_clusters"]
        ) + ". Consensus cannot catch an error most responses share, so a human must review.")
    lines += [
        "",
        "## Other generator seeds",
        "",
        "Intent coverage on logs generated from other seeds, with everything else unchanged.",
        "",
        "| Seed | k | ARI | Hand-written (label) | Mined (label) | Hand-written (mapper) | Mined (mapper) | mock-good | mock-bad |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for row in s["generator_seed_robustness"]:
        lines.append(f"| {row['generator_seed']} | {row['chosen_k']} | {row['ari']} | {pct(row['handwritten_documented'])} | {pct(row['mined_source_label'])} | {pct(row['handwritten_mapper'])} | {pct(row['mined_mapper'])} | {pct(row['mock_good_pass_rate'])} | {pct(row['mock_bad_pass_rate'])} |")
    lines.append("")
    return "\n".join(lines)


def render_sibling(summary: dict) -> str:
    s = summary["sibling"]
    lines = [
        "# Sibling log demonstration",
        "",
        "These logs came from scripted demos of two sibling portfolio repositories. They are not real usage.",
        f"**{s['caveat']}**",
        "",
        f"- Records: {s['records']}. PII-shaped strings found before the scrub: {s['pii_shaped_strings_found_before_scrub'] or 'none'}.",
        f"- Duplicate groups: {s['dedupe']['groups']} ({s['dedupe']['exact_duplicates']} exact, {s['dedupe']['near_duplicates']} near).",
        f"- Clusters: {s['clusters']['clusters']} ({s['clusters']['singletons']} with one record). Tests: {s['tests']}, of which {s['tests_held_back']} are held back as too weak.",
        f"- Rubric behaviours: {s['rubrics']['by_behaviour']}. Rubrics with no content terms: {s['rubrics']['without_content_terms']}.",
        "",
        "This shows that the pipeline accepts logs from other systems unchanged. Mock scores sit in `summary.json` only to show the run path executes, and they mean nothing.",
        "",
    ]
    return "\n".join(lines)


def numbers_block(summary: dict) -> str:
    """The numbers table in docs/SYNTHETIC_RESULTS.md. demo.py writes it, and a test checks it is current."""
    s = summary["synthetic"]
    cov = s["coverage"]
    nc = s["negative_controls"]
    hold = s["holdout"]
    runs = s["models_on_mined_suite"]
    hd, ms, eb = cov["handwritten_documented"], cov["mined_source_label"], cov["mined_equal_budget_source_label"]
    hw, mm = cov["handwritten"], cov["mined_mapped"]
    rows = [
        ("SYNTHETIC records / true intents", f"{s['records']} / {s['clustering']['true_intents']}"),
        ("Clusters chosen with no labels (k)", s["clustering"]["chosen_k"]),
        ("Clustering ARI, prompts + responses", s["clustering"]["ari"]),
        ("Clustering ARI, prompts only", s["clustering_prompt_only"]["ari"]),
        ("Shuffled-label control, mean ARI", nc["shuffled_labels"]["ari_mean"]),
        ("Hand-written by label: tests, intent coverage, traffic coverage", f"{cov['handwritten_tests']}, {pct(hd['intent_coverage'])}, {pct(hd['traffic_coverage'])}"),
        ("Mined by label: tests, intent coverage, traffic coverage", f"{cov['mined_tests']}, {pct(ms['intent_coverage'])}, {pct(ms['traffic_coverage'])}"),
        ("Mined by label, without held-back tests", f"{cov['mined_live_tests']}, {pct(cov['mined_live_source_label']['intent_coverage'])}, {pct(cov['mined_live_source_label']['traffic_coverage'])}"),
        ("Mined by label, same test count as hand-written", f"{cov['handwritten_tests']}, {pct(eb['intent_coverage'])}, {pct(eb['traffic_coverage'])}"),
        ("Hand-written by mechanical mapper", f"{cov['handwritten_tests']}, {pct(hw['intent_coverage'])}, {pct(hw['traffic_coverage'])}"),
        ("Mined by mechanical mapper", f"{cov['mined_tests']}, {pct(mm['intent_coverage'])}, {pct(mm['traffic_coverage'])}"),
        ("Mapper agrees with labels: mined tests / hand-written tests", f"{pct(cov['mapper_agrees_with_source_label_on_mined_tests'])} / {pct(cov['mapper_agrees_with_documented_map_on_handwritten_tests'])}"),
        ("Random logs, same count as mined: intent coverage", pct(cov["random_logs_equal_to_mined_size"]["intent_coverage_mean"])),
        ("Random logs, same count as hand-written: intent coverage", pct(cov["random_logs_equal_to_handwritten_size"]["intent_coverage_mean"])),
        ("Held-out intent coverage, mined (mean of splits)", pct(hold["mined_intent_coverage"]["mean"])),
        ("Held-out intent coverage, hand-written (mean of splits)", pct(hold["handwritten_intent_coverage"]["mean"])),
        ("Held-out traffic coverage, mined (mean of splits)", pct(hold["mined_traffic_coverage"]["mean"])),
        ("Held-out traffic coverage, hand-written (mean of splits)", pct(hold["handwritten_traffic_coverage"]["mean"])),
        ("mock-good / mock-bad / mock-echo pass rate, mined suite", f"{pct(runs['mock-good']['pass_rate'])} / {pct(runs['mock-bad']['pass_rate'])} / {pct(runs['mock-echo']['pass_rate'])}"),
        ("Tests held back as too weak, and their share of traffic", f"{s['rubrics']['tests_held_back']} of {s['rubrics']['tests']}, {pct(s['rubrics']['traffic_held_back'])}"),
        ("Tests with no content terms, not counting refusals", f"{s['rubrics']['tests_without_content_terms']} of {s['rubrics']['tests']}"),
        ("Fake PII removed", f"{s['pii']['removed']} of {s['pii']['planted']}"),
        ("Cluster behaviour matches the expected behaviour of its main intent", f"{s['rubric_behaviour']['matching']} of {s['rubric_behaviour']['rubrics']}"),
        ("Test behaviour matches its own source prompt", f"{s['test_behaviour']['matching']} of {s['test_behaviour']['set']}, with {s['test_behaviour']['left_for_human']} left for a human"),
        ("Bad responses flagged: precision / recall", f"{pct(s['bad_response_flags']['precision'])} / {pct(s['bad_response_flags']['recall'])}"),
        ("Rubric terms found only in bad responses: consensus / naive control", f"{pct(s['rubric_poison']['consensus_poison_share'])} / {pct(s['rubric_poison']['naive_poison_share'])}"),
    ]
    out = ["| Measure (SYNTHETIC data) | Result |", "|---|---|"]
    out += [f"| {label} | {value} |" for label, value in rows]
    return "\n".join(out)
