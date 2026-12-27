"""Otomatik yazdırma: yazıcı bulma, ağ → USB sırası, gönderilemezse kaydetme ve bildirim metni."""
import json
import subprocess

from gokvatan import printing as P

LPSTAT_V = """device for Kule_Lazer: ipp://10.20.1.15/ipp/print
device for Ofis_USB: usb://HP/LaserJet%20M110?serial=VNC1234
device for PDF: cups-pdf:/
device for Harekat_Ag: socket://10.20.3.40:9100
"""
LPSTAT_P = """printer Kule_Lazer is idle.  enabled since Sun 27 Dec 2026
printer Ofis_USB is idle.  enabled since Sun 27 Dec 2026
printer Harekat_Ag disabled since Sun 27 Dec 2026 -
\treason unknown
"""


def test_classify_ports():
    assert P.classify_port("IP_192.168.1.20") == P.NETWORK
    assert P.classify_port("192.168.1.20") == P.NETWORK
    assert P.classify_port("WSD-6b1c-44") == P.NETWORK
    assert P.classify_port("ipp://10.0.0.5/ipp") == P.NETWORK
    assert P.classify_port("\\\\yazici-sunucu\\kule") == P.NETWORK
    assert P.classify_port("USB001") == P.USB
    assert P.classify_port("usb://Brother/HL") == P.USB
    assert P.classify_port("PORTPROMPT:", "Microsoft Print to PDF") == P.OTHER
    assert P.classify_port("nul:", "OneNote") == P.OTHER
    assert P.classify_port("LPT1:") == P.OTHER


def test_parse_lpstat_and_order_network_first():
    ps = P.parse_lpstat(LPSTAT_V, LPSTAT_P, "system default destination: Ofis_USB")
    by = {p.name: p for p in ps}
    assert by["Kule_Lazer"].kind == P.NETWORK and by["Ofis_USB"].kind == P.USB and by["PDF"].kind == P.OTHER
    assert by["Harekat_Ag"].online is False and by["Ofis_USB"].default
    order = [p.name for p in P.order(ps)]
    assert order == ["Kule_Lazer", "Harekat_Ag", "Ofis_USB"]          # ağ (çevrimiçi önce) → USB; PDF yok
    assert [p.name for p in P.order(ps, prefer="Ofis_USB")][0] == "Ofis_USB"


def test_parse_windows_printers():
    js = json.dumps([
        {"Name": "Kule Yazıcısı", "PortName": "IP_10.20.1.15", "Default": True, "WorkOffline": False, "Network": False},
        {"Name": "\\\\SRV\\Harekat", "PortName": "Ne01:", "Default": False, "WorkOffline": False, "Network": True},
        {"Name": "HP USB", "PortName": "USB001", "Default": False, "WorkOffline": True, "Network": False},
        {"Name": "Microsoft Print to PDF", "PortName": "PORTPROMPT:", "Default": False, "WorkOffline": False},
    ])
    ps = P.parse_windows(js)
    kinds = {p.name: p.kind for p in ps}
    assert kinds == {"Kule Yazıcısı": P.NETWORK, "\\\\SRV\\Harekat": P.NETWORK, "HP USB": P.USB,
                     "Microsoft Print to PDF": P.OTHER}
    assert not next(p for p in ps if p.name == "HP USB").online
    assert P.parse_windows(json.dumps({"Name": "Tek", "PortName": "USB002"}))[0].kind == P.USB


class FakeRunner:
    def __init__(self, fail=()):
        self.fail, self.calls = set(fail), []

    def __call__(self, cmd, timeout):
        self.calls.append(cmd)
        name = cmd[cmd.index("-d") + 1] if "-d" in cmd else ""
        rc = 1 if name in self.fail else 0
        return subprocess.CompletedProcess(cmd, rc, "istek kimliği 12", "yazıcıya ulaşılamadı" if rc else "")


def _pdf(tmp_path):
    p = tmp_path / "GV-RAPOR.pdf"
    p.write_bytes(b"%PDF-1.4\n")
    return p


def test_network_printer_used_first(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "IS_WINDOWS", False)
    ps = P.parse_lpstat(LPSTAT_V, LPSTAT_P)
    run = FakeRunner()
    r = P.print_document(_pdf(tmp_path), "Uçuş raporu", P.PrintSettings(), ps, run)
    assert r.ok and r.printer == "Kule_Lazer" and r.kind == P.NETWORK
    assert len(run.calls) == 1 and run.calls[0][:3] == ["lp", "-d", "Kule_Lazer"]
    log = (P.dirs().logs / "yazdirma_kayitlari.txt").read_text(encoding="utf-8")
    assert "GÖNDERİLDİ" in log and "Kule_Lazer" in log


def test_falls_back_to_usb_when_network_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "IS_WINDOWS", False)
    ps = P.parse_lpstat(LPSTAT_V, LPSTAT_P)
    run = FakeRunner(fail={"Kule_Lazer", "Harekat_Ag"})
    r = P.print_document(_pdf(tmp_path), "Uçuş raporu", P.PrintSettings(copies=2), ps, run)
    assert r.ok and r.printer == "Ofis_USB" and r.kind == P.USB
    assert [c[2] for c in run.calls] == ["Kule_Lazer", "Harekat_Ag", "Ofis_USB"]
    assert run.calls[-1][3:5] == ["-n", "2"]
    assert len(r.tried) == 2


def test_no_printer_saves_and_reports(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "IS_WINDOWS", False)
    pdf = _pdf(tmp_path)
    only_virtual = [P.Printer("PDF", P.OTHER, "cups-pdf:/")]
    r = P.print_document(pdf, "Devir tutanağı", P.PrintSettings(), only_virtual, FakeRunner())
    assert not r.ok and pdf.exists()
    assert "bulunamadı" in r.message and "kaydedildi" in r.message
    r = P.print_document(pdf, "Devir tutanağı", P.PrintSettings(), P.parse_lpstat(LPSTAT_V),
                         FakeRunner(fail={"Kule_Lazer", "Harekat_Ag", "Ofis_USB"}))
    assert not r.ok and "gönderilemedi" in r.message and "yazıcıya ulaşılamadı" in r.message
    log = (P.dirs().logs / "yazdirma_kayitlari.txt").read_text(encoding="utf-8")
    assert log.count("YAZDIRILAMADI") == 2


def test_auto_print_setting(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "IS_WINDOWS", False)
    assert P.PrintSettings.load().auto is True                      # varsayılan: açık
    P.PrintSettings(auto=False, prefer="Ofis_USB", copies=9).save()
    st = P.PrintSettings.load()
    assert st.auto is False and st.prefer == "Ofis_USB" and st.copies == 5
    run = FakeRunner()
    ps = P.parse_lpstat(LPSTAT_V)
    r = P.print_document(_pdf(tmp_path), "Rapor", st, ps, run)
    assert r.disabled and not run.calls
    r = P.print_document(_pdf(tmp_path), "Rapor", st, ps, run, force=True)   # "Şimdi yazdır"
    assert r.ok and r.printer == "Ofis_USB"


def test_discover_without_cups(monkeypatch):
    monkeypatch.setattr(P, "IS_WINDOWS", False)
    monkeypatch.setattr(P.shutil, "which", lambda _n: None)
    assert P.discover() == []
    assert P.describe([]) == "Yazıcı yok"
