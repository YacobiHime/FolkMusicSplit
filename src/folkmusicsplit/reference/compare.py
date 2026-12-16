"""参照楽譜との一致率集計・比較 MusicXML・楽譜形式 MusicXML の生成。"""
from __future__ import annotations

import copy
import html
import xml.etree.ElementTree as ET
from collections import Counter
from typing import Sequence

from ..notation.events import Beat, TaikoScore
from ..notation.musicxml import DIVISIONS, format_time, measure_notes_xml
from .align import AlignedSegment
from .musicxml_in import ReferenceScore, note_slots_in_measure

COLOR_EXTRA = "#d00000"
COLOR_SIDE = "#e07000"
COLOR_MISSED = "#0050d0"

FOOTNOTE_COMPARE = (
    "上段＝参照楽譜、下段＝演奏の採譜。上の線＝右の面、下の線＝左の面。縁打ちは省略。括弧付き＝映像と音から補った打点",
    "色：赤＝楽譜にない打点　橙＝左右が逆　青＝演奏されなかった音",
)
FOOTNOTE_SCORE_FORMAT = (
    "参照楽譜と同じ体裁で演奏を記載。上の線＝右の面、下の線＝左の面。縁打ちは省略。括弧付き＝映像と音から補った打点",
    "*N通り＝演奏した回ごとに形が違った小節（一番多かった形を記載。演奏のみの区間は後ろに時刻付きで記載）",
)
FOOTNOTE_COMPARE_SCORE_FORMAT = (
    "上段＝参照楽譜、下段＝演奏の採譜（楽譜の体裁）。上の線＝右の面、下の線＝左の面。縁打ちは省略。括弧付き＝補った打点",
    "色：赤＝楽譜にない打点　橙＝左右が逆　青＝演奏されなかった音　*N通り＝回ごとに形が違った小節（最多の形を表示）",
)


def _section_map(ref: ReferenceScore) -> dict[int, str]:
    cur = ""
    out: dict[int, str] = {}
    for m in ref.measures:
        if m.rehearsal:
            cur = m.rehearsal
        out[m.index] = cur
    return out


def compute_metrics(
    segments: Sequence[AlignedSegment],
    ref: ReferenceScore,
    *,
    include_recovered: bool,
    section_filter: str | None = None,
) -> dict:
    """対応付いた小節について再現率・適合率・左右一致・楽譜どおりを計算する。"""
    sec_of = _section_map(ref)
    ref_notes = perf_notes = pos_match = exact_match = side_mismatch = extra = missed = 0

    for s in segments:
        if s.kind != "ref" or s.ref_measure_idx is None:
            continue
        if section_filter is not None and sec_of.get(s.ref_measure_idx, "") != section_filter:
            continue
        rm = ref.measures[s.ref_measure_idx]
        for bi, pb in enumerate(s.beats):
            ridx = s.start_beat + bi
            rgrid = rm.beats_grid[ridx] if ridx < len(rm.beats_grid) else "----"
            for x, y in zip(pb.grid, rgrid):
                p = "-" if (not include_recovered and x.islower()) else x.upper()
                if y != "-":
                    ref_notes += 1
                if p != "-":
                    perf_notes += 1
                if y != "-" and p != "-":
                    pos_match += 1
                    if p == y:
                        exact_match += 1
                    else:
                        side_mismatch += 1
                elif p != "-" and y == "-":
                    extra += 1
                elif y != "-" and p == "-":
                    missed += 1

    return {
        "ref_notes": ref_notes,
        "perf_notes": perf_notes,
        "pos_match": pos_match,
        "exact_match": exact_match,
        "side_mismatch": side_mismatch,
        "extra": extra,
        "missed": missed,
        "recall": round(pos_match / ref_notes, 4) if ref_notes else 0.0,
        "precision": round(pos_match / perf_notes, 4) if perf_notes else 0.0,
        "side_accuracy": round(exact_match / pos_match, 4) if pos_match else 0.0,
        "exact_rate": round(exact_match / ref_notes, 4) if ref_notes else 0.0,
    }


