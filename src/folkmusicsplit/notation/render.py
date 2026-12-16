"""MusicXML を verovio で SVG にし、cairosvg と pymupdf で A4 PDF を作る。"""
from __future__ import annotations

import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Sequence

import cairosvg
import pymupdf
import verovio

FOOTNOTE = "上の線＝右の面、下の線＝左の面。縁打ちは省略。括弧付き＝映像と音から補った打点"
A4_PX = (793.7, 1122.5)  # 96dpi における A4（210mm × 297mm）

VEROVIO_OPTIONS = {
    "pageWidth": 2100,
    "pageHeight": 2970,
    "scale": 45,
    "adjustPageHeight": False,
    "breaks": "auto",
    "footer": "none",
    "header": "auto",
    "pageMarginBottom": 140,
    "pageMarginTop": 60,
    "spacingSystem": 12,
    "mmOutput": False,
    "svgViewBox": True,
}

_SVG_NS = {"svg": "http://www.w3.org/2000/svg"}


def _make_toolkit(xml: str, options: dict | None = None) -> verovio.toolkit:
    tk = verovio.toolkit()
    tk.setOptions({**VEROVIO_OPTIONS, **(options or {})})
    tk.loadData(xml)
    return tk


def _find_cjk_font() -> str | None:
    try:
        res = subprocess.run(
            ["fc-match", "-f", "%{file}", "Noto Sans CJK JP"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    path = res.stdout.strip()
    if res.returncode == 0 and path and Path(path).is_file():
        return path
    return None


def system_start_measures(xml: str, *, options: dict | None = None) -> set[int]:
    """verovio が組んだ各段の先頭小節番号（0 始まり）の集合を返す。"""
    tk = _make_toolkit(xml, options)
    starts: set[int] = set()
    idx = 0
    for page in range(1, tk.getPageCount() + 1):
        root = ET.fromstring(tk.renderToSVG(page))
        for sys_g in root.findall('.//svg:g[@class="system"]', _SVG_NS):
            measures = sys_g.findall('.//svg:g[@class="measure"]', _SVG_NS)
            if measures:
                starts.add(idx)
                idx += len(measures)
    return starts


def to_pdf(
    xml: str,
    path: str | Path,
    *,
    footnote: str | Sequence[str] | None = FOOTNOTE,
    options: dict | None = None,
) -> int:
    """MusicXML 文字列から PDF を書き出し、ページ数を返す。"""
    tk = _make_toolkit(xml, options)
    doc = pymupdf.open()
    for page in range(1, tk.getPageCount() + 1):
        svg = tk.renderToSVG(page)
        svg = re.sub(r'font-family="[^"]*Times[^"]*"', 'font-family="Noto Sans CJK JP"', svg)
        pdf_bytes = cairosvg.svg2pdf(
            bytestring=svg.encode("utf-8"),
            output_width=A4_PX[0],
            output_height=A4_PX[1],
        )
        with pymupdf.open("pdf", pdf_bytes) as page_pdf:
            doc.insert_pdf(page_pdf)

    if footnote and doc.page_count > 0:
        lines = [footnote] if isinstance(footnote, str) else [ln for ln in footnote if ln]
        if lines:
            font_path = _find_cjk_font()
            pg = doc[0]
            base_y = 822 if len(lines) == 1 else 826 - 10 * (len(lines) - 1)
            size = 7.5 if len(lines) == 1 else 6.5
            for i, line in enumerate(lines):
                y = base_y + i * 10
                if font_path:
                    pg.insert_text((40, y), line, fontsize=size, fontname="cjk", fontfile=font_path)
                else:
                    pg.insert_text((40, y), line, fontsize=size, fontname="japan")

    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    page_count = doc.page_count
    doc.close()
    return page_count
