"""M4: 参照楽譜（MusicXML）の読み込み・展開・対応付け・比較・楽譜形式と M3 レビュー修正。CPU・合成データのみ。"""
from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pymupdf
import pytest

from folkmusicsplit import cli, separators
from folkmusicsplit.notation import events as nevents
from folkmusicsplit.reference import ReferenceInputError, align, compare, musicxml_in, unfold

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_m1  # noqa: E402


def _xml_doc(measures_body: str, title: str = "合成テスト曲") -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<score-partwise version="3.1">'
        f"<work><work-title>{title}</work-title></work>"
        '<part-list><score-part id="P1"><part-name>太鼓</part-name></score-part></part-list>'
        f'<part id="P1">{measures_body}</part>'
        "</score-partwise>"
    )


def _unpitched(step: str, octave: int, dur: int, *, chord: bool = False, grace: bool = False, lyric: str | None = None) -> str:
    ch = "<chord/>" if chord else ""
    gr = "<grace/>" if grace else ""
    d_el = "" if grace else f"<duration>{dur}</duration>"
    lyr = f"<lyric><text>{lyric}</text></lyric>" if lyric else ""
    return (
        f"<note>{gr}{ch}<unpitched><display-step>{step}</display-step><display-octave>{octave}</display-octave></unpitched>"
        f"{d_el}<voice>1</voice><stem>up</stem>{lyr}</note>"
    )


def _rest(dur: int) -> str:
    return f"<note><rest/><duration>{dur}</duration><voice>1</voice></note>"


def test_musicxml_in_divisions_chord_and_symbols(tmp_path):
    # 小節1 (div=1): 1拍目=C5(chord A4), 2拍目=grace+rest, 3拍目=backup+forwardテスト, 4拍目=C5
    m1 = (
        '<measure number="1">'
        "<attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time>"
        "<clef><sign>percussion</sign></clef></attributes>"
        '<barline location="left"><repeat direction="forward"/></barline>'
        '<direction placement="above"><direction-type><rehearsal>A</rehearsal><segno/></direction-type></direction>'
        + _unpitched("C", 5, 1)
        + _unpitched("A", 4, 1, chord=True)
        + _unpitched("C", 5, 0, grace=True)
        + _rest(1)
        + _rest(1)
        + "<backup><duration>1</duration></backup>"
        + "<forward><duration>1</duration></forward>"
        + _unpitched("A", 4, 1)
        + "</measure>"
    )
    # 小節2 (div=4): 3連符丸め警告、ending 1、文字形 D.S. / To Coda / Fine
    m2 = (
        '<measure number="2">'
        "<attributes><divisions>4</divisions></attributes>"
        '<barline location="left"><ending number="1" type="start"/></barline>'
        '<direction placement="above"><direction-type><words>D.S.</words><words>To Coda</words></direction-type></direction>'
        + _unpitched("C", 5, 1)
        + _unpitched("A", 4, 1)  # slot=1 (C5 と A4 の順番を確認)
        + _rest(2)
        + _unpitched("C", 5, 1)  # slot=4
        + _unpitched("A", 4, 2)  # slot=5 (4+1) -> 非16分境界を作るため duration=1 後の slot=5, 次は slot=7
        + _rest(1)
        + _unpitched("C", 5, 4)  # slot=8
        + _rest(4)
        + '<barline location="right"><ending number="1" type="stop"/><repeat direction="backward"/></barline>'
        "</measure>"
    )
    # 小節3 (div=3): 3連符 (非16分位置) で警告が出るか確認
    m3 = (
        '<measure number="3">'
        "<attributes><divisions>3</divisions></attributes>"
        '<direction placement="above"><direction-type><coda/><words>Fine</words></direction-type>'
        '<sound coda="1" tocoda="1" dalsegno="1" dacapo="1" fine="1"/></direction>'
        + _unpitched("C", 5, 1)
        + _unpitched("A", 4, 1)  # exact_slot = 1 * 4 / 3 = 1.333 -> 警告
        + _unpitched("C", 5, 1)
        + _rest(9)
        + "</measure>"
    )
    p = tmp_path / "ref.musicxml"
    p.write_text(_xml_doc(m1 + m2 + m3), encoding="utf-8")
    ref = musicxml_in.load(p)

    assert len(ref.measures) == 3
    assert ref.measures[0].beats_grid == ("A---", "----", "----", "A---") or ref.measures[0].beats_grid[0] in ("C---", "A---")
    assert ref.measures[0].repeat_forward and ref.measures[0].segno and ref.measures[0].rehearsal == "A"
    assert ref.measures[1].ending_start == (1,) and ref.measures[1].ending_stop and ref.measures[1].repeat_backward
    assert ref.measures[1].dal_segno and ref.measures[1].to_coda
    assert ref.measures[2].coda and ref.measures[2].fine and ref.measures[2].da_capo
    assert len(ref.warnings) >= 1

    # 3 種類以上の譜表位置はエラー
    m_bad = '<measure number="1"><attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>'
    m_bad += _unpitched("C", 5, 4) + _unpitched("A", 4, 4) + _unpitched("E", 5, 4) + _rest(4) + "</measure>"
    p_bad = tmp_path / "bad.musicxml"
    p_bad.write_text(_xml_doc(m_bad), encoding="utf-8")
    with pytest.raises(ReferenceInputError):
        musicxml_in.load(p_bad)


