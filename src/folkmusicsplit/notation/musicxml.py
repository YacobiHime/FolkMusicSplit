"""TaikoScore から打楽器用五線譜の MusicXML を生成する。"""
from __future__ import annotations

import html
from typing import Sequence

from ..settings import catalog
from .events import Measure, TaikoScore

DIVISIONS = 4
TYPE = {
    1: ("16th", 0),
    2: ("eighth", 0),
    3: ("eighth", 1),
    4: ("quarter", 0),
    8: ("half", 0),
    16: ("whole", 0),
}


def beat_events(grid: str) -> list[tuple[str, int]]:
    """1拍（4文字の16分グリッド）を (種類, 16分単位の長さ) の列にする。"""
    on = [j for j, c in enumerate(grid) if c != "-"]
    if not on:
        return [("r", 4)]
    evs: list[tuple[str, int]] = []
    if on[0] == 3:
        evs.extend([("r", 2), ("r", 1)])
    elif on[0] > 0:
        evs.append(("r", on[0]))
    for a, bnext in zip(on, on[1:] + [4]):
        evs.append((grid[a], bnext - a))
    return evs


def beams_for(evs: list[tuple[str, int]]) -> dict[int, list[tuple[int, str]]]:
    """1拍内の音符列に連桁（1本目と2本目/フック）を割り当てる。"""
    notes = [i for i, (kind, dur) in enumerate(evs) if kind != "r" and dur < 4]
    beams: dict[int, list[tuple[int, str]]] = {i: [] for i in range(len(evs))}
    if len(notes) < 2:
        return beams

    for n, i in enumerate(notes):
        pos = "begin" if n == 0 else ("end" if n == len(notes) - 1 else "continue")
        beams[i].append((1, pos))

    n = 0
    while n < len(notes):
        i = notes[n]
        if evs[i][1] != 1:
            n += 1
            continue
        m = n
        while m + 1 < len(notes) and evs[notes[m + 1]][1] == 1 and notes[m + 1] == notes[m] + 1:
            m += 1
        if m > n:
            for r in range(n, m + 1):
                pos = "begin" if r == n else ("end" if r == m else "continue")
                beams[notes[r]].append((2, pos))
        else:
            beams[i].append((2, "forward hook" if n == 0 else "backward hook"))
        n = m + 1
    return beams


def format_time(sec: float) -> str:
    """秒数を `M:SS` 形式にする。"""
    s = max(0, int(sec))
    return f"{s // 60}:{s % 60:02d}"


def _staff_positions() -> dict[str, tuple[str, int]]:
    strokes = catalog()["taiko_strokes"]
    r = strokes["right"]["staff"]
    l = strokes["left"]["staff"]
    return {
        "C": (str(r["step"]), int(r["octave"])),
        "c": (str(r["step"]), int(r["octave"])),
        "A": (str(l["step"]), int(l["octave"])),
        "a": (str(l["step"]), int(l["octave"])),
    }


def _note_xml(
    ev: tuple[str, int],
    staff: dict[str, tuple[str, int]],
    beam: list[tuple[int, str]] | None = None,
    color: str | None = None,
) -> str:
    kind, dur = ev
    tname, dot = TYPE[dur]
    dots = "<dot/>" * dot
    if kind == "r":
        return f"<note><rest/><duration>{dur}</duration><voice>1</voice><type>{tname}</type>{dots}</note>"
    step, octave = staff[kind]
    par = ' parentheses="yes"' if kind.islower() else ""
    col = f' color="{color}"' if color else ""
    bx = "".join(f'<beam number="{num}">{val}</beam>' for num, val in (beam or []))
    return (
        f"<note{col}><unpitched><display-step>{step}</display-step><display-octave>{octave}</display-octave></unpitched>"
        f"<duration>{dur}</duration><voice>1</voice><type>{tname}</type>{dots}<stem>up</stem>"
        f"<notehead{col}{par}>normal</notehead>{bx}</note>"
    )


def measure_notes_xml(
    grids: Sequence[str],
    *,
    colors: dict[tuple[int, int], str] | None = None,
    staff: dict[str, tuple[str, int]] | None = None,
) -> str:
    """拍グリッドの列から 1 小節分の `<note>` 要素列を生成する。"""
    staff_map = staff or _staff_positions()
    if all(g == "----" for g in grids):
        return f'<note><rest measure="yes"/><duration>{len(grids) * DIVISIONS}</duration><voice>1</voice></note>'

    parts: list[str] = []
    bi = 0
    while bi < len(grids):
        if grids[bi] == "----" and bi % 2 == 0 and bi + 1 < len(grids) and grids[bi + 1] == "----":
            parts.append(_note_xml(("r", 8), staff_map))
            bi += 2
            continue
        evs = beat_events(grids[bi])
        beams = beams_for(evs)
        slot = 0
        for idx, ev in enumerate(evs):
            col = colors.get((bi, slot)) if (colors and ev[0] != "r") else None
            parts.append(_note_xml(ev, staff_map, beams[idx], color=col))
            slot += ev[1]
        bi += 1
    return "".join(parts)


def measure_xml(
    measure: Measure,
    *,
    first: bool = False,
    tempo_bpm: float | None = None,
    timestamp: str | None = None,
    staff: dict[str, tuple[str, int]] | None = None,
) -> str:
    """1 小節分の `<measure>` XML を返す。"""
    staff_map = staff or _staff_positions()
    parts = [f'<measure number="{measure.number}">']
    if first:
        parts.append(
            f"<attributes><divisions>{DIVISIONS}</divisions>"
            "<time><beats>4</beats><beat-type>4</beat-type></time>"
            "<clef><sign>percussion</sign></clef></attributes>"
        )
    if tempo_bpm is not None:
        bpm = round(tempo_bpm)
        parts.append(
            '<direction placement="above"><direction-type>'
            f'<words font-weight="bold">♩ ≈ {bpm}（平均）</words>'
            f'</direction-type><sound tempo="{bpm}"/></direction>'
        )
    if timestamp:
        parts.append(
            '<direction placement="above"><direction-type>'
            f'<words font-size="7">{html.escape(timestamp)}</words>'
            "</direction-type></direction>"
        )

    parts.append(measure_notes_xml([b.grid for b in measure.beats], staff=staff_map))
    parts.append("</measure>")
    return "".join(parts)


def build(score: TaikoScore, *, timestamp_measures: set[int] | None = None) -> str:
    """`TaikoScore` を MusicXML 3.1 文字列にする。"""
    staff = _staff_positions()
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<score-partwise version="3.1">',
        f"<work><work-title>{html.escape(score.title)}</work-title></work>",
        '<part-list><score-part id="P1"><part-name>太鼓</part-name></score-part></part-list>',
        '<part id="P1">',
    ]
    for i, measure in enumerate(score.measures):
        show_ts = (i % 4 == 0) if timestamp_measures is None else (i in timestamp_measures)
        ts = format_time(measure.beats[0].time) if show_ts else None
        out.append(
            measure_xml(
                measure,
                first=(i == 0),
                tempo_bpm=score.tempo_bpm if i == 0 else None,
                timestamp=ts,
                staff=staff,
            )
        )
    out.append("</part></score-partwise>")
    return "".join(out)
