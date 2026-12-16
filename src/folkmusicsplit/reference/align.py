"""演奏の拍列と展開した参照楽譜の小節列を動的計画法で対応付ける。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Sequence

import numpy as np

from ..notation.events import Beat
from .musicxml_in import ReferenceScore

COST_SIDE = 0.6
COST_EXTRA = 1.0
COST_RECOVERED_EXTRA = 0.5
COST_MISSED = 1.0
COST_REPEAT = 1.5
COST_JUMP = 4.0
COST_FROM_FREE = 1.0
_INF = 1e9


@dataclass(frozen=True)
class AlignedSegment:
    """演奏の連続する拍区間と、対応する参照楽譜の小節（または対応なし）。"""

    kind: Literal["ref", "free"]
    beats: tuple[Beat, ...]
    ref_measure_idx: int | None = None
    unfolded_pos: int | None = None
    start_beat: int = 0


def beat_cost(perf_grid: str, ref_grid: str) -> float:
    """1 拍（16 分×4）における演奏と楽譜の不一致費用。"""
    c = 0.0
    for x, y in zip(perf_grid, ref_grid):
        xu = x.upper()
        if xu == y:
            continue
        if x != "-" and y != "-":
            c += COST_SIDE
        elif x != "-" and y == "-":
            c += COST_RECOVERED_EXTRA if x.islower() else COST_EXTRA
        else:
            c += COST_MISSED
    return c


def free_cost(perf_grid: str) -> float:
    """対応なしの拍に割り当てるときの費用。"""
    return 0.7 * sum(c != "-" for c in perf_grid) + 0.6


def _coalesce_free(segs: list[AlignedSegment]) -> list[AlignedSegment]:
    out: list[AlignedSegment] = []
    buf: list[Beat] = []
    for s in segs:
        if s.kind == "free":
            buf.extend(s.beats)
            continue
        if buf:
            for a in range(0, len(buf), 4):
                out.append(AlignedSegment(kind="free", beats=tuple(buf[a : a + 4])))
            buf.clear()
        out.append(s)
    if buf:
        for a in range(0, len(buf), 4):
            out.append(AlignedSegment(kind="free", beats=tuple(buf[a : a + 4])))
    return out


def align(
    perf_beats: Sequence[Beat],
    ref: ReferenceScore,
    unfolded: Sequence[int],
) -> tuple[list[AlignedSegment], float]:
    """動的計画法で演奏拍列を `unfolded` に対応付け、(セグメント列, 総費用) を返す。"""
    nb = len(perf_beats)
    if nb == 0:
        return [], 0.0
    if not unfolded:
        return _coalesce_free([AlignedSegment(kind="free", beats=tuple(perf_beats))]), float(
            sum(free_cost(b.grid) for b in perf_beats)
        )

    states: list[tuple[int, int, str]] = []
    starts: list[int] = []
    ends: list[int] = []
    for u, m_idx in enumerate(unfolded):
        bgrids = ref.measures[m_idx].beats_grid
        starts.append(len(states))
        for j, rgrid in enumerate(bgrids):
            states.append((u, j, rgrid))
        ends.append(len(states) - 1)

    free_state = len(states)
    ns = free_state + 1
    end_and_free = np.array(ends + [free_state], dtype=int)
    starts_arr = np.array(starts, dtype=int)
    ends_arr = np.array(ends, dtype=int)
    cont_dst = np.array([k for k, (_, j, _) in enumerate(states) if j > 0], dtype=int)
    cont_src = cont_dst - 1

    # 放出費用テーブル (NB, NS)
    ref_grids = [s[2] for s in states]
    em = np.empty((nb, ns), dtype=float)
    for i, b in enumerate(perf_beats):
        pg = b.grid
        for k, rg in enumerate(ref_grids):
            em[i, k] = beat_cost(pg, rg)
        em[i, free_state] = free_cost(pg)

    dp = np.full((nb, ns), _INF, dtype=float)
    bp = np.zeros((nb, ns), dtype=int)
    dp[0] = em[0] + COST_JUMP
    dp[0, starts[0]] = em[0, starts[0]]
    dp[0, free_state] = em[0, free_state]

    for i in range(1, nb):
        prev = dp[i - 1]
        best_end_pos = int(np.argmin(prev[end_and_free]))
        arg_end = int(end_and_free[best_end_pos])
        best_end_val = float(prev[arg_end]) + COST_JUMP

        cand_cost = np.full(ns, _INF, dtype=float)
        cand_prev = np.zeros(ns, dtype=int)

        # 小節の途中（j > 0）は直前拍のみ
        if len(cont_dst):
            cand_cost[cont_dst] = prev[cont_src]
            cand_prev[cont_dst] = cont_src

        # 各小節の先頭拍（j == 0）
        cand_cost[starts_arr] = best_end_val
        cand_prev[starts_arr] = arg_end

        from_free_cost = float(prev[free_state]) + COST_FROM_FREE
        mask_free = from_free_cost < cand_cost[starts_arr]
        cand_cost[starts_arr[mask_free]] = from_free_cost
        cand_prev[starts_arr[mask_free]] = free_state

        rep_cost = prev[ends_arr] + COST_REPEAT
        mask_rep = rep_cost < cand_cost[starts_arr]
        cand_cost[starts_arr[mask_rep]] = rep_cost[mask_rep]
        cand_prev[starts_arr[mask_rep]] = ends_arr[mask_rep]

        if len(starts_arr) > 1:
            seq_cost = prev[ends_arr[:-1]]
            seq_dst = starts_arr[1:]
            mask_seq = seq_cost < cand_cost[seq_dst]
            cand_cost[seq_dst[mask_seq]] = seq_cost[mask_seq]
            cand_prev[seq_dst[mask_seq]] = ends_arr[:-1][mask_seq]

        # FREE 状態
        if prev[free_state] <= best_end_val:
            cand_cost[free_state] = prev[free_state]
            cand_prev[free_state] = free_state
        else:
            cand_cost[free_state] = best_end_val
            cand_prev[free_state] = arg_end

        dp[i] = cand_cost + em[i]
        bp[i] = cand_prev

    k = int(np.argmin(dp[-1]))
    total_cost = float(dp[-1, k])
    path = [k]
    for i in range(nb - 1, 0, -1):
        k = int(bp[i, k])
        path.append(k)
    path.reverse()

    segs: list[AlignedSegment] = []
    i = 0
    while i < nb:
        st = path[i]
        if st == free_state:
            j = i
            while j < nb and path[j] == free_state:
                j += 1
            segs.append(AlignedSegment(kind="free", beats=tuple(perf_beats[i:j])))
            i = j
            continue
        u = states[st][0]
        start_j = states[st][1]
        j = i + 1
        while j < nb and path[j] != free_state and states[path[j]][0] == u and states[path[j]][1] == states[path[j - 1]][1] + 1:
            j += 1
        segs.append(
            AlignedSegment(
                kind="ref",
                beats=tuple(perf_beats[i:j]),
                ref_measure_idx=unfolded[u],
                unfolded_pos=u,
                start_beat=start_j,
            )
        )
        i = j

    # 後処理: ほとんど休符の小節（楽譜音符 1 個以下）で次が直後の楽譜小節でないものは対応なしにする
    filtered: list[AlignedSegment] = []
    for idx, s in enumerate(segs):
        if s.kind == "ref" and s.ref_measure_idx is not None:
            ref_notes = sum(c != "-" for bg in ref.measures[s.ref_measure_idx].beats_grid for c in bg)
            if ref_notes <= 1:
                nxt = segs[idx + 1] if idx + 1 < len(segs) else None
                if nxt is None or nxt.kind != "ref" or nxt.ref_measure_idx != s.ref_measure_idx + 1:
                    filtered.append(AlignedSegment(kind="free", beats=s.beats))
                    continue
        filtered.append(s)

    return _coalesce_free(filtered), total_cost