def build_compare_json(
    ref: ReferenceScore,
    unfolded: Sequence[int],
    segments: Sequence[AlignedSegment],
    total_cost: float,
    *,
    unfold_mode: str = "auto",
) -> dict:
    """`compare.json` 用の辞書を作る。"""
    sec_of = _section_map(ref)
    sec_names: list[str] = []
    for m in ref.measures:
        nm = sec_of[m.index]
        if nm and nm not in sec_names:
            sec_names.append(nm)

    sections = {}
    for nm in sec_names:
        sections[nm] = {
            "with_recovered": compute_metrics(segments, ref, include_recovered=True, section_filter=nm),
            "without_recovered": compute_metrics(segments, ref, include_recovered=False, section_filter=nm),
        }

    seg_rows = []
    for s in segments:
        t0 = round(s.beats[0].time, 3) if s.beats else 0.0
        if s.kind == "ref" and s.ref_measure_idx is not None:
            rm = ref.measures[s.ref_measure_idx]
            seg_rows.append(
                {
                    "kind": "ref",
                    "measure": rm.number,
                    "measure_index": s.ref_measure_idx,
                    "unfolded_pos": s.unfolded_pos,
                    "start_beat": s.start_beat,
                    "time_s": t0,
                    "perf_beats": [b.grid for b in s.beats],
                    "ref_beats": list(rm.beats_grid[s.start_beat : s.start_beat + len(s.beats)]),
                }
            )
        else:
            seg_rows.append(
                {
                    "kind": "free",
                    "measure": None,
                    "measure_index": None,
                    "unfolded_pos": None,
                    "start_beat": 0,
                    "time_s": t0,
                    "perf_beats": [b.grid for b in s.beats],
                    "ref_beats": None,
                }
            )

    return {
        "schema": "folkmusicsplit.compare/1",
        "reference": {
            "name": ref.name,
            "measures": len(ref.measures),
            "unfold_mode": unfold_mode,
            "unfolded_measures": [ref.measures[i].number for i in unfolded],
        },
        "warnings": list(ref.warnings),
        "summary": {
            "total_cost": round(total_cost, 3),
            "matched_segments": sum(1 for s in segments if s.kind == "ref"),
            "free_segments": sum(1 for s in segments if s.kind == "free"),
            "with_recovered": compute_metrics(segments, ref, include_recovered=True),
            "without_recovered": compute_metrics(segments, ref, include_recovered=False),
        },
        "sections": sections,
        "segments": seg_rows,
    }


def _segment_colors(perf_beats: Sequence[str], ref_beats: Sequence[str] | None) -> tuple[dict[tuple[int, int], str], dict[tuple[int, int], str]]:
    """(楽譜側の色, 演奏側の色) を `(bi, slot) -> hex` で返す。"""
    rc: dict[tuple[int, int], str] = {}
    pc: dict[tuple[int, int], str] = {}
    if ref_beats is None:
        for bi, pb in enumerate(perf_beats):
            for j, ch in enumerate(pb):
                if ch != "-":
                    pc[(bi, j)] = COLOR_EXTRA
        return rc, pc

    for bi, (pb, rb) in enumerate(zip(perf_beats, ref_beats)):
        for j, (x, y) in enumerate(zip(pb, rb)):
            xu = x.upper()
            if y != "-" and x == "-":
                rc[(bi, j)] = COLOR_MISSED
            elif y == "-" and x != "-":
                pc[(bi, j)] = COLOR_EXTRA
            elif y != "-" and xu != y:
                rc[(bi, j)] = COLOR_SIDE
                pc[(bi, j)] = COLOR_SIDE
    return rc, pc


