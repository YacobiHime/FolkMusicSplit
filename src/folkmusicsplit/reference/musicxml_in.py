"""参照楽譜（MusicXML）の読み込みと小節・拍・構造記号の抽出。"""
from __future__ import annotations

import copy
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from ..errors import InputError
from ..settings import catalog

_STEP_NUM = {"C": 0, "D": 1, "E": 2, "F": 3, "G": 4, "A": 5, "B": 6}
_RE_DS = re.compile(r"\bd\.?\s*s\.?\b|d\.s\.", re.IGNORECASE)
_RE_DC = re.compile(r"\bd\.?\s*c\.?\b|d\.c\.", re.IGNORECASE)
_RE_TO_CODA = re.compile(r"to\s*coda", re.IGNORECASE)
_RE_FINE = re.compile(r"\bfine\b", re.IGNORECASE)


class ReferenceInputError(InputError):
    """参照楽譜（MusicXML）の入力が欠けている、または不正。"""


@dataclass(frozen=True)
class RefMeasure:
    """参照楽譜の 1 小節分のデータ。"""

    index: int
    number: str
    beats: int
    beat_type: int
    divisions: int
    beats_grid: tuple[str, ...]
    repeat_forward: bool
    repeat_backward: bool
    ending_start: tuple[int, ...]
    ending_stop: bool
    segno: bool
    coda: bool
    dal_segno: bool
    da_capo: bool
    to_coda: bool
    fine: bool
    rehearsal: str | None
    xml_element: ET.Element


@dataclass(frozen=True)
class ReferenceScore:
    """参照楽譜全体。"""

    name: str
    title: str
    measures: tuple[RefMeasure, ...]
    warnings: tuple[str, ...]
    has_line_breaks: bool
    header_xml: dict[str, ET.Element | None]


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _strip_ns(el: ET.Element) -> ET.Element:
    out = copy.deepcopy(el)
    for node in out.iter():
        if "}" in node.tag:
            node.tag = _local(node.tag)
    return out


def _note_pitch_key(note: ET.Element) -> tuple[str, int] | None:
    if note.find("rest") is not None or note.find("grace") is not None:
        return None
    up = note.find("unpitched")
    if up is not None:
        step = up.findtext("display-step")
        octv = up.findtext("display-octave")
        if step and octv is not None:
            return (step.strip().upper(), int(octv))
    pi = note.find("pitch")
    if pi is not None:
        step = pi.findtext("step")
        octv = pi.findtext("octave")
        if step and octv is not None:
            return (step.strip().upper(), int(octv))
    return None


def _build_pitch_map(measures: list[ET.Element]) -> dict[tuple[str, int], str]:
    pitches: set[tuple[str, int]] = set()
    for m in measures:
        for n in m.findall("note"):
            k = _note_pitch_key(n)
            if k is not None:
                pitches.add(k)
    if len(pitches) >= 3:
        shown = ", ".join(f"{s}{o}" for s, o in sorted(pitches))
        raise ReferenceInputError(
            f"参照楽譜に 3 つ以上の譜表位置（{shown}）があります。太鼓の右・左の 2 音だけにしてください"
        )
    if len(pitches) == 2:
        lo, hi = sorted(pitches, key=lambda p: (p[1], _STEP_NUM.get(p[0], 0)))
        return {hi: "C", lo: "A"}
    if len(pitches) == 1:
        only = next(iter(pitches))
        left_staff = catalog()["taiko_strokes"]["left"]["staff"]
        left_key = (str(left_staff["step"]).upper(), int(left_staff["octave"]))
        return {only: "A" if only == left_key else "C"}
    return {}


def _is_tie_continuation(note: ET.Element) -> bool:
    types = {t.attrib.get("type") for t in note.findall("tie")}
    return "stop" in types and "start" not in types


def note_slots_in_measure(
    m_el: ET.Element,
    divisions: int,
    n_slots: int,
    *,
    warnings: list[str] | None = None,
    measure_num: str = "",
) -> list[tuple[ET.Element, int]]:
    """小節内の各打点 `<note>` 要素と 16 分スロット位置（0 始まり）の対応を返す。"""
    cur_div = divisions
    pos_div = 0
    last_note_pos = 0
    out: list[tuple[ET.Element, int]] = []
    warned_non_grid = False

    for child in m_el:
        tag = child.tag
        if tag == "attributes":
            d_txt = child.findtext("divisions")
            if d_txt is not None:
                cur_div = max(1, int(float(d_txt)))
        elif tag == "backup":
            d_txt = child.findtext("duration")
            if d_txt is not None:
                pos_div = max(0, pos_div - int(round(float(d_txt))))
        elif tag == "forward":
            d_txt = child.findtext("duration")
            if d_txt is not None:
                pos_div += int(round(float(d_txt)))
        elif tag == "note":
            if child.find("grace") is not None:
                continue
            d_txt = child.findtext("duration")
            dur = int(round(float(d_txt))) if d_txt is not None else cur_div
            if child.find("chord") is not None:
                note_pos = last_note_pos
            else:
                note_pos = pos_div
                last_note_pos = pos_div
                pos_div += dur

            if child.find("rest") is not None or _is_tie_continuation(child):
                continue

            exact = note_pos * 4 / cur_div
            slot = int(round(exact))
            if abs(exact - slot) > 1e-6 and not warned_non_grid:
                warned_non_grid = True
                if warnings is not None:
                    warnings.append(f"小節 {measure_num}: 16分グリッドに乗らない音価を丸めました")
            if 0 <= slot < n_slots:
                out.append((child, slot))
    return out


