"""参照楽譜（MusicXML）との対応付け・比較・楽譜形式出力。"""
from __future__ import annotations

import json
from pathlib import Path

from ..notation import render
from ..notation.events import Beat, NotationInputError, TaikoScore
from . import align, compare, musicxml_in, unfold
from .musicxml_in import ReferenceInputError


def _face_beat_slice(score: TaikoScore) -> list[Beat]:
    """面打ち（右/左、補正含む）が存在する最初の拍から最後の拍までを返す。"""
    beats = [b for m in score.measures for b in m.beats]
    face_idx = [i for i, b in enumerate(beats) if any(c != "-" for c in b.grid)]
    if not face_idx:
        raise NotationInputError("比較対象の面打ち（右・左）がありません")
    return beats[face_idx[0] : face_idx[-1] + 1]


def run(
    out_dir: str | Path,
    ref_path: str | Path,
    taiko_score: TaikoScore,
    *,
    order: str | None = None,
    progress=None,
) -> dict:
    """`taiko_score` と参照楽譜 `ref_path` を比べ、`out_dir/score/` に比較・楽譜形式ファイルを書き出す。"""
    emit = progress or (lambda e: None)
    score_dir = Path(out_dir) / "score"
    score_dir.mkdir(parents=True, exist_ok=True)

    emit({"step": "reference.align", "status": "start"})
    ref = musicxml_in.load(ref_path)
    perf_beats = _face_beat_slice(taiko_score)
    if order is not None:
        unfolded = unfold.parse_order(order, ref)
        unfold_mode = "explicit"
    else:
        unfolded = unfold.unfold(ref)
        unfold_mode = "auto"
    segments, total_cost = align.align(perf_beats, ref, unfolded)

    cmp_doc = compare.build_compare_json(ref, unfolded, segments, total_cost, unfold_mode=unfold_mode)
    cmp_json_path = score_dir / "compare.json"
    cmp_json_path.write_text(json.dumps(cmp_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    emit({"step": "reference.compare_pdf", "status": "start"})
    cmp_xml = compare.build_comparison_xml(taiko_score, ref, segments)
    cmp_pdf_path = score_dir / "compare.pdf"
    cmp_pages = render.to_pdf(
        cmp_xml,
        cmp_pdf_path,
        footnote=compare.FOOTNOTE_COMPARE,
        options={"scale": 40, "spacingSystem": 12, "pageMarginBottom": 150, "spacingNonLinear": 0.55, "spacingLinear": 0.3},
    )

    emit({"step": "reference.score_format", "status": "start"})
    sf_opts = {
        "scale": 40,
        "breaks": "line" if ref.has_line_breaks else "auto",
        "spacingSystem": 14,
        "pageMarginBottom": 150,
        "spacingNonLinear": 0.55,
        "spacingLinear": 0.3,
    }
    sf_xml = compare.build_score_format_xml(taiko_score, ref, segments)
    sf_xml_path = score_dir / "taiko_score_format.musicxml"
    sf_xml_path.write_text(sf_xml, encoding="utf-8")
    sf_pdf_path = score_dir / "taiko_score_format.pdf"
    sf_pages = render.to_pdf(sf_xml, sf_pdf_path, footnote=compare.FOOTNOTE_SCORE_FORMAT, options=sf_opts)

    sf_cmp_xml = compare.build_score_format_compare_xml(taiko_score, ref, segments)
    sf_cmp_pdf_path = score_dir / "compare_score_format.pdf"
    sf_cmp_pages = render.to_pdf(
        sf_cmp_xml,
        sf_cmp_pdf_path,
        footnote=compare.FOOTNOTE_COMPARE_SCORE_FORMAT,
        options=sf_opts,
    )

    emit({"step": "reference", "status": "done", "exact_rate": cmp_doc["summary"]["with_recovered"]["exact_rate"]})
    return {
        "compare_json": str(cmp_json_path),
        "compare_pdf": str(cmp_pdf_path),
        "compare_pages": cmp_pages,
        "score_format_musicxml": str(sf_xml_path),
        "score_format_pdf": str(sf_pdf_path),
        "score_format_pages": sf_pages,
        "compare_score_format_pdf": str(sf_cmp_pdf_path),
        "compare_score_format_pages": sf_cmp_pages,
        "summary": cmp_doc["summary"],
        "warnings": list(ref.warnings),
    }


__all__ = ["ReferenceInputError", "run"]
