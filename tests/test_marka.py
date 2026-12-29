"""GÖKVATAN logosu: dosyalar, boyutlar ve PDF belgelerde kullanım."""
from PIL import Image

from gokvatan import marka as M


def test_assets():
    for p in (M.ISIM_KOYU, M.ISIM_ACIK, M.LOGO_KOYU, M.LOGO_ACIK, M.LOGO_KOYU_176, M.SIMGE, M.SIMGE_32):
        with Image.open(p) as im:
            assert im.mode == "RGBA", p
            assert im.getpixel((0, 0))[3] == 0, p              # saydam zemin
    assert Image.open(M.SIMGE).size == (256, 256) and Image.open(M.SIMGE_32).size == (32, 32)
    assert Image.open(M.LOGO_KOYU_176).width == 176


def test_pdf_logo(tmp_path, monkeypatch):
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(tmp_path / "a.pdf"))
    w = M.pdf_isim(c, 10, 10, 20)
    im = Image.open(M.ISIM_ACIK)
    assert abs(w - 20 * im.width / im.height) < 0.01
    c.save()
    assert b"/Subtype /Image" in (tmp_path / "a.pdf").read_bytes()
    monkeypatch.setattr(M, "ISIM_ACIK", tmp_path / "yok.png")
    assert M.pdf_isim(c, 10, 10, 20) == 0.0                   # görsel yoksa belge üretimi durmaz