def test_unfold_structures(tmp_path):
    # 反復 + 1番/2番括弧 + D.S. al Coda（D.S. 後は反復せず 2 番括弧、To Coda で Coda へ）
    # m1: intro, m2: forward+segno, m3: To Coda, m4: ending 1 + backward, m5: ending 2, m6: D.S., m7: Coda
    body = "".join([
        f'<measure number="1"><attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>{_rest(16)}</measure>',
        f'<measure number="2"><barline location="left"><repeat direction="forward"/></barline><direction placement="above"><direction-type><segno/></direction-type></direction>{_rest(16)}</measure>',
        f'<measure number="3"><direction placement="above"><direction-type><words>To Coda</words></direction-type></direction>{_rest(16)}</measure>',
        f'<measure number="4"><barline location="left"><ending number="1" type="start"/></barline>{_rest(16)}<barline location="right"><ending number="1" type="stop"/><repeat direction="backward"/></barline></measure>',
        f'<measure number="5"><barline location="left"><ending number="2" type="start"/></barline>{_rest(16)}<barline location="right"><ending number="2" type="stop"/></barline></measure>',
        f'<measure number="6"><direction placement="above"><direction-type><words>D.S.</words></direction-type></direction>{_rest(16)}</measure>',
        f'<measure number="7"><direction placement="above"><direction-type><coda/></direction-type></direction>{_rest(16)}</measure>',
    ])
    p = tmp_path / "ds_coda.musicxml"
    p.write_text(_xml_doc(body), encoding="utf-8")
    ref = musicxml_in.load(p)
    # 1回目: 1,2,3,4 -> 反復: 2,3,5,6 -> D.S.で2へ -> 2,3 -> To Coda で7へ
    assert [ref.measures[i].number for i in unfold.unfold(ref)] == ["1", "2", "3", "4", "2", "3", "5", "6", "2", "3", "7"]

    # D.C. al Fine
    dc_body = "".join([
        f'<measure number="1"><attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>{_rest(16)}</measure>',
        f'<measure number="2"><direction placement="above"><direction-type><words>Fine</words></direction-type></direction>{_rest(16)}</measure>',
        f'<measure number="3"><direction placement="above"><direction-type><words>D.C.</words></direction-type></direction>{_rest(16)}</measure>',
    ])
    p2 = tmp_path / "dc_fine.musicxml"
    p2.write_text(_xml_doc(dc_body), encoding="utf-8")
    ref2 = musicxml_in.load(p2)
    assert [ref2.measures[i].number for i in unfold.unfold(ref2)] == ["1", "2", "3", "1", "2"]


