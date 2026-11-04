"""Stage 4: pick representative prompts from each cluster.

Takes the medoid (the most central prompt), then the prompts furthest from those
already picked. The count grows slowly with cluster size, capped at MAX_PER_CLUSTER.
Responses play no part in the choice.
"""

from __future__ import annotations

import math

from .cluster import distance_matrix

MAX_PER_CLUSTER = 3


def budget(traffic: int) -> int:
    return min(MAX_PER_CLUSTER, 1 + int(math.log2(max(traffic, 1)) // 2))


def sample(scrubbed: dict, cluster_artifact: dict) -> dict:
    by_id = {r["id"]: r for r in scrubbed["records"]}
    out = []
    for item in cluster_artifact["clusters"]:
        ids = item["canonical_ids"]
        want = min(budget(item["traffic"]), len(ids))
        if len(ids) == 1:
            picks = [(ids[0], "medoid")]
        else:
            distances = distance_matrix([by_id[i]["prompt"] for i in ids])
            order = sorted(range(len(ids)), key=lambda i: (round(float(distances[i].sum()), 9), ids[i]))
            chosen = [order[0]]
            while len(chosen) < want:
                remaining = [i for i in range(len(ids)) if i not in chosen]
                next_i = max(
                    remaining,
                    key=lambda i: (round(min(float(distances[i][c]) for c in chosen), 9), ids[i]),
                )
                chosen.append(next_i)
            picks = [(ids[i], "medoid" if pos == 0 else "edge") for pos, i in enumerate(chosen)]
        out.append({
            "cluster_id": item["cluster_id"],
            "representatives": [
                {"record_id": rid, "role": role, "prompt": by_id[rid]["prompt"]} for rid, role in picks
            ],
        })
    return {
        "stage": "sample",
        "params": {"max_per_cluster": MAX_PER_CLUSTER},
        "clusters": out,
        "stats": {"representatives": sum(len(c["representatives"]) for c in out)},
    }
