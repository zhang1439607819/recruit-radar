"""V1.7 Lightweight Pairwise Learning-to-Rank (LTR) with L2 Prior Anchoring.

Learns personalized feature weights over 8 interpretable recruitment ranking features
using user feedback (``applied`` / ``saved`` / ``useful`` vs ``ignored`` / ``not_fit``):

    L(w) = (1/|P|) * sum_{(i,j)} log(1 + exp(-s * w^T (phi_i - phi_j)))
           + (lambda / 2) * sum_k ((w_k - w0_k) / w0_k)^2

Anchoring L2 regularization to the domain prior ``w0`` plus safe non-negative bounds
prevents small-sample overfitting while allowing weights to adapt smoothly as real
feedback accumulates.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any

from app.db.database import Database

FEATURE_ORDER: tuple[str, ...] = (
    "direction",
    "semantic",
    "skill",
    "city",
    "quality",
    "rrf",
    "edu_major",
    "channel",
)

FEATURE_LABELS: dict[str, str] = {
    "direction": "岗位方向匹配",
    "semantic": "向量语义相似",
    "skill": "技能覆盖匹配",
    "city": "城市地域匹配",
    "quality": "公告信息完整度",
    "rrf": "多路召回共振(RRF)",
    "edu_major": "学历与专业匹配",
    "channel": "届别/校招/类别",
}

DEFAULT_PRIOR_WEIGHTS: dict[str, float] = {
    "direction": 25.0,
    "semantic": 18.0,
    "skill": 15.0,
    "city": 15.0,
    "quality": 6.0,
    "rrf": 6.0,
    "edu_major": 10.0,
    "channel": 5.0,
}

# Preference grades for pairwise construction
PREFERENCE_GRADES: dict[str, float] = {
    "applied": 3.0,
    "saved": 2.0,
    "useful": 1.5,
    "not_fit": -1.5,
    "ignored": -2.0,
}


@dataclass
class LtrTrainResult:
    weights: dict[str, float]
    prior_weights: dict[str, float]
    sample_count: int
    pair_count: int
    acc_before: float
    acc_after: float
    loss_before: float
    loss_after: float
    calibrated: bool
    note: str = ""


def _sigmoid(z: float) -> float:
    if z >= 30.0:
        return 1.0
    if z <= -30.0:
        return 0.0
    return 1.0 / (1.0 + math.exp(-z))


def _pairwise_metrics(
    weights: list[float],
    pairs: list[tuple[list[float], float]],
    scale: float,
) -> tuple[float, float]:
    """Return (pairwise_accuracy, mean_logistic_loss)."""
    if not pairs:
        return 0.0, 0.0
    correct = 0
    loss_sum = 0.0
    for diff, pair_w in pairs:
        margin = scale * sum(w * d for w, d in zip(weights, diff))
        if margin > 0:
            correct += 1
        elif margin == 0:
            correct += 0.5  # type: ignore[assignment]
        # Numerically stable log(1 + exp(-margin))
        if margin > 20:
            loss_sum += pair_w * math.exp(-margin)
        elif margin < -20:
            loss_sum += pair_w * (-margin)
        else:
            loss_sum += pair_w * math.log1p(math.exp(-margin))
    total_w = sum(pw for _, pw in pairs) or 1.0
    return round(correct / len(pairs), 4), round(loss_sum / total_w, 4)


def train_pairwise_ltr(
    samples: list[tuple[dict[str, float], float]],
    *,
    prior: dict[str, float] | None = None,
    reg_lambda: float = 0.85,
    lr: float = 0.6,
    epochs: int = 180,
) -> LtrTrainResult:
    """Train personalized feature weights from labeled (feature_dict, grade) samples."""
    prior_map = dict(prior or DEFAULT_PRIOR_WEIGHTS)
    w0 = [float(prior_map[k]) for k in FEATURE_ORDER]

    # Build preference pairs (i better than j)
    pairs: list[tuple[list[float], float]] = []
    for i in range(len(samples)):
        feat_i, grade_i = samples[i]
        for j in range(len(samples)):
            if i == j:
                continue
            feat_j, grade_j = samples[j]
            if grade_i > grade_j + 0.25:
                diff = [float(feat_i.get(k, 0.0)) - float(feat_j.get(k, 0.0)) for k in FEATURE_ORDER]
                # Skip identical feature pairs
                if any(abs(d) > 1e-6 for d in diff):
                    pair_weight = min(2.0, (grade_i - grade_j) / 2.0)
                    pairs.append((diff, pair_weight))

    if len(pairs) < 2:
        return LtrTrainResult(
            weights=dict(prior_map),
            prior_weights=dict(prior_map),
            sample_count=len(samples),
            pair_count=len(pairs),
            acc_before=0.0,
            acc_after=0.0,
            loss_before=0.0,
            loss_after=0.0,
            calibrated=False,
            note="反馈样本对不足（至少需要正/负或不同层级反馈形成 2 组偏好对），当前保留默认先验权重。",
        )

    # Scale inner product to ~[-6, 6] since raw weights sum to 100
    scale = 0.12
    acc_before, loss_before = _pairwise_metrics(w0, pairs, scale)

    w = list(w0)
    total_pw = sum(pw for _, pw in pairs) or 1.0

    for _ in range(epochs):
        grads = [0.0] * len(FEATURE_ORDER)
        for diff, pw in pairs:
            margin = scale * sum(wk * dk for wk, dk in zip(w, diff))
            err = -scale * (1.0 - _sigmoid(margin)) * (pw / total_pw)
            for idx, dk in enumerate(diff):
                grads[idx] += err * dk

        # L2 prior anchoring + safe bounds [0.45 * w0, 1.75 * w0]
        for idx in range(len(FEATURE_ORDER)):
            base = max(w0[idx], 1.0)
            reg_grad = reg_lambda * (w[idx] - w0[idx]) / (base * base)
            w[idx] -= lr * (grads[idx] * base + reg_grad * base)
            w[idx] = max(w0[idx] * 0.45, min(w0[idx] * 1.75, w[idx]))

    # Re-normalize total weight sum back to 100 so scores stay on the exact 0-100 scale
    w_sum = sum(w) or 100.0
    w = [round(100.0 * val / w_sum, 2) for val in w]

    acc_after, loss_after = _pairwise_metrics(w, pairs, scale)
    learned = {k: w[idx] for idx, k in enumerate(FEATURE_ORDER)}

    return LtrTrainResult(
        weights=learned,
        prior_weights=dict(prior_map),
        sample_count=len(samples),
        pair_count=len(pairs),
        acc_before=acc_before,
        acc_after=acc_after,
        loss_before=loss_before,
        loss_after=loss_after,
        calibrated=True,
        note="已完成 L2 先验锚定 Pairwise LTR 权重校准。",
    )


def load_ltr_state(db: Database) -> dict[str, Any]:
    """Load persisted LTR weights (or defaults if not yet trained)."""
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM ltr_weights WHERE id = 1").fetchone()
    if row is None:
        return {
            "calibrated": False,
            "updated_at": "",
            "weights": dict(DEFAULT_PRIOR_WEIGHTS),
            "prior_weights": dict(DEFAULT_PRIOR_WEIGHTS),
            "labels": dict(FEATURE_LABELS),
            "sample_count": 0,
            "pair_count": 0,
            "acc_before": 0.0,
            "acc_after": 0.0,
            "loss_before": 0.0,
            "loss_after": 0.0,
        }
    weights = json.loads(row["weights_json"] or "{}")
    merged = {k: float(weights.get(k, DEFAULT_PRIOR_WEIGHTS[k])) for k in FEATURE_ORDER}
    return {
        "calibrated": bool(row["pair_count"] >= 2),
        "updated_at": row["updated_at"] or "",
        "weights": merged,
        "prior_weights": dict(DEFAULT_PRIOR_WEIGHTS),
        "labels": dict(FEATURE_LABELS),
        "sample_count": int(row["sample_count"] or 0),
        "pair_count": int(row["pair_count"] or 0),
        "acc_before": float(row["acc_before"] or 0.0),
        "acc_after": float(row["acc_after"] or 0.0),
        "loss_before": float(row["loss_before"] or 0.0),
        "loss_after": float(row["loss_after"] or 0.0),
    }


def save_ltr_state(db: Database, result: LtrTrainResult) -> None:
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO ltr_weights (
                id, updated_at, weights_json, sample_count, pair_count,
                acc_before, acc_after, loss_before, loss_after
            ) VALUES (1, CURRENT_TIMESTAMP, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                updated_at = CURRENT_TIMESTAMP,
                weights_json = excluded.weights_json,
                sample_count = excluded.sample_count,
                pair_count = excluded.pair_count,
                acc_before = excluded.acc_before,
                acc_after = excluded.acc_after,
                loss_before = excluded.loss_before,
                loss_after = excluded.loss_after
            """,
            (
                json.dumps(result.weights, ensure_ascii=False),
                result.sample_count,
                result.pair_count,
                result.acc_before,
                result.acc_after,
                result.loss_before,
                result.loss_after,
            ),
        )


def reset_ltr_state(db: Database) -> None:
    with db.connect() as conn:
        conn.execute("DELETE FROM ltr_weights WHERE id = 1")