def _parse_nav_text(text: str) -> tuple[bool, bool, bool, bool]:
    ds = bool(_RE_DS.search(text))
    dc = bool(_RE_DC.search(text))
    tc = bool(_RE_TO_CODA.search(text))
    fn = bool(_RE_FINE.search(text))
    return ds, dc, tc, fn


def load(path: str | Path) -> ReferenceScore:
    """MusicXML ファイルを読み込み `ReferenceScore` を返す。"""
    p = Path(path)
    if not p.is_file():
        raise ReferenceInputError(f"参照楽譜が見つかりません: {p}")
    try:
        tree = ET.parse(p)
    except (ET.ParseError, OSError) as e:
        raise ReferenceInputError(f"参照楽譜を読めません: {e}") from e

    root = _strip_ns(tree.getroot())
    if root.tag != "score-partwise":
        raise ReferenceInputError(f"score-partwise 形式の MusicXML のみ対応しています（{root.tag}）")

    part = root.find("part")
    if part is None:
        raise ReferenceInputError("参照楽譜に <part> がありません")
    raw_measures = part.findall("measure")
    if not raw_measures:
        raise ReferenceInputError("参照楽譜に <measure> がありません")

    pitch_map = _build_pitch_map(raw_measures)
    warnings: list[str] = []
    measures: list[RefMeasure] = []
    cur_div = 1
    cur_beats = 4
    cur_btype = 4
    has_line_breaks = False

    for idx, m_el in enumerate(raw_measures):
        num = m_el.attrib.get("number") or str(idx + 1)
        m_div = cur_div
        attr = m_el.find("attributes")
        if attr is not None:
            d_txt = attr.findtext("divisions")
            if d_txt is not None:
                cur_div = max(1, int(float(d_txt)))
            t_el = attr.find("time")
            if t_el is not None:
                b_txt = t_el.findtext("beats")
                bt_txt = t_el.findtext("beat-type")
                if b_txt and bt_txt:
                    cur_beats = int(b_txt)
                    cur_btype = int(bt_txt)

        if m_el.find("print") is not None:
            pr = m_el.find("print")
            if pr is not None and (pr.attrib.get("new-system") == "yes" or pr.attrib.get("new-page") == "yes"):
                has_line_breaks = True

        exact_slots = cur_beats * 16 / cur_btype
        n_slots = max(4, ((int(round(exact_slots)) + 3) // 4) * 4)
        grid = ["-"] * n_slots
        for n_el, slot in note_slots_in_measure(m_el, m_div, n_slots, warnings=warnings, measure_num=num):
            pk = _note_pitch_key(n_el)
            if pk is not None and pk in pitch_map:
                grid[slot] = pitch_map[pk]

        # 小節全体の divisions を最終値へ更新しておく
        for sub_attr in m_el.findall("attributes"):
            d_txt = sub_attr.findtext("divisions")
            if d_txt is not None:
                cur_div = max(1, int(float(d_txt)))

        rep_fwd = rep_bwd = False
        end_start: list[int] = []
        end_stop = False
        for bar in m_el.findall("barline"):
            rep = bar.find("repeat")
            if rep is not None:
                d = rep.attrib.get("direction", "")
                if d == "forward":
                    rep_fwd = True
                elif d == "backward":
                    rep_bwd = True
            end = bar.find("ending")
            if end is not None:
                etype = end.attrib.get("type", "")
                nums = [int(x) for x in re.findall(r"\d+", end.attrib.get("number", ""))]
                if etype == "start":
                    end_start.extend(nums or [1])
                elif etype in ("stop", "discontinue"):
                    end_stop = True

        segno = coda = ds = dc = tc = fine = False
        rehearsal: str | None = None
        for d_el in m_el.findall("direction"):
            dt = d_el.find("direction-type")
            if dt is not None:
                if dt.find("segno") is not None:
                    segno = True
                if dt.find("coda") is not None:
                    coda = True
                reh = dt.find("rehearsal")
                if reh is not None and (reh.text or "").strip():
                    rehearsal = (reh.text or "").strip()
                for w in dt.findall("words"):
                    w_ds, w_dc, w_tc, w_fn = _parse_nav_text(w.text or "")
                    ds = ds or w_ds
                    dc = dc or w_dc
                    tc = tc or w_tc
                    fine = fine or w_fn
            snd = d_el.find("sound")
            if snd is not None:
                if "segno" in snd.attrib:
                    segno = True
                if "coda" in snd.attrib:
                    coda = True
                if "dalsegno" in snd.attrib:
                    ds = True
                if "dacapo" in snd.attrib:
                    dc = True
                if "tocoda" in snd.attrib:
                    tc = True
                if "fine" in snd.attrib:
                    fine = True

        beats_grid = tuple("".join(grid[k * 4 : (k + 1) * 4]) for k in range(n_slots // 4))
        measures.append(
            RefMeasure(
                index=idx,
                number=num,
                beats=cur_beats,
                beat_type=cur_btype,
                divisions=m_div,
                beats_grid=beats_grid,
                repeat_forward=rep_fwd,
                repeat_backward=rep_bwd,
                ending_start=tuple(sorted(set(end_start))),
                ending_stop=end_stop,
                segno=segno,
                coda=coda,
                dal_segno=ds,
                da_capo=dc,
                to_coda=tc,
                fine=fine,
                rehearsal=rehearsal,
                xml_element=copy.deepcopy(m_el),
            )
        )

    title_txt = (root.findtext("work/work-title") or "").strip() or p.stem
    header_xml = {
        "work": copy.deepcopy(root.find("work")),
        "identification": copy.deepcopy(root.find("identification")),
    }
    return ReferenceScore(
        name=p.name,
        title=title_txt,
        measures=tuple(measures),
        warnings=tuple(warnings),
        has_line_breaks=has_line_breaks,
        header_xml=header_xml,
    )
