"""V1.6 Held-Out Information Retrieval Evaluation Suite.

Evaluates three retrieval/ranking strategies on an independent annotated dataset
with graded relevance (0 / 1 / 2), OOV career directions, multi-source coverage,
announcement quality differences, and hard-constraint negatives:
- ``basic`` (V1.4 lexical TF-IDF + rules)
- ``semantic`` (V1.5 27-concept vector)
- ``multi_stage`` (V1.6 pluggable embedding + 4-channel recall + RRF + quality reranking)

Computes Recall@3, Recall@5, MRR@3, NDCG@3, NDCG@5, OOV breakdown, and per-source breakdown.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

from app.pipeline.embeddings import EmbeddingEngine
from app.pipeline.retrieval import PersonProfile, Strategy, rank_candidates

DATASET_PATH = Path(__file__).resolve().parent / "eval_dataset.json"


def _dcg_at_k(rels: list[int], k: int) -> float:
    total = 0.0
    for idx, rel in enumerate(rels[:k], start=1):
        if rel > 0:
            total += (2**rel - 1) / math.log2(idx + 1)
    return total


def _ndcg_at_k(ranked_rels: list[int], ideal_rels: list[int], k: int) -> float:
    idcg = _dcg_at_k(sorted(ideal_rels, reverse=True), k)
    if idcg <= 1e-12:
        return 0.0
    return _dcg_at_k(ranked_rels, k) / idcg


def _mrr_at_k(ranked_rels: list[int], k: int) -> float:
    for idx, rel in enumerate(ranked_rels[:k], start=1):
        if rel > 0:
            return 1.0 / idx
    return 0.0


def _recall_at_k(ranked_rels: list[int], total_relevant: int, k: int) -> float:
    if total_relevant <= 0:
        return 0.0
    hits = sum(1 for r in ranked_rels[:k] if r > 0)
    return hits / total_relevant


def load_eval_dataset(path: Path | None = None) -> dict[str, Any]:
    target = path or DATASET_PATH
    return json.loads(target.read_text(encoding="utf-8"))


def run_benchmark(
    *,
    dataset_path: Path | None = None,
    engine: EmbeddingEngine | None = None,
) -> dict[str, Any]:
    """Run offline held-out IR evaluation across basic, semantic, and multi_stage strategies."""
    ds = load_eval_dataset(dataset_path)
    jobs: list[dict[str, Any]] = ds["jobs"]
    queries: list[dict[str, Any]] = ds["queries"]
    job_by_id = {int(j["id"]): j for j in jobs}

    strategies: tuple[Strategy, ...] = ("basic", "semantic", "multi_stage")
    strategy_metrics: dict[str, dict[str, Any]] = {}
    per_query_rows: list[dict[str, Any]] = []

    # Per-source tracking: source -> {total_rel, hit_top5_basic, hit_top5_semantic, hit_top5_multi_stage, quality_sum, quality_cnt}
    source_stats: dict[str, dict[str, float]] = defaultdict(
        lambda: {
            "total_rel": 0,
            "hit_basic": 0,
            "hit_semantic": 0,
            "hit_multi_stage": 0,
            "quality_sum": 0.0,
            "quality_cnt": 0,
        }
    )

    per_strategy_results: dict[str, list[dict[str, Any]]] = {s: [] for s in strategies}

    for q in queries:
        prof = PersonProfile(**q["profile"])
        rel_map: dict[int, int] = {int(k): int(v) for k, v in q["relevance"].items()}
        total_rel = sum(1 for v in rel_map.values() if v > 0)
        ideal_rels = [v for v in rel_map.values() if v > 0]

        q_row: dict[str, Any] = {
            "id": q["id"],
            "name": q["name"],
            "oov": bool(q.get("oov", False)),
            "relevant_count": total_rel,
        }

        for strat in strategies:
            ranked, _ = rank_candidates(
                jobs,
                prof,
                strategy=strat,
                feedback=[],
                personalize=False,
                engine=engine if strat == "multi_stage" else None,
            )
            # Apply the same default direction & hard-conflict visibility filter as Recommended.vue
            visible = [
                item
                for item in ranked
                if not item["match"]["blocked"]
                and "缺少岗位方向依据" not in item["match"]["checks"]
            ]
            ranked_rels = [rel_map.get(int(item["id"]), 0) for item in visible]
            top5_ids = {int(item["id"]) for item in visible[:5]}

            r3 = _recall_at_k(ranked_rels, total_rel, 3)
            r5 = _recall_at_k(ranked_rels, total_rel, 5)
            mrr3 = _mrr_at_k(ranked_rels, 3)
            ndcg3 = _ndcg_at_k(ranked_rels, ideal_rels, 3)
            ndcg5 = _ndcg_at_k(ranked_rels, ideal_rels, 5)

            per_strategy_results[strat].append(
                {
                    "oov": bool(q.get("oov", False)),
                    "r3": r3,
                    "r5": r5,
                    "mrr3": mrr3,
                    "ndcg3": ndcg3,
                    "ndcg5": ndcg5,
                }
            )
            q_row[f"{strat}_r3"] = round(r3, 3)
            q_row[f"{strat}_ndcg5"] = round(ndcg5, 3)
            q_row[f"{strat}_mrr3"] = round(mrr3, 3)

            # Attribute relevant job hits to their upstream source
            for rel_jid, rel_grade in rel_map.items():
                if rel_grade <= 0:
                    continue
                src_name = str(job_by_id[rel_jid]["source"])
                if strat == "basic":
                    source_stats[src_name]["total_rel"] += 1
                if rel_jid in top5_ids:
                    source_stats[src_name][f"hit_{strat}"] += 1
                if strat == "multi_stage":
                    matched_item = next((x for x in ranked if int(x["id"]) == rel_jid), None)
                    if matched_item:
                        source_stats[src_name]["quality_sum"] += matched_item["match"]["quality_score"]
                        source_stats[src_name]["quality_cnt"] += 1

        per_query_rows.append(q_row)

    def _avg(rows: list[dict[str, Any]], key: str) -> float:
        return round(sum(r[key] for r in rows) / len(rows), 4) if rows else 0.0

    for strat in strategies:
        rows = per_strategy_results[strat]
        oov_rows = [r for r in rows if r["oov"]]
        ind_rows = [r for r in rows if not r["oov"]]
        strategy_metrics[strat] = {
            "recall_at_3": _avg(rows, "r3"),
            "recall_at_5": _avg(rows, "r5"),
            "mrr_at_3": _avg(rows, "mrr3"),
            "ndcg_at_3": _avg(rows, "ndcg3"),
            "ndcg_at_5": _avg(rows, "ndcg5"),
            "oov_recall_at_3": _avg(oov_rows, "r3"),
            "oov_ndcg_at_5": _avg(oov_rows, "ndcg5"),
            "in_domain_recall_at_3": _avg(ind_rows, "r3"),
            "in_domain_ndcg_at_5": _avg(ind_rows, "ndcg5"),
        }

    by_source = []
    for src_name, st in sorted(source_stats.items(), key=lambda pair: -pair[1]["total_rel"]):
        tot = int(st["total_rel"])
        by_source.append(
            {
                "source": src_name,
                "relevant_jobs": tot,
                "basic_recall_at_5": round(st["hit_basic"] / tot, 4) if tot else 0.0,
                "semantic_recall_at_5": round(st["hit_semantic"] / tot, 4) if tot else 0.0,
                "multi_stage_recall_at_5": round(st["hit_multi_stage"] / tot, 4) if tot else 0.0,
                "avg_quality": round(st["quality_sum"] / st["quality_cnt"], 1) if st["quality_cnt"] else 0.0,
            }
        )

    return {
        "dataset_version": ds.get("version", "v1.6"),
        "description": ds.get("description", ""),
        "query_count": len(queries),
        "oov_query_count": sum(1 for q in queries if q.get("oov")),
        "job_count": len(jobs),
        "strategies": strategy_metrics,
        "by_source": by_source,
        "queries": per_query_rows,
    }


if __name__ == "__main__":
    report = run_benchmark()
    print(f"Dataset: {report['dataset_version']} ({report['query_count']} queries / {report['job_count']} jobs, OOV={report['oov_query_count']})")
    for name, m in report["strategies"].items():
        print(
            f"  {name:12s} | R@3={m['recall_at_3']:.3f} R@5={m['recall_at_5']:.3f} "
            f"MRR@3={m['mrr_at_3']:.3f} NDCG@5={m['ndcg_at_5']:.3f} "
            f"| OOV R@3={m['oov_recall_at_3']:.3f} OOV NDCG@5={m['oov_ndcg_at_5']:.3f}"
        )