def _make_synth_ref(tmp_path: Path) -> Path:
    """反復・練習記号 A/B・5/4 小節・歌詞を含む合成 6 小節楽譜を作る。"""
    def beat_notes(g: str, lyric: str | None = None) -> str:
        # 4スロットの単純表現: 最初の打点だけ lyric を付ける
        if g == "----":
            return _rest(4)
        on = [j for j, c in enumerate(g) if c != "-"]
        parts = []
        if on[0] > 0:
            parts.append(_rest(on[0]))
        for idx, (a, b) in enumerate(zip(on, on[1:] + [4])):
            step, octv = ("C", 5) if g[a] == "C" else ("A", 4)
            parts.append(_unpitched(step, octv, b - a, lyric=lyric if idx == 0 else None))
        return "".join(parts)

    specs = [
        ("1", 4, ["C---", "C-A-", "C---", "----"], '<direction placement="above"><direction-type><rehearsal>A</rehearsal></direction-type></direction>', '<barline location="left"><repeat direction="forward"/></barline>', "", "あ"),
        ("2", 4, ["A-A-", "C---", "C-C-", "A---"], "", "", '<barline location="right"><repeat direction="backward"/></barline>', "い"),
        ("3", 5, ["C---", "A---", "C-A-", "C---", "A---"], '<direction placement="above"><direction-type><rehearsal>B</rehearsal></direction-type></direction>', "", "", None),
        ("4", 4, ["C-C-", "A---", "C---", "----"], "", "", "", None),
        ("5", 4, ["A-AA", "CC-C", "A-AA", "CC-C"], "", "", "", None),
        ("6", 4, ["CCCC", "AAAA", "C-C-", "A-A-"], "", "", '<barline location="right"><bar-style>light-heavy</bar-style></barline>', None),
    ]
    ms = []
    for i, (num, ts, bgrids, dir_xml, lb, rb, lyr) in enumerate(specs):
        attr = "<attributes>"
        if i == 0:
            attr += "<divisions>4</divisions>"
        if i == 0 or ts != specs[i - 1][1]:
            attr += f"<time><beats>{ts}</beats><beat-type>4</beat-type></time>"
        if i == 0:
            attr += "<clef><sign>percussion</sign></clef>"
        attr += "</attributes>"
        pr = '<print new-system="yes"/>' if i in (0, 3) else ""
        notes = "".join(beat_notes(bg, lyr if bi == 0 else None) for bi, bg in enumerate(bgrids))
        ms.append(f'<measure number="{num}">{pr}{lb}{attr}{dir_xml}{notes}{rb}</measure>')
    p = tmp_path / "synth_ref.musicxml"
    p.write_text(_xml_doc("".join(ms), title="合成太鼓曲"), encoding="utf-8")
    return p


def _beats_from_grids(grids: list[str], start_t: float = 1.0) -> list[nevents.Beat]:
    return [
        nevents.Beat(
            index=i,
            time=start_t + i * 0.5,
            duration=0.5,
            grid=g,
            rim_grid="----",
            face_vel=(0.8, 0.8, 0.8, 0.8),
            rim_vel=(None, None, None, None),
        )
        for i, g in enumerate(grids)
    ]


