"""打点の打ち方の判定: 縁打ち / 右の面 / 左の面。

1. 縁打ち: 打点の音量を2群に分け（1次元の 2-means）、群の差が min_gap_db 以上なら小さい方を縁打ちとする。
2. 面の左右（映像あり）: 打点のフレームで見えている面に接触あり → 見えている面、なし → 裏側の面。
   どちらとも言えない打点は、確実に判定できた打点で学習した音の分類器（共鳴の周波数と強さ）で決める。
3. 面の左右（映像なし）: 共鳴の周波数（約250Hz 付近）で2群に分け、高い方を no_video_higher_face の面とする。
"""
from __future__ import annotations

import numpy as np

OTHER = {"right": "left", "left": "right"}


def split_rim(level_db: np.ndarray, min_gap_db: float = 6.0) -> tuple[np.ndarray, dict]:
    """縁打ちかどうか（bool 配列）と、判定の情報。"""
    x = np.asarray(level_db, dtype=float)
    if len(x) < 4:
        return np.zeros(len(x), bool), {"gap_db": None, "threshold_db": None}
    lo, hi = np.percentile(x, 10), np.percentile(x, 90)
    for _ in range(50):
        thr = (lo + hi) / 2
        a, b = x[x < thr], x[x >= thr]
        if len(a) == 0 or len(b) == 0:
            break
        nlo, nhi = a.mean(), b.mean()
        if abs(nlo - lo) < 1e-6 and abs(nhi - hi) < 1e-6:
            break
        lo, hi = nlo, nhi
    thr = (lo + hi) / 2
    gap = hi - lo
    if gap < min_gap_db:
        return np.zeros(len(x), bool), {"gap_db": round(float(gap), 1), "threshold_db": None}
    return x < thr, {"gap_db": round(float(gap), 1), "threshold_db": round(float(thr), 1)}


def _features(modes: np.ndarray, level_db: np.ndarray) -> np.ndarray:
    return np.column_stack([modes, level_db])


def classify_faces(modes: np.ndarray, level_db: np.ndarray, contact: np.ndarray | None,
                   visible_face: str, cfg: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """面の打点 → (kind 'right'/'left', 信頼度 0-1, 根拠 'video'/'video+audio'/'audio')。"""
    n = len(level_db)
    kind = np.empty(n, dtype=object)
    conf = np.zeros(n)
    source = np.empty(n, dtype=object)
    hidden = OTHER[visible_face]
    if contact is not None:
        vis = contact > cfg["contact"]
        hid = contact < cfg["no_contact"]
        kind[vis], kind[hid] = visible_face, hidden
        conf[vis | hid] = 0.95
        source[vis | hid] = "video"
        amb = ~(vis | hid)
        if amb.any():
            X = _features(modes, level_db)
            y = vis[vis | hid]
            if len(set(y.tolist())) == 2:
                from sklearn.linear_model import LogisticRegression
                from sklearn.pipeline import make_pipeline
                from sklearn.preprocessing import StandardScaler

                clf = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
                clf.fit(X[vis | hid], y)
                p = clf.predict_proba(X[amb])[:, 1]
                kind[amb] = np.where(p >= 0.5, visible_face, hidden)
                conf[amb] = np.maximum(p, 1 - p)
            else:
                kind[amb] = visible_face if y.all() else hidden
                conf[amb] = 0.5
            source[amb] = "video+audio"
        return kind, conf, source
    # 映像なし: 約250Hz 付近の共鳴の周波数で2群に分ける
    f3 = modes[:, 4]
    thr = np.median(f3)
    for _ in range(50):
        a, b = f3[f3 < thr], f3[f3 >= thr]
        if len(a) == 0 or len(b) == 0:
            break
        new = (a.mean() + b.mean()) / 2
        if abs(new - thr) < 1e-6:
            break
        thr = new
    higher = cfg.get("no_video_higher_face", "left")
    kind[:] = np.where(f3 >= thr, higher, OTHER[higher])
    conf[:] = 0.5
    source[:] = "audio"
    return kind, conf, source