def build_comparison_xml(
    score: TaikoScore,
    ref: ReferenceScore,
    segments: Sequence[AlignedSegment],
) -> str:
    """演奏順の 2 段比較 MusicXML（上段＝楽譜、下段＝演奏）を作る。"""
    sec_of = _section_map(ref)
    title = f"{score.title}（比較）"

    parts_xml: list[list[str]] = [[], []]
    prev_ts: int | None = None
    prev_sec = ""

    for n, seg in enumerate(segments):
        n_beats = len(seg.beats)
        ts = n_beats if n_beats != prev_ts else None
        prev_ts = n_beats

        perf_grids = [b.grid for b in seg.beats]
        if seg.kind == "ref" and seg.ref_measure_idx is not None:
            rm = ref.measures[seg.ref_measure_idx]
            ref_grids = list(rm.beats_grid[seg.start_beat : seg.start_beat + n_beats])
            if len(ref_grids) < n_beats:
                ref_grids.extend(["----"] * (n_beats - len(ref_grids)))
            label = f"{format_time(seg.beats[0].time)} 楽譜m{rm.number}"
            cur_sec = sec_of.get(seg.ref_measure_idx, "")
            reh = cur_sec if (cur_sec and cur_sec != prev_sec) else None
            prev_sec = cur_sec
        else:
            ref_grids = ["----"] * n_beats
            label = format_time(seg.beats[0].time) if n_beats <= 2 else f"{format_time(seg.beats[0].time)} 対応なし"
            reh = None

        rc, pc = _segment_colors(perf_grids, None if seg.kind == "free" else ref_grids)

        for pi, (grids, colors) in enumerate(((ref_grids, rc), (perf_grids, pc))):
            m_parts = [f'<measure number="{n + 1}">']
            if n == 0 or ts is not None:
                m_parts.append("<attributes>")
                if n == 0:
                    m_parts.append(f"<divisions>{DIVISIONS}</divisions>")
                if ts is not None:
                    m_parts.append(f"<time><beats>{ts}</beats><beat-type>4</beat-type></time>")
                if n == 0:
                    m_parts.append("<clef><sign>percussion</sign></clef>")
                m_parts.append("</attributes>")
            if n == 0 and pi == 0:
                bpm = round(score.tempo_bpm)
                m_parts.append(
                    '<direction placement="above"><direction-type>'
                    f'<words font-weight="bold">♩ ≈ {bpm}（平均）</words>'
                    f'</direction-type><sound tempo="{bpm}"/></direction>'
                )
            if pi == 0:
                if reh:
                    m_parts.append(
                        '<direction placement="above"><direction-type>'
                        f'<rehearsal enclosure="square" font-weight="bold">{html.escape(reh)}</rehearsal>'
                        "</direction-type></direction>"
                    )
                m_parts.append(
                    '<direction placement="above"><direction-type>'
                    f'<words font-size="7">{html.escape(label)}</words>'
                    "</direction-type></direction>"
                )
            m_parts.append(measure_notes_xml(grids, colors=colors))
            m_parts.append("</measure>")
            parts_xml[pi].append("".join(m_parts))

    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<score-partwise version="3.1">'
        f"<work><work-title>{html.escape(title)}</work-title></work>"
        '<part-list>'
        '<score-part id="P1"><part-name>楽譜</part-name></score-part>'
        '<score-part id="P2"><part-name>演奏</part-name></score-part>'
        "</part-list>"
        f'<part id="P1">{"".join(parts_xml[0])}</part>'
        f'<part id="P2">{"".join(parts_xml[1])}</part>'
        "</score-partwise>"
    )


def _representative_by_measure(ref: ReferenceScore, segments: Sequence[AlignedSegment]) -> dict[int, tuple[list[str], int, float | None]]:
    """参照小節ごとの (最多の演奏拍列, 種類数, 最初の時刻) を返す。"""
    occ: dict[int, list[AlignedSegment]] = {}
    for s in segments:
        if s.kind != "ref" or s.ref_measure_idx is None:
            continue
        rm = ref.measures[s.ref_measure_idx]
        if s.start_beat == 0 and len(s.beats) == len(rm.beats_grid):
            occ.setdefault(s.ref_measure_idx, []).append(s)

    out: dict[int, tuple[list[str], int, float | None]] = {}
    for m in ref.measures:
        items = occ.get(m.index, [])
        if not items:
            out[m.index] = (["----"] * len(m.beats_grid), 0, None)
            continue
        counts = Counter(tuple(b.grid for b in s.beats) for s in items)
        best_pat, _ = counts.most_common(1)[0]
        out[m.index] = (list(best_pat), len(counts), items[0].beats[0].time)
    return out


