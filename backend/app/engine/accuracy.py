"""Aniqlikni baholash (accuracy assessment): confusion matrix, OA, Producer's/User's accuracy, Cohen's Kappa.

Formulalar (Congalton & Green, 2019, "Assessing the Accuracy of Remotely Sensed Data", 3rd ed.;
Cohen, 1960, Educational and Psychological Measurement 20(1)):

    OA    = Σ n_ii / N
    PA_i  = n_ii / n_i+      (qator yig'indisi — reference),   omission  = 1 − PA_i
    UA_i  = n_ii / n_+i      (ustun yig'indisi — xarita),       commission = 1 − UA_i
    Pe    = Σ (n_i+ · n_+i) / N²
    Kappa = (OA − Pe) / (1 − Pe)

Matritsa: qator = reference (ground truth), ustun = klassifikatsiya natijasi (map).
Kappa natijasi `sklearn.metrics.cohen_kappa_score(y_true, y_pred, labels=...)` bilan bir xil
(testda tekshiriladi).
"""
from __future__ import annotations

import math

import numpy as np


def confusion(y_true: np.ndarray, y_pred: np.ndarray, labels: list[int]) -> np.ndarray:
    """Vektorlashtirilgan confusion matrix (qator = reference, ustun = bashorat).

    `labels` ro'yxatida yo'q kodlar hisobga olinmaydi (sklearn.metrics.confusion_matrix kabi).
    """
    labels = [int(c) for c in labels]
    k = len(labels)
    y_true = np.asarray(y_true, np.int64).ravel()
    y_pred = np.asarray(y_pred, np.int64).ravel()
    if y_true.size == 0:
        return np.zeros((k, k), np.int64)
    lo = min(min(labels), int(y_true.min()), int(y_pred.min()))
    hi = max(max(labels), int(y_true.max()), int(y_pred.max()))
    lut = np.full(hi - lo + 1, -1, np.int64)
    lut[np.array(labels) - lo] = np.arange(k)
    t = lut[y_true - lo]
    p = lut[y_pred - lo]
    ok = (t >= 0) & (p >= 0)
    return np.bincount(t[ok] * k + p[ok], minlength=k * k).reshape(k, k).astype(np.int64)


def metrics_from_matrix(cm: np.ndarray) -> dict:
    cm = np.asarray(cm, np.float64)
    n = cm.sum()
    diag = np.diag(cm)
    row, col = cm.sum(1), cm.sum(0)
    oa = diag.sum() / n if n else float("nan")
    pe = (row * col).sum() / (n * n) if n else float("nan")
    kappa = (oa - pe) / (1 - pe) if n and pe < 1 else float("nan")
    with np.errstate(divide="ignore", invalid="ignore"):
        pa = np.where(row > 0, diag / np.where(row > 0, row, 1), np.nan)
        ua = np.where(col > 0, diag / np.where(col > 0, col, 1), np.nan)
    return {"n": int(n), "oa": float(oa), "pe": float(pe), "kappa": float(kappa), "pa": pa, "ua": ua,
            "row": row, "col": col}


def _f(x) -> float | None:
    if x is None:
        return None
    x = float(x)
    return None if math.isnan(x) else round(x, 6)


def assess(y_true: np.ndarray, y_pred: np.ndarray, labels: list[int], names: dict[int, str] | None = None) -> dict:
    labels = [int(c) for c in labels]
    names = names or {}
    cm = confusion(y_true, y_pred, labels)
    m = metrics_from_matrix(cm)
    n, oa = m["n"], m["oa"]
    # OA uchun 95% ishonch oralig'i (binomial yaqinlashish). Diqqat: piksellar fazoviy jihatdan
    # bog'liq bo'lgani uchun haqiqiy noaniqlik bundan kattaroq.
    ci = 1.96 * math.sqrt(oa * (1 - oa) / n) if n else float("nan")
    per_class = []
    for i, c in enumerate(labels):
        pa, ua = m["pa"][i], m["ua"][i]
        f1 = (2 * pa * ua / (pa + ua)) if (np.isfinite(pa) and np.isfinite(ua) and (pa + ua) > 0) else float("nan")
        per_class.append({
            "code": c, "class": names.get(c, str(c)),
            "reference_pixels": int(m["row"][i]), "mapped_pixels": int(m["col"][i]), "correct": int(cm[i, i]),
            "producers_accuracy": _f(pa), "users_accuracy": _f(ua),
            "omission_error": _f(1 - pa), "commission_error": _f(1 - ua), "f1": _f(f1),
        })
    return {
        "labels": labels,
        "names": [names.get(c, str(c)) for c in labels],
        "matrix": cm.tolist(),
        "matrix_note": "Qatorlar — reference (ground truth), ustunlar — klassifikatsiya natijasi (map)",
        "row_totals": [int(x) for x in m["row"]],
        "col_totals": [int(x) for x in m["col"]],
        "n": n,
        "overall_accuracy": _f(oa),
        "overall_accuracy_ci95": _f(ci),
        "expected_agreement": _f(m["pe"]),
        "kappa": _f(m["kappa"]),
        "producers_accuracy": {names.get(c, str(c)): _f(m["pa"][i]) for i, c in enumerate(labels)},
        "users_accuracy": {names.get(c, str(c)): _f(m["ua"][i]) for i, c in enumerate(labels)},
        "per_class": per_class,
        "formulas": {
            "OA": "OA = Σ n_ii / N",
            "PA": "PA_i = n_ii / n_i+ (qator yig'indisi); omission xatosi = 1 − PA_i",
            "UA": "UA_i = n_ii / n_+i (ustun yig'indisi); commission xatosi = 1 − UA_i",
            "Kappa": "κ = (OA − Pe) / (1 − Pe),  Pe = Σ (n_i+ · n_+i) / N²",
        },
    }
