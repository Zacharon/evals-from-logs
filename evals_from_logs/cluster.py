"""Stage 3: cluster prompts by intent, and choose k without any labels.

TF-IDF over word 1-2 grams and character 3-5 grams (the character part tolerates
typos), then average-linkage agglomerative clustering on cosine distance. k is the
candidate with the highest silhouette score. Ties go to the smaller k.

The distance blends prompt text with the text of the logged responses. Prompts with
different words but the same answer usually share an intent. Bad responses add
noise here, but they cannot become truth: rubrics apply their own filters. Set
response_weight=0 for prompts only. The report scores both.
"""

from __future__ import annotations

import numpy as np
from scipy.sparse import csr_matrix, hstack
from sklearn.cluster import AgglomerativeClustering
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import silhouette_score
from sklearn.metrics.pairwise import cosine_distances
from sklearn.preprocessing import normalize as l2_normalize

from .text import PLACEHOLDER, STOPWORDS

RESPONSE_WEIGHT = 0.5
_WORD_PATTERN = r"(?u)\b[a-z0-9']{2,}\b"


def clean_for_vectors(text: str) -> str:
    return PLACEHOLDER.sub(" ", text)


class PromptVectorizer:
    """TF-IDF over words and characters, L2-normalised. Fit once, transform many."""

    def __init__(self) -> None:
        self._parts = [
            TfidfVectorizer(
                lowercase=True, ngram_range=(1, 2), sublinear_tf=True,
                stop_words=sorted(STOPWORDS), token_pattern=_WORD_PATTERN,
            ),
            TfidfVectorizer(lowercase=True, analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True),
        ]
        self._fitted: list[TfidfVectorizer] = []

    def fit_transform(self, prompts: list[str]):
        """A part with no vocabulary is skipped: "hello there" has only stopwords.
        If every part is empty, each prompt gets a zero vector."""
        texts = [clean_for_vectors(p) for p in prompts]
        matrices = []
        for part in self._parts:
            try:
                matrices.append(part.fit_transform(texts))
                self._fitted.append(part)
            except ValueError:
                continue
        if not matrices:
            return csr_matrix((len(texts), 1))
        return l2_normalize(hstack(matrices, format="csr"))

    def transform(self, prompts: list[str]):
        texts = [clean_for_vectors(p) for p in prompts]
        if not self._fitted:
            return csr_matrix((len(texts), 1))
        return l2_normalize(hstack([part.transform(texts) for part in self._fitted], format="csr"))


def _symmetric(matrix: np.ndarray) -> np.ndarray:
    np.fill_diagonal(matrix, 0.0)
    return np.clip((matrix + matrix.T) / 2, 0.0, None)


def distance_matrix(prompts: list[str]) -> np.ndarray:
    return _symmetric(cosine_distances(PromptVectorizer().fit_transform(prompts)))


def response_distances(response_pools: list[str]) -> np.ndarray | None:
    """Word TF-IDF cosine distance over pooled responses. None if there is no vocabulary."""
    try:
        vectors = TfidfVectorizer(
            lowercase=True, stop_words=sorted(STOPWORDS), token_pattern=_WORD_PATTERN, sublinear_tf=True,
        ).fit_transform([clean_for_vectors(p) for p in response_pools])
    except ValueError:
        return None
    return _symmetric(cosine_distances(vectors))


def blended_distances(scrubbed: dict, dedupe_artifact: dict, response_weight: float) -> np.ndarray:
    """Distance between duplicate groups: prompts, optionally blended with responses."""
    by_id = {r["id"]: r for r in scrubbed["records"]}
    groups = dedupe_artifact["groups"]
    distances = distance_matrix([by_id[g["canonical_id"]]["prompt"] for g in groups])
    if response_weight > 0:
        pools = [" ".join(by_id[m]["response"] for m in g["member_ids"]) for g in groups]
        from_responses = response_distances(pools)
        if from_responses is not None:
            distances = (1 - response_weight) * distances + response_weight * from_responses
    return distances


def labels_for_k(distances: np.ndarray, k: int) -> np.ndarray:
    n = distances.shape[0]
    if k <= 1:
        return np.zeros(n, dtype=int)
    if k >= n:
        return np.arange(n)
    model = AgglomerativeClustering(n_clusters=k, metric="precomputed", linkage="average")
    return model.fit_predict(distances)


def choose_k(distances: np.ndarray) -> tuple[int, list[dict]]:
    """Return (chosen k, candidate table). Reads only the distance matrix.

    Candidates are k = 2..n-1, since silhouette is undefined at 1 and at n. With
    fewer than 3 items there is no candidate, and each item is its own cluster.
    """
    n = distances.shape[0]
    table = []
    for k in range(2, n):
        score = float(silhouette_score(distances, labels_for_k(distances, k), metric="precomputed"))
        table.append({"k": k, "silhouette": round(score, 6)})
    if not table:
        return n, table
    best = max(item["silhouette"] for item in table)
    return next(item["k"] for item in table if item["silhouette"] == best), table


def cluster(scrubbed: dict, dedupe_artifact: dict, response_weight: float = RESPONSE_WEIGHT) -> dict:
    """Cluster the canonical prompt of each duplicate group."""
    groups = dedupe_artifact["groups"]
    distances = blended_distances(scrubbed, dedupe_artifact, response_weight)
    k, table = choose_k(distances)
    labels = labels_for_k(distances, k)
    clusters: dict[int, list[dict]] = {}
    for label, group in zip(labels.tolist(), groups, strict=True):
        clusters.setdefault(label, []).append(group)
    total = sum(len(g["member_ids"]) for g in groups)
    out = []
    for members in clusters.values():
        record_ids = [rid for g in members for rid in g["member_ids"]]
        out.append({
            "canonical_ids": [g["canonical_id"] for g in members],
            "record_ids": record_ids,
            "traffic": len(record_ids),
            "traffic_share": round(len(record_ids) / total, 4),
        })
    out.sort(key=lambda c: (-c["traffic"], c["canonical_ids"][0]))
    for number, item in enumerate(out, 1):
        item["cluster_id"] = f"c{number:03d}"
    return {
        "stage": "cluster",
        "method": "tfidf-word+char prompts blended with tfidf-word responses, average linkage on cosine distance",
        "response_weight": response_weight,
        "selection": {
            "rule": "highest silhouette over k = 2..n-1; reads no labels",
            "chosen_k": k,
            "candidates": table,
        },
        "clusters": out,
        "stats": {"clusters": len(out), "singletons": sum(1 for c in out if c["traffic"] == 1)},
    }