def _make_words_direction(text: str, *, place: str = "above", size: float = 8.0, bold: bool = False) -> ET.Element:
    d = ET.Element("direction", {"placement": place})
    dt = ET.SubElement(d, "direction-type")
    attrs = {"font-size": f"{size:g}"}
    if bold:
        attrs["font-weight"] = "bold"
    w = ET.SubElement(dt, "words", attrs)
    w.text = text
    return d


def _insert_before_notes(m_el: ET.Element, el: ET.Element) -> None:
    note_tags = {"note", "backup", "forward"}
    idx = next((i for i, ch in enumerate(m_el) if ch.tag in note_tags), None)
    if idx is None:
        idx = next((i for i, ch in enumerate(m_el) if ch.tag == "barline" and ch.attrib.get("location") == "right"), len(m_el))
    m_el.insert(idx, el)


def _replace_measure_notes(m_el: ET.Element, notes_xml: str, *, keep_divisions_4: bool, set_divisions_4: bool) -> None:
    """小節の `<note>`/`<backup>`/`<forward>` を `notes_xml` に差し替える。"""
    attr = m_el.find("attributes")
    if attr is not None:
        div_el = attr.find("divisions")
        if set_divisions_4:
            if div_el is None:
                div_el = ET.Element("divisions")
                attr.insert(0, div_el)
            div_el.text = str(DIVISIONS)
        elif not keep_divisions_4 and div_el is not None:
            attr.remove(div_el)
        if len(attr) == 0:
            m_el.remove(attr)

    new_notes = list(ET.fromstring(f"<root>{notes_xml}</root>"))
    children = list(m_el)
    note_tags = {"note", "backup", "forward"}
    first_note = next((i for i, ch in enumerate(children) if ch.tag in note_tags), None)
    barline_idx = next((i for i, ch in enumerate(children) if ch.tag == "barline" and ch.attrib.get("location") == "right"), len(children))
    insert_at = first_note if first_note is not None else barline_idx

    before = [ch for ch in children[:insert_at] if ch.tag not in note_tags]
    after = [ch for ch in children[insert_at:] if ch.tag not in note_tags]

    for ch in list(m_el):
        m_el.remove(ch)
    for ch in before:
        m_el.append(ch)
    for ch in new_notes:
        m_el.append(ch)
    for ch in after:
        m_el.append(ch)


def _strip_lyrics_from_measure(m_el: ET.Element) -> None:
    for n in m_el.findall("note"):
        for lyr in list(n.findall("lyric")):
            n.remove(lyr)


def _color_ref_measure_notes(m_el: ET.Element, divisions: int, n_slots: int, rc: dict[tuple[int, int], str]) -> None:
    for n_el, slot in note_slots_in_measure(m_el, divisions, n_slots):
        col = rc.get(divmod(slot, 4))
        if not col:
            continue
        n_el.set("color", col)
        nh = n_el.find("notehead")
        if nh is None:
            nh = ET.Element("notehead", {"color": col})
            nh.text = "normal"
            stem = n_el.find("stem")
            if stem is not None:
                idx = list(n_el).index(stem) + 1
                n_el.insert(idx, nh)
            else:
                n_el.append(nh)
        else:
            nh.set("color", col)


def _free_runs(segments: Sequence[AlignedSegment]) -> list[list[AlignedSegment]]:
    runs: list[list[AlignedSegment]] = []
    cur: list[AlignedSegment] = []
    for s in segments:
        if s.kind == "free":
            cur.append(s)
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    return runs


def _free_measure_element(
    number: str,
    grids: list[str],
    *,
    colors: dict[tuple[int, int], str] | None = None,
    new_system: bool = False,
    time_sig: bool = False,
    words: list[str] = (),
    rest_only_divisions: int | None = None,
    final_bar: bool = False,
) -> ET.Element:
    m_el = ET.Element("measure", {"number": number})
    if new_system:
        ET.SubElement(m_el, "print", {"new-system": "yes"})
    if time_sig:
        attr = ET.SubElement(m_el, "attributes")
        if rest_only_divisions is not None:
            d = ET.SubElement(attr, "divisions")
            d.text = str(rest_only_divisions)
        t = ET.SubElement(attr, "time")
        ET.SubElement(t, "beats").text = "4"
        ET.SubElement(t, "beat-type").text = "4"
    for w in words:
        m_el.append(_make_words_direction(w, size=7.5))
    if rest_only_divisions is not None:
        note = ET.SubElement(m_el, "note")
        ET.SubElement(note, "rest", {"measure": "yes"})
        ET.SubElement(note, "duration").text = str(4 * rest_only_divisions)
        ET.SubElement(note, "voice").text = "1"
    else:
        nxml = measure_notes_xml(grids, colors=colors)
        for ch in ET.fromstring(f"<root>{nxml}</root>"):
            m_el.append(ch)
    if final_bar:
        bl = ET.SubElement(m_el, "barline", {"location": "right"})
        ET.SubElement(bl, "bar-style").text = "light-heavy"
    return m_el


