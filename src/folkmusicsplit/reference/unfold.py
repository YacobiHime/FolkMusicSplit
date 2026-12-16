"""参照楽譜の繰り返し・1番/2番括弧・D.S.・D.C.・Coda を展開して演奏順の列にする。"""
from __future__ import annotations

from .musicxml_in import ReferenceInputError, ReferenceScore


def _build_ending_table(ref: ReferenceScore) -> tuple[dict[int, tuple[int, ...]], dict[int, int], dict[int, int]]:
    """各小節の括弧番号、その括弧の終わり次の小節、同じ括弧グループの最大番号を返す。"""
    n = len(ref.measures)
    spans: list[tuple[int, int, tuple[int, ...]]] = []
    cur_start: int | None = None
    cur_nums: tuple[int, ...] = ()
    for i, m in enumerate(ref.measures):
        if m.ending_start:
            if cur_start is not None:
                spans.append((cur_start, i - 1, cur_nums))
            cur_start = i
            cur_nums = m.ending_start
        if cur_start is not None and m.ending_stop:
            spans.append((cur_start, i, cur_nums))
            cur_start = None
            cur_nums = ()
    if cur_start is not None:
        spans.append((cur_start, n - 1, cur_nums))

    # 連続する括弧区間（例: 1番括弧の直後に2番括弧）をグループ化して最大番号を求める
    groups: list[list[tuple[int, int, tuple[int, ...]]]] = []
    for sp in spans:
        if groups and sp[0] == groups[-1][-1][1] + 1:
            groups[-1].append(sp)
        else:
            groups.append([sp])

    ending_nums: dict[int, tuple[int, ...]] = {}
    ending_span_end: dict[int, int] = {}
    ending_group_max: dict[int, int] = {}
    for grp in groups:
        gmax = max(num for _, _, nums in grp for num in nums)
        for s, e, nums in grp:
            for idx in range(s, e + 1):
                ending_nums[idx] = nums
                ending_span_end[idx] = e + 1
                ending_group_max[idx] = gmax
    return ending_nums, ending_span_end, ending_group_max


def unfold(ref: ReferenceScore) -> list[int]:
    """参照楽譜を展開し、小節インデックス（0 始まり）の演奏順リストを返す。"""
    measures = ref.measures
    n = len(measures)
    if n == 0:
        return []

    segno_idx = next((m.index for m in measures if m.segno), 0)
    coda_idx = next((m.index for m in measures if m.coda), None)
    ending_nums, ending_span_end, ending_group_max = _build_ending_table(ref)

    order: list[int] = []
    i = 0
    after_jump = False
    jumped_dc_ds = False
    repeat_start = 0
    repeat_taken: set[int] = set()
    pass_num = 1
    max_steps = max(n * 12, 500)

    while 0 <= i < n and len(order) < max_steps:
        m = measures[i]
        if i in ending_nums:
            eff_pass = ending_group_max[i] if after_jump else pass_num
            if eff_pass not in ending_nums[i]:
                i = ending_span_end[i]
                continue

        if m.repeat_forward and not after_jump:
            repeat_start = i

        order.append(i)

        if after_jump and m.fine:
            break
        if after_jump and m.to_coda and coda_idx is not None:
            i = coda_idx
            continue
        if m.repeat_backward and not after_jump and i not in repeat_taken:
            repeat_taken.add(i)
            pass_num += 1
            i = repeat_start
            continue

        # 反復の最後の括弧を抜けたら反復状態をリセットする
        if i in ending_nums and m.ending_stop and ending_group_max[i] == max(ending_nums[i]):
            pass_num = 1
            repeat_start = 0
        elif m.repeat_backward and i in repeat_taken and not after_jump:
            pass_num = 1
            repeat_start = 0

        if not jumped_dc_ds and (m.dal_segno or m.da_capo):
            jumped_dc_ds = True
            after_jump = True
            pass_num = 1
            i = segno_idx if m.dal_segno else 0
            continue

        i += 1

    return order


def parse_order(spec: str, ref: ReferenceScore) -> list[int]:
    """`\"1-4,2-3,5\"` のような小節番号指定を 0 始まりインデックス列へ変換する。"""
    text = (spec or "").strip()
    if not text:
        raise ReferenceInputError("--order が空です")
    num_to_idx = {m.number: m.index for m in ref.measures}
    order: list[int] = []
    for raw in text.split(","):
        tok = raw.strip()
        if not tok:
            raise ReferenceInputError(f"--order の書式が不正です: {spec!r}")
        if "-" in tok:
            parts = tok.split("-")
            if len(parts) != 2:
                raise ReferenceInputError(f"--order の範囲指定が不正です: {tok!r}")
            a, b = parts[0].strip(), parts[1].strip()
            if a not in num_to_idx or b not in num_to_idx:
                raise ReferenceInputError(f"--order に存在しない小節番号があります: {tok!r}")
            ia, ib = num_to_idx[a], num_to_idx[b]
            if ia > ib:
                raise ReferenceInputError(f"--order の範囲が逆順です: {tok!r}")
            order.extend(range(ia, ib + 1))
        else:
            if tok not in num_to_idx:
                raise ReferenceInputError(f"--order に存在しない小節番号があります: {tok!r}")
            order.append(num_to_idx[tok])
    if not order:
        raise ReferenceInputError("--order の結果が空です")
    return order
