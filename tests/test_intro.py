"""Açılış animasyonu: dosyalar, kare çözme, ayar ve kapatma seçenekleri."""
from gokvatan import intro as I


def test_assets_present():
    for p in (I.VIDEO, I.SOUND, I.LOGO_DARK, I.LOGO_LIGHT):
        assert p.exists() and p.stat().st_size > 10_000, p


def test_frames_decode_with_durations():
    seen = []
    frames = I.load_frames(size=(320, 180), on_frame=lambda f, d: seen.append(d))
    assert len(frames) == len(seen) > 100
    assert all(f.size == (320, 180) for f, _d in frames)
    total = sum(d for _f, d in frames)
    assert 5000 <= total <= 6000                 # kaynak video 5,5 sn
    assert total / 1000 < I.MAX_SECONDS


def test_fit_keeps_aspect():
    assert I.fit((1280, 720), (1920 * 0.62, 1080 * 0.62)) == (1190, 669)
    assert I.fit((1280, 720), (4000, 4000)) == (1280, 720)     # büyütülmez
    w, h = I.fit((1280, 720), (800, 800))
    assert w == 800 and abs(w / h - 16 / 9) < 0.01


def test_settings_and_switches():
    assert I.IntroSettings.load() == I.IntroSettings(True, True)
    assert I.should_play([]) and not I.should_play(["--animasyonsuz"])
    I.IntroSettings(enabled=False, sound=False).save()
    st = I.IntroSettings.load()
    assert not st.enabled and not st.sound and not I.should_play([])
    I.IntroSettings.path().write_text("bozuk", encoding="utf-8")
    assert I.IntroSettings.load().enabled                       # bozuk ayar varsayılana döner