def _build_score_root(title: str, part_names: list[str]) -> tuple[ET.Element, list[ET.Element]]:
    root = ET.Element("score-partwise", {"version": "3.1"})
    work = ET.SubElement(root, "work")
    ET.SubElement(work, "work-title").text = title
    plist = ET.SubElement(root, "part-list")
    part_els: list[ET.Element] = []
    for i, nm in enumerate(part_names, start=1):
        pid = f"P{i}"
        sp = ET.SubElement(plist, "score-part", {"id": pid})
        ET.SubElement(sp, "part-name").text = nm
        part_els.append(ET.SubElement(root, "part", {"id": pid}))
    return root, part_els


def _pad_free_grids(beats: Sequence[Beat]) -> list[str]:
    grids = [b.grid for b in beats]
    while len(grids) < 4:
        grids.append("----")
    return grids[:4]


def _append_free_runs(
    part_els: list[ET.Element],
    runs: list[list[AlignedSegment]],
    *,
    last_beats: int,
    last_btype: int,
    two_staves: bool,
    ref_last_div: int,
) -> None:
    if not runs:
        return
    all_free = [(ri, si, seg) for ri, run in enumerate(runs) for si, seg in enumerate(run)]
    total = len(all_free)
    need_ts = (last_beats, last_btype) != (4, 4)

    for idx, (ri, si, seg) in enumerate(all_free):
        grids = _pad_free_grids(seg.beats)
        colors = {(bi, j): COLOR_EXTRA for bi, g in enumerate(grids) for j, ch in enumerate(g) if ch != "-"}
        words: list[str] = []
        if si == 0:
            t_str = format_time(seg.beats[0].time)
            words.append(f"演奏のみ {t_str}" if ri == 0 else t_str)
        new_sys = idx % 5 == 0
        is_last = idx == total - 1
        num = f"演{idx + 1}"

        if not two_staves:
            part_els[0].append(
                _free_measure_element(
                    num,
                    grids,
                    new_system=new_sys,
                    time_sig=(idx == 0 and need_ts),
                    words=words,
                    final_bar=is_last,
                )
            )
        else:
            part_els[0].append(
                _free_measure_element(
                    num,
                    grids,
                    new_system=new_sys,
                    time_sig=(idx == 0 and need_ts),
                    words=words,
                    rest_only_divisions=ref_last_div,
                    final_bar=is_last,
                )
            )
            part_els[1].append(
                _free_measure_element(
                    num,
                    grids,
                    colors=colors,
                    new_system=new_sys,
                    time_sig=(idx == 0 and need_ts),
                    final_bar=is_last,
                )
            )