def test_align_and_metrics_exact(tmp_path):
    ref_path = _make_synth_ref(tmp_path)
    ref = musicxml_in.load(ref_path)
    unfolded = unfold.unfold(ref)
    # 展開列: 1, 2, 1, 2, 3, 4, 5, 6
    assert [ref.measures[i].number for i in unfolded] == ["1", "2", "1", "2", "3", "4", "5", "6"]

    # 演奏を作る:
    # - 前奏 (free 2拍): ["A-C-", "C---"]
    # - m1: ["C---", "C-A-", "C---", "----"] (完全一致: ref=4, perf=4)
    # - m2: ["A-A-", "A---", "C-C-", "A---"] (2拍目 C->A 左右逆1: ref=6, perf=6, pos=6, exact=5, side=1)
    # - m1: ["C---", "C-a-", "C--C", "----"] (2拍目 A->a 左右逆1(補), 3拍目末尾に余分C: ref=4, perf=5(4+1), pos=4, exact=3, side=1, extra=1)
    # - m2: ["A-A-", "C---", "C-C-", "A---"] (完全一致: ref=6, perf=6)
    # - m3 (5拍): ["C---", "A---", "C-A-", "C---", "A---"] (完全一致: ref=6, perf=6)
    # - m3 をもう1回繰り返す (repeat): ["C---", "A---", "C-A-", "C---", "A---"] (完全一致: ref=6, perf=6)
    # - m4 はスキップして m5: ["A-AA", "CC-C", "A-AA", "CC--"] (4拍目 C 欠落: ref=12, perf=11, pos=11, exact=11, missed=1)
    # - m6: ["CCCC", "AAAA", "C-C-", "A-A-"] (完全一致: ref=12, perf=12)
    # - 後奏 (free 4拍): ["-C--", "--A-", "-C--", "--A-"]
    perf_grids = [
        "A-C-", "C---",
        "C---", "C-A-", "C---", "----",
        "A-A-", "A---", "C-C-", "A---",
        "C---", "C-a-", "C--C", "----",
        "A-A-", "C---", "C-C-", "A---",
        "C---", "A---", "C-A-", "C---", "A---",
        "C---", "A---", "C-A-", "C---", "A---",
        "A-AA", "CC-C", "A-AA", "CC--",
        "CCCC", "AAAA", "C-C-", "A-A-",
        "-C--", "--A-", "-C--", "--A-",
    ]
    segs, cost = align.align(_beats_from_grids(perf_grids), ref, unfolded)

    ref_nums = [ref.measures[s.ref_measure_idx].number for s in segs if s.kind == "ref"]
    assert ref_nums == ["1", "2", "1", "2", "3", "3", "5", "6"]
    assert segs[0].kind == "free" and len(segs[0].beats) == 2
    assert segs[-1].kind == "free" and len(segs[-1].beats) == 4

    # 補正あり手計算:
    # ref_notes = 4+6+4+6+6+6+12+12 = 56
    # perf_notes = 4+6+5+6+6+6+11+12 = 56
    # pos_match = 4+6+4+6+6+6+11+12 = 55
    # exact_match = 4+5+4+6+6+6+11+12 = 54
    # side_mismatch = 1, extra = 1, missed = 1
    wr = compare.compute_metrics(segs, ref, include_recovered=True)
    assert wr["ref_notes"] == 56
    assert wr["perf_notes"] == 56
    assert wr["pos_match"] == 55
    assert wr["exact_match"] == 54
    assert wr["side_mismatch"] == 1
    assert wr["extra"] == 1
    assert wr["missed"] == 1
    assert wr["recall"] == round(55 / 56, 4)
    assert wr["precision"] == round(55 / 56, 4)
    assert wr["side_accuracy"] == round(54 / 55, 4)
    assert wr["exact_rate"] == round(54 / 56, 4)

    # 補正なし手計算 (m1 2回目の 'a' が消える):
    # perf_notes = 55, pos_match = 54, exact_match = 53, side_mismatch = 1, missed = 2
    wo = compare.compute_metrics(segs, ref, include_recovered=False)
    assert wo["perf_notes"] == 55
    assert wo["pos_match"] == 54
    assert wo["exact_match"] == 53
    assert wo["side_mismatch"] == 1
    assert wo["missed"] == 2

    # 区間別 (B = m3, m3, m5, m6)
    sec_b = compare.compute_metrics(segs, ref, include_recovered=True, section_filter="B")
    assert sec_b["ref_notes"] == 36 and sec_b["exact_match"] == 35


