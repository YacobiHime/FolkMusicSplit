"""楽譜化: events.json → MIDI・MusicXML・PDF。"""
from __future__ import annotations

from pathlib import Path

from . import events, midi, musicxml, render
from .events import NotationInputError


def score(
    out_dir: str | Path,
    *,
    title: str | None = None,
    reference: str | Path | None = None,
    order: str | None = None,
    progress=None,
) -> dict:
    """`out_dir/events.json` から `out_dir/score/taiko.{mid,musicxml,pdf}` を作る。
    `reference` があれば参照楽譜との対応付け・比較・楽譜形式の PDF も書き出す。"""
    if order is not None and reference is None:
        raise NotationInputError("--order は --reference と一緒に指定します")
    emit = progress or (lambda e: None)
    data = events.load(out_dir, title=title)
    score_dir = Path(out_dir) / "score"
    score_dir.mkdir(parents=True, exist_ok=True)

    mid_path = score_dir / "taiko.mid"
    xml_path = score_dir / "taiko.musicxml"
    pdf_path = score_dir / "taiko.pdf"

    emit({"step": "score.midi", "status": "start"})
    midi_counts = midi.write(data, mid_path)

    emit({"step": "score.musicxml", "status": "start"})
    xml0 = musicxml.build(data, timestamp_measures=set())
    starts = render.system_start_measures(xml0)
    xml = musicxml.build(data, timestamp_measures=starts)
    xml_path.write_text(xml, encoding="utf-8")

    emit({"step": "score.pdf", "status": "start"})
    pages = render.to_pdf(xml, pdf_path)

    out = {
        "midi": str(mid_path),
        "musicxml": str(xml_path),
        "pdf": str(pdf_path),
        "measures": len(data.measures),
        "pages": pages,
        "counts": data.counts,
        "midi_counts": midi_counts,
    }
    if reference is not None:
        from ..reference import run as run_reference

        out["reference"] = run_reference(out_dir, reference, data, order=order, progress=emit)

    emit({"step": "score", "status": "done", "measures": len(data.measures), "pages": pages})
    return out


__all__ = ["NotationInputError", "score"]