def build_score_format_xml(
    score: TaikoScore,
    ref: ReferenceScore,
    segments: Sequence[AlignedSegment],
) -> str:
    """参照楽譜と同じ体裁の 1 段採譜 MusicXML を作る。"""
    rep = _representative_by_measure(ref, segments)
    runs = _free_runs(segments)
    root, [part_el] = _build_score_root(f"{score.title}（楽譜形式）", ["太鼓"])

    prev_unplayed = False
    for m in ref.measures:
        m_el = copy.deepcopy(m.xml_element)
        _strip_lyrics_from_measure(m_el)
        rep_beats, n_var, _ = rep[m.index]
        unplayed = n_var == 0
        if unplayed and not prev_unplayed:
            _insert_before_notes(m_el, _make_words_direction("（演奏なし）", size=7.5))
        prev_unplayed = unplayed
        if n_var > 1:
            _insert_before_notes(m_el, _make_words_direction(f"*{n_var}通り", size=7.5))
        nxml = measure_notes_xml(rep_beats)
        _replace_measure_notes(m_el, nxml, keep_divisions_4=(m.index == 0), set_divisions_4=(m.index == 0))
        if runs and m.index == len(ref.measures) - 1:
            # 後ろに演奏のみ区間が続く場合は終止線を二重線に緩める
            for bar in m_el.findall("barline"):
                bs = bar.find("bar-style")
                if bs is not None and bs.text == "light-heavy" and bar.find("repeat") is None:
                    bs.text = "light-light"
        part_el.append(m_el)

    last_m = ref.measures[-1]
    _append_free_runs(
        [part_el],
        runs,
        last_beats=last_m.beats,
        last_btype=last_m.beat_type,
        two_staves=False,
        ref_last_div=last_m.divisions,
    )
    return '<?xml version="1.0" encoding="UTF-8"?>' + ET.tostring(root, encoding="unicode")


def build_score_format_compare_xml(
    score: TaikoScore,
    ref: ReferenceScore,
    segments: Sequence[AlignedSegment],
) -> str:
    """参照楽譜と同じ体裁の 2 段比較 MusicXML（上段＝楽譜、下段＝演奏）を作る。"""
    rep = _representative_by_measure(ref, segments)
    runs = _free_runs(segments)
    root, [p1_el, p2_el] = _build_score_root(f"{score.title}（楽譜形式の比較）", ["楽譜", "演奏"])

    prev_unplayed = False
    for m in ref.measures:
        rep_beats, n_var, _ = rep[m.index]
        unplayed = n_var == 0
        if unplayed:
            rc, _ = _segment_colors(["----"] * len(m.beats_grid), m.beats_grid)
            pc: dict[tuple[int, int], str] = {}
        else:
            rc, pc = _segment_colors(rep_beats, m.beats_grid)

        # 上段（楽譜）: 元の音符・歌詞を保ち、色と *N通り / （演奏なし） を付ける
        m1 = copy.deepcopy(m.xml_element)
        _color_ref_measure_notes(m1, m.divisions, len(m.beats_grid) * 4, rc)
        if unplayed and not prev_unplayed:
            _insert_before_notes(m1, _make_words_direction("（演奏なし）", size=7.5))
        prev_unplayed = unplayed
        if n_var > 1:
            _insert_before_notes(m1, _make_words_direction(f"*{n_var}通り", size=7.5))
        # below の direction は下段の下へ移す
        moved_below: list[ET.Element] = []
        for d_el in list(m1.findall("direction")):
            if d_el.attrib.get("placement") == "below":
                moved_below.append(copy.deepcopy(d_el))
                m1.remove(d_el)

        # 下段（演奏）: 元の体裁を保ち、above の文字と歌詞を除き、音符を差し替える
        m2 = copy.deepcopy(m.xml_element)
        _strip_lyrics_from_measure(m2)
        for d_el in list(m2.findall("direction")):
            if d_el.attrib.get("placement") != "below":
                m2.remove(d_el)
        if moved_below and not m2.findall("direction"):
            for bd in moved_below:
                m2.insert(0, bd)

        nxml = measure_notes_xml(rep_beats, colors=pc)
        _replace_measure_notes(m2, nxml, keep_divisions_4=(m.index == 0), set_divisions_4=(m.index == 0))

        if runs and m.index == len(ref.measures) - 1:
            for m_el in (m1, m2):
                for bar in m_el.findall("barline"):
                    bs = bar.find("bar-style")
                    if bs is not None and bs.text == "light-heavy" and bar.find("repeat") is None:
                        bs.text = "light-light"

        p1_el.append(m1)
        p2_el.append(m2)

    last_m = ref.measures[-1]
    _append_free_runs(
        [p1_el, p2_el],
        runs,
        last_beats=last_m.beats,
        last_btype=last_m.beat_type,
        two_staves=True,
        ref_last_div=last_m.divisions,
    )
    return '<?xml version="1.0" encoding="UTF-8"?>' + ET.tostring(root, encoding="unicode")