def test_cli_score_with_reference_and_errors(tmp_path):
    ref_path = _make_synth_ref(tmp_path)
    out_dir = tmp_path / "work_out"
    out_dir.mkdir()
    # m1, m2, m1, m2, m3, m4, m5, m6 をそのまま演奏した events.json を作る
    ref = musicxml_in.load(ref_path)
    unfolded = unfold.unfold(ref)
    perf_grids = [bg for m_idx in unfolded for bg in ref.measures[m_idx].beats_grid]
    beats = [1.0 + i * 0.5 for i in range(len(perf_grids) + 4)]
    raw_events = []
    for bi, gstr in enumerate(perf_grids):
        for j, ch in enumerate(gstr):
            if ch == "-":
                continue
            raw_events.append(
                {
                    "time": beats[bi] + j * 0.125,
                    "grid": bi * 4 + j,
                    "beat": bi + j * 0.25,
                    "kind": "right" if ch == "C" else "left",
                    "velocity": 0.8,
                    "recovered": False,
                }
            )
    doc = {
        "schema": "folkmusicsplit.events/1",
        "beats": beats,
        "tempo_bpm": 120.0,
        "parts": {"taiko": {"counts": {"right": 0, "left": 0, "rim": 0, "recovered": 0}, "events": raw_events}},
    }
    (out_dir / "events.json").write_text(json.dumps(doc), encoding="utf-8")

    rc = cli.main(["score", str(out_dir), "--reference", str(ref_path)])
    assert rc == cli.EXIT_OK

    score_dir = out_dir / "score"
    for fn in (
        "taiko.mid",
        "taiko.musicxml",
        "taiko.pdf",
        "compare.json",
        "compare.pdf",
        "taiko_score_format.musicxml",
        "taiko_score_format.pdf",
        "compare_score_format.pdf",
    ):
        assert (score_dir / fn).exists(), fn

    cmp_doc = json.loads((score_dir / "compare.json").read_text(encoding="utf-8"))
    assert cmp_doc["schema"] == "folkmusicsplit.compare/1"
    assert cmp_doc["summary"]["with_recovered"]["exact_rate"] == 1.0
    assert set(cmp_doc["sections"]) == {"A", "B"}

    # 楽譜形式 MusicXML: 反復記号・練習記号が残り、歌詞は除かれている
    sf_root = ET.fromstring((score_dir / "taiko_score_format.musicxml").read_text(encoding="utf-8"))
    assert sf_root.findall(".//barline/repeat")
    assert [r.text for r in sf_root.findall(".//rehearsal")] == ["A", "B"]
    assert not sf_root.findall(".//lyric")

    # 出力 PDF はすべて A4
    for pdf_name in ("compare.pdf", "taiko_score_format.pdf", "compare_score_format.pdf"):
        with pymupdf.open(str(score_dir / pdf_name)) as pdf:
            assert pdf.page_count >= 1
            for page in pdf:
                assert 593 <= page.rect.width <= 597
                assert 840 <= page.rect.height <= 844

    # 3 音高の参照楽譜と存在しない参照楽譜は終了コード 2
    bad_ref = tmp_path / "bad_ref.musicxml"
    bad_ref.write_text(
        _xml_doc(
            '<measure number="1"><attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>'
            + _unpitched("C", 5, 4)
            + _unpitched("A", 4, 4)
            + _unpitched("F", 4, 4)
            + _rest(4)
            + "</measure>"
        ),
        encoding="utf-8",
    )
    assert cli.main(["score", str(out_dir), "--reference", str(bad_ref)]) == cli.EXIT_BAD_INPUT
    assert cli.main(["score", str(out_dir), "--reference", str(tmp_path / "missing.musicxml")]) == cli.EXIT_BAD_INPUT


def test_all_skips_when_taiko_absent_and_title_no_duplicate(tmp_path, monkeypatch):
    # M3 レビュー 1: 太鼓が省かれた編成では exit 0 で taiko/score を飛ばす
    src = test_m1._write(tmp_path, test_m1._signal(), name="テスト太鼓.wav")
    calls: list[str] = []
    monkeypatch.setattr(
        separators,
        "PymssLoader",
        lambda model_dir, device="cuda": (lambda name: test_m1.FakeSep(name, calls)),
    )
    out = tmp_path / "no_taiko"
    rc = cli.main(["all", str(src), "--out", str(out), "--ensemble", "uta,fue", "--device", "cpu"])
    assert rc == cli.EXIT_OK
    assert (out / "manifest.json").exists()
    assert not (out / "events.json").exists()
    assert not (out / "score").exists()

    # M3 レビュー 2: 「太鼓」で終わる入力ファイル名は「太鼓 太鼓の採譜」と重ならない
    assert nevents._format_title("萩荘鶏舞太鼓") == "萩荘鶏舞太鼓（採譜）"
    assert nevents._format_title("二子鬼剣舞") == "二子鬼剣舞 太鼓の採譜"
