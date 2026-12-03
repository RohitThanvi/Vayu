"""The v2.0 PDF must carry its provenance labels and the engine's numbers. Captures the flowables instead of parsing the PDF (no extra dependency)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import make_v2_report as mk
from reportlab.platypus import Paragraph, Table


def text_of(flowables):
    out = []
    for f in flowables:
        if isinstance(f, Paragraph):
            out.append(f.getPlainText())
        elif isinstance(f, Table):
            out += [c.getPlainText() for row in f._cellvalues for c in row if isinstance(c, Paragraph)]
    return "\n".join(out)


def test_report_content_and_file(tmp_path, monkeypatch):
    cap = {}
    orig_build = mk.SimpleDocTemplate.build
    monkeypatch.setattr(mk.SimpleDocTemplate, "build", lambda self, el, **kw: (cap.setdefault("text", text_of(el)), orig_build(self, el, **kw))[1])
    out = tmp_path / "r.pdf"
    mk.build(str(out))
    assert out.read_bytes()[:5] == b"%PDF-" and out.stat().st_size > 8000
    t = cap["text"]            # extracted BEFORE the build: reportlab rewrites table cells while building
    for must in ("Agricultural Risk Assessment v2.0", "Original", "Recalculated", "Modelled estimate", "Unavailable", "Critical alerts", "D3 extreme", "4.20", "1.64", "103.16", "100.00",
                 "Tier 3", "794 days", "not corroborated", "not a probability", "no well or InSAR data were ingested", "may overstate the alert"):
        assert must in t, must
    assert "Low (20.0/100)" in t and "4 of 100" in t and "5.0 of 100" in t
    # the basis label must sit in the right ROW, not just somewhere in the document
    assert "none ingested\n-\nUnavailable" in t and "not run\n-\nUnavailable" in t and "~10 km, modelled\nUnavailable" in t
    assert "5.5 km; 30 same-window years (empirical rank)\nOriginal" in t and "~300 km; 34 months\nModelled estimate" in t
