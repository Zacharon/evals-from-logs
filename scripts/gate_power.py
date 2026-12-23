"""How large a regression the gate catches, and how often it blocks a harmless change.

Run python -m scripts.gate_power. This is arithmetic, not a simulation: it adds up the exact
chance of every split of broken and fixed tests that the gate would call worse.
"""

from __future__ import annotations

import math

from evals_from_logs.gate import decide

SIZES = {"All 137 tests of the public suite": 137, "The 60-test sample the stored model runs used": 60}
DROPS = (0.0, 0.03, 0.05, 0.08, 0.10, 0.15)
NOISE = (0.0, 0.03, 0.08)


def chance_blocked(tests: int, drop: float, noise: float) -> float:
    """Each test breaks with chance drop + noise, is fixed with chance noise, or stays put."""
    breaks, fixes = drop + noise, noise
    total = 0.0
    for broke in range(tests + 1):
        for fixed in range(min(broke, tests - broke) + 1):
            if decide(broke, fixed)[0] == "worse":
                ways = math.comb(tests, broke) * math.comb(tests - broke, fixed)
                total += ways * breaks**broke * fixes**fixed * (1 - breaks - fixes) ** (tests - broke - fixed)
    return total


def table(tests: int) -> str:
    lines = [
        "| True drop in pass rate | " + " | ".join(
            "no other verdict changes" if not noise else f"another {noise:.0%} break and {noise:.0%} get fixed by chance" for noise in NOISE
        ) + " |",
        "|---|" + "---|" * len(NOISE),
    ]
    for drop in DROPS:
        label = f"{drop * 100:.0f} points" if drop else "None (a false alarm)"
        lines.append(f"| {label} | " + " | ".join(f"{chance_blocked(tests, drop, noise):.0%}" for noise in NOISE) + " |")
    return "\n".join(lines)


def report() -> str:
    return "\n\n".join(f"{label}:\n\n{table(tests)}" for label, tests in SIZES.items())


if __name__ == "__main__":
    print(report())
