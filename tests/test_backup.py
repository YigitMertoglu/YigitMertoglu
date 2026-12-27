"""Sunucu yedeği: tutarlılık, bütünlük denetimi, boş veritabanına geri yükleme, SQLite ↔ PostgreSQL."""
import json
import os
import zipfile

import pytest

from cockpit_ai.server import ServerDB
from cockpit_ai.server.backup import BackupError, check_file, create_backup, restore_backup

PG = os.environ.get("GOKVATAN_TEST_PG", "")


def _fill(db):
    key = db.add_station("TWR-01")
    db.put_doc("accounts", {"accounts": [{"staff_id": "1001", "full_name": "A", "role": "admin", "salt": "aa",
                                          "pin_hash": "bb", "iterations": 1}]}, 0, by="t")
    db.put_doc("policy", {"max_failed": 4}, 0, by="t")
    db.put_doc("sessions", {"X": {"staff_id": "1001"}}, 0, by="t")
    for i in range(5):
        db.append("audit", {"actor": "1001", "event": f"E{i}", "station": "TWR-01"})
    db.append("comms", {"actor": "1001", "event": "GORUSME", "details": {"subject": "ğüşıöç"}})
    return key


def test_backup_and_restore_roundtrip(tmp_path):
    src = ServerDB(tmp_path / "a.db")
    key = _fill(src)
    assert src.get_meta("last_backup") is None
    man = create_backup(src, tmp_path / "yedek.zip")
    assert json.loads(src.get_meta("last_backup"))["file"] == "yedek.zip"
    assert man["counts"]["audit"] == 5 and man["counts"]["comms"] == 1 and "sessions" not in man["docs"]
    assert "Yedek" in check_file(tmp_path / "yedek.zip")
    dst = ServerDB(tmp_path / "b.db")
    restore_backup(dst, tmp_path / "yedek.zip")
    for log in ("audit", "comms", "oplog"):
        assert dst.all_rows(log) == src.all_rows(log) and dst.verify(log)[0]
    assert dst.get_doc("policy")[0] == {"max_failed": 4} and dst.get_doc("sessions")[0] is None
    assert dst.station_for(key) == "TWR-01"                          # istasyon anahtarı değişmez
    assert dst.append("audit", {"event": "SONRAKI"})["prev"] == src.all_rows("audit")[-1]["hash"]
    with pytest.raises(BackupError, match="boş değil"):
        restore_backup(dst, tmp_path / "yedek.zip")
    src.close()
    dst.close()


def test_tampered_backup_is_rejected(tmp_path):
    src = ServerDB(tmp_path / "a.db")
    _fill(src)
    create_backup(src, tmp_path / "y.zip")
    with zipfile.ZipFile(tmp_path / "y.zip") as z:
        files = {n: z.read(n) for n in z.namelist()}
    rows = [json.loads(x) for x in files["logs/audit.jsonl"].decode().splitlines()]
    rows[2]["event"] = "DEGISTI"
    files["logs/audit.jsonl"] = ("\n".join(json.dumps(r) for r in rows) + "\n").encode()
    with zipfile.ZipFile(tmp_path / "bozuk.zip", "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    with pytest.raises(BackupError, match="bozulmuş veya değiştirilmiş"):
        check_file(tmp_path / "bozuk.zip")
    man = json.loads(files["manifest.json"])                         # özet de güncellenirse zincir yakalar
    import hashlib
    man["files"]["logs/audit.jsonl"] = hashlib.sha256(files["logs/audit.jsonl"]).hexdigest()
    files["manifest.json"] = json.dumps(man).encode()
    with zipfile.ZipFile(tmp_path / "bozuk2.zip", "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    with pytest.raises(BackupError, match="zinciri 3"):
        check_file(tmp_path / "bozuk2.zip")
    (tmp_path / "x.zip").write_bytes(b"yedek degil")
    with pytest.raises(BackupError):
        check_file(tmp_path / "x.zip")
    src.close()


def test_broken_chain_is_not_backed_up(tmp_path):
    from sqlalchemy import update
    from cockpit_ai.server.db import t_logs
    db = ServerDB(tmp_path / "a.db")
    _fill(db)
    with db.engine.begin() as c:
        c.execute(update(t_logs).where(t_logs.c.log == "audit", t_logs.c.seq == 2)
                  .values(rec=json.dumps({"event": "SAHTE", "prev": "x", "hash": "y"})))
    with pytest.raises(BackupError):
        create_backup(db, tmp_path / "y.zip")
    assert not (tmp_path / "y.zip").exists()
    db.close()


@pytest.mark.skipif(not PG, reason="GOKVATAN_TEST_PG tanımlı değil")
def test_sqlite_to_postgresql_migration(tmp_path):
    src = ServerDB(tmp_path / "a.db")
    key = _fill(src)
    create_backup(src, tmp_path / "y.zip")
    dst = ServerDB(PG)
    dst.reset()
    restore_backup(dst, tmp_path / "y.zip")
    assert dst.all_rows("audit") == src.all_rows("audit") and dst.verify("audit")[0]
    assert dst.station_for(key) == "TWR-01"
    create_backup(dst, tmp_path / "geri.zip")                        # PostgreSQL → SQLite da çalışır
    back = ServerDB(tmp_path / "c.db")
    restore_backup(back, tmp_path / "geri.zip")
    assert back.all_rows("comms") == src.all_rows("comms")
    dst.reset()
    for d in (src, dst, back):
        d.close()


def test_env_file_loading(tmp_path, monkeypatch):
    from cockpit_ai.server.cli import load_env_file
    f = tmp_path / "sunucu.env"
    f.write_text("\ufeff# açıklama\n\nGOKVATAN_T1='a b'\nGOKVATAN_T2=\"postgresql://u:p=1@h/db\"\n"
                 "GOKVATAN_T3=yerel\nbozuk satir\n", encoding="utf-8")
    monkeypatch.setenv("GOKVATAN_T3", "ortamdaki")
    for k in ("GOKVATAN_T1", "GOKVATAN_T2"):
        monkeypatch.setenv(k, "x")                 # test sonunda kaldırılsın diye kayda alınır
        monkeypatch.delenv(k)
    assert load_env_file(str(f)) == 2
    import os
    assert os.environ["GOKVATAN_T1"] == "a b" and os.environ["GOKVATAN_T2"] == "postgresql://u:p=1@h/db"
    assert os.environ["GOKVATAN_T3"] == "ortamdaki"                   # ortamda tanımlı olan korunur


def test_pin_from_stdin_tolerates_shell_encodings():
    import io

    from cockpit_ai.server.cli import read_pin_line
    for raw in (b"740318\n", b"740318\r\n", b"\xef\xbb\xbf740318\r\n", "740318\r\n".encode("utf-16")):
        assert read_pin_line(io.BytesIO(raw)) == "740318"
    assert read_pin_line(io.BytesIO(b"")) == ""
