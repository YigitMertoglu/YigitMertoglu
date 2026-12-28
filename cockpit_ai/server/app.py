"""GÖKVATAN merkezi sunucusu — HTTP API (v2).

Her istek iki kimlikle gelir:
  X-Station-Key           istasyon anahtarı (sunucuda tanımlı bilgisayar; yalnızca özeti saklanır)
  Authorization: Bearer   personel jetonu (sicil no + PIN ile girişte verilir; istasyona ve oturuma bağlı)

Kimlik doğrulama, hesap kilitleme, oturumlar, yetki ve kayıt sahipliği sunucudadır. Alan mantığı
istemcidekiyle aynı koddur (cockpit_ai.accounts / sessions / policy / notify); sunucuda veritabanı
deposuyla çalışır. İstemcinin gönderdiği "kim yaptı" bilgisine güvenilmez: sunucu her kayda
doğrulanmış personeli (by) ve istasyonu (station) kendisi ekler.
"""
from __future__ import annotations

import contextlib
import logging
import threading
import time
from datetime import datetime
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from .. import notify as notify_mod
from ..accounts import AccountError, AccountStore, CosignRequired
from ..permissions import ROLES, Actor, AuthorizationError, require
from ..policy import PolicyError, SecurityPolicy, station_context
from ..sessions import SessionRegistry
from ..store import DOCS, LOGS, Conflict, use_store
from . import rules
from .clientcheck import ClientPolicy, ClientVerdict, event_details
from .db import DocConflict, ServerDB, ServerStore
from .limits import Limits, LoginGuard, wait_text
from .updates import UpdateFeed

API = 2
SERVER_STATION = "SUNUCU"            # sunucunun kendi kayıtlarındaki istasyon adı
MAX_BODY = 2 * 1024 * 1024
log = logging.getLogger("gokvatan.server")

try:
    from gokvatan import __version__ as VERSION
except Exception:          # pragma: no cover
    VERSION = "?"


class ApiError(Exception):
    def __init__(self, status: int, message: str, code: str = "", headers: Optional[dict] = None):
        super().__init__(message)
        self.status, self.message, self.code, self.headers = status, message, code, headers


class BodyTooLarge(HTTPException):
    """Gövde, akış sırasında sınırı aştı. FastAPI'nin HTTPException türünden olması gerekir: FastAPI gövde
    okurken çıkan diğer hataları 400'e çevirir, kendi HTTPException'ını olduğu gibi geçirir."""

    def __init__(self):
        super().__init__(413, "İstek çok büyük.")


class BodyLimit:
    """Saf ASGI ara katmanı: istek gövdesini okunurken sayar ve sınırı aşınca keser.

    Content-Length başlığına bakmak yetmez: parçalı aktarımda (Transfer-Encoding: chunked) başlık yoktur ve
    gövdenin tamamı belleğe okunurdu. Kimliği doğrulanmamış bir istemci bununla sunucunun belleğini doldurabilirdi.
    """

    def __init__(self, app, limit: int = MAX_BODY):
        self.app, self.limit = app, limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        total = 0

        async def limited():
            nonlocal total
            msg = await receive()
            if msg["type"] == "http.request":
                total += len(msg.get("body", b""))
                if total > self.limit:
                    raise BodyTooLarge()
            return msg

        await self.app(scope, limited, send)


# ================================================================= istek bağlamı
class Who:
    """İsteğin kimliği: istasyon her zaman, personel jetonla geldiyse."""

    def __init__(self, db: ServerDB, station: str, actor: Optional[Actor] = None, token: str = "",
                 sid: str = "", session_state: str = ""):
        self.db, self.station, self.actor, self.token, self.sid = db, station, actor, token, sid
        self.session_state = session_state

    @property
    def staff(self) -> str:
        return self.actor.staff_id if self.actor else ""

    @contextlib.contextmanager
    def domain(self):
        """Alan mantığı bu bağlamda sunucunun veritabanında, sunucudaki istasyon adıyla çalışır."""
        with use_store(ServerStore(self.db, self.station, self.staff)), station_context(self.station):
            try:
                yield
            except CosignRequired as ex:
                raise ApiError(428, str(ex), "cosign") from None
            except AccountError as ex:
                raise ApiError(400, str(ex), "account") from None
            except AuthorizationError as ex:
                raise ApiError(403, str(ex), "forbidden") from None
            except (PolicyError, notify_mod.NotifyError) as ex:
                raise ApiError(400, str(ex), "invalid") from None
            except (Conflict, DocConflict):
                raise ApiError(409, "Kayıt başka bir istasyonda değiştirildi; yeniden deneyin.", "conflict") from None

    def need(self, *perms: str) -> Actor:
        if self.actor is None:
            raise ApiError(401, "Oturum açılmamış.", "login_required")
        if perms and not any(self.actor.can(p) for p in perms):
            raise ApiError(403, f"'{self.actor.role_label}' rolünün bu işlem için yetkisi yok.", "forbidden")
        return self.actor


def _bearer(authorization: str) -> str:
    if authorization[:7].lower() == "bearer ":
        return authorization[7:].strip()
    return ""


def _policy(db: ServerDB) -> SecurityPolicy:
    with use_store(ServerStore(db)):
        return SecurityPolicy.load()


def _session_state(db: ServerDB, sid: str, pol: Optional[SecurityPolicy] = None) -> str:
    """'ok' | 'revoked' | 'expired' | 'unknown'"""
    data, _ = db.get_doc("sessions")
    s = (data or {}).get(sid)
    if s is None:
        return "unknown"
    if s.get("revoked"):
        return "revoked"
    pol = pol or _policy(db)
    if time.time() - s.get("started", time.time()) > pol.session_max_hours * 3600:
        return "expired"
    return "ok"


SESSION_TEXT = {"revoked": "Oturumunuz bilgi güvenliği birimi tarafından sonlandırıldı.",
                "expired": "Azami oturum süresi doldu.", "closed": "Oturum kapatılmış.",
                "disabled": "Hesap devre dışı.", "unknown_user": "Hesap bulunamadı.",
                "station": "Jeton bu istasyona ait değil.", "invalid": "Geçersiz oturum jetonu."}


def make_who(db: ServerDB, key: str, authorization: str, allow_dead: bool = False) -> Who:
    station = db.station_for(key)
    if station is None:
        raise ApiError(401, "İstasyon anahtarı sunucuda tanımlı değil veya iptal edilmiş.", "station")
    tok = _bearer(authorization)
    if not tok:
        return Who(db, station)
    row = db.token(tok)

    def dead(reason: str):
        raise ApiError(401, SESSION_TEXT.get(reason, "Oturum geçersiz."), f"session:{reason}")

    if row is None:
        dead("invalid")
    if row["station"] != station:
        dead("station")
    accs, _ = db.get_doc("accounts")
    acc = next((a for a in (accs or {}).get("accounts", []) if a.get("staff_id") == row["staff_id"]), None)
    if acc is None:
        dead("unknown_user")
    if not acc.get("active", True):
        dead("disabled")
    actor = Actor(acc["staff_id"], acc.get("full_name", ""), acc.get("role", ""))
    pol = _policy(db)
    state = _session_state(db, row["sid"], pol) if row["sid"] else "ok"
    # Jetonun kendi azami ömrü: oturuma hiç bağlanmamış (session/open çağrılmamış) jeton da politikadaki azami
    # oturum süresinden sonra geçersizdir. Bu sınır olmasaydı ele geçirilen bağsız jeton süresiz kullanılabilirdi.
    if state == "ok" and time.time() - float(row["created"] or 0) > pol.session_max_hours * 3600:
        state = "expired"
    if row["closed"] is not None and not allow_dead:
        dead(row.get("reason") if row.get("reason") in ("revoked", "expired") else "closed")
    if state in ("revoked", "expired") and not allow_dead:
        dead(state)
    db.touch_token(tok)
    return Who(db, station, actor, tok, row["sid"] or "", state)


# ================================================================= gövde modelleri
class LoginIn(BaseModel):
    staff_id: str = Field(max_length=16)
    pin: str = Field(max_length=12)
    client: Optional[dict] = None          # istemci sürümü, program özeti, kurcalama işaretleri


class VerifyIn(LoginIn):
    purpose: str = Field(pattern="^(unlock|pin_change|handover)$")


class BootstrapIn(LoginIn):
    full_name: str = Field(max_length=80)


class ReasonIn(BaseModel):
    reason: str = Field(default="logout", max_length=200)


class OpenIn(BaseModel):
    app: str = Field(default="Operasyon konsolu", max_length=60)


class RevokeUserIn(BaseModel):
    staff_id: str = Field(max_length=16)
    reason: str = Field(max_length=200)


class AccountIn(BaseModel):
    staff_id: str = Field(max_length=16)
    full_name: str = Field(max_length=80)
    role: str = Field(max_length=20)
    pin: str = Field(max_length=12)
    must_change_pin: bool = True


class PinIn(BaseModel):
    pin: str = Field(max_length=12)


class ChangePinIn(BaseModel):
    old_pin: str = Field(max_length=12)
    new_pin: str = Field(max_length=12)


class ActiveIn(BaseModel):
    active: bool


class CosignIn(BaseModel):
    """Dört göz ilkesi: işlemi onaylayan ikinci yetkili."""
    staff_id: str = Field(max_length=16)
    pin: str = Field(max_length=12)


class RoleIn(BaseModel):
    role: str = Field(max_length=20)
    cosign: Optional[CosignIn] = None


class DeleteIn(BaseModel):
    cosign: Optional[CosignIn] = None


class EmailIn(BaseModel):
    email: str = Field(default="", max_length=120)


class SmtpIn(BaseModel):
    enabled: bool = False
    host: str = Field(default="", max_length=200)
    port: int = 587
    security: str = Field(default="starttls", max_length=20)
    user: str = Field(default="", max_length=200)
    password: str = Field(default="", max_length=200)
    sender: str = Field(default="", max_length=200)
    sender_name: str = Field(default="GÖKVATAN Bildirim", max_length=100)


class MailTestIn(BaseModel):
    to: str = Field(max_length=200)


class DocIn(BaseModel):
    data: dict
    version: str | int = 0
    cosign: Optional[CosignIn] = None


def _cosign(c: Optional[CosignIn]) -> Optional[dict]:
    return c.model_dump() if c else None


def actor_json(a: Actor, acc: Optional[dict] = None) -> dict:
    out = {"staff_id": a.staff_id, "full_name": a.full_name, "role": a.role}
    if acc is not None:
        out.update(must_change_pin=bool(acc.get("must_change_pin")), email=acc.get("email", ""))
    return out


# ================================================================= uygulama
def _address(request: Request) -> str:
    return request.client.host if request.client else ""


def escalation_tick(db: ServerDB, now: Optional[datetime] = None) -> list[str]:
    """Onaylanmayan ACİL bildirimleri üst kademe rollerine iletir (sunucunun kendi döngüsü)."""
    with use_store(ServerStore(db, SERVER_STATION)), station_context(SERVER_STATION):
        return notify_mod.escalate_due(now=now)


def create_app(db: ServerDB, api_docs: bool = False, limits: Optional[Limits] = None,
               escalation_interval: float = 0, clients: Optional[ClientPolicy] = None,
               tls: Optional[bool] = None, updates: Optional[UpdateFeed] = None) -> FastAPI:
    """escalation_interval > 0 ise sunucu bu aralıkla (sn) onaylanmayan bildirimleri üst kademeye iletir.
    clients: istemci denetimi (en düşük sürüm, program özeti); verilmezse ortam değişkenlerinden.
    updates: istasyonlara güncelleme dağıtımı; verilmezse sunucunun kendi kurulumu (GOKVATAN_UPDATE)."""

    runtime = {"started": time.time(), "started_at": datetime.now().isoformat(timespec="seconds"),
               "escalation_last": "", "escalation_error": ""}

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        stop = threading.Event()
        if escalation_interval > 0:
            def loop():
                while not stop.wait(escalation_interval):
                    try:
                        escalation_tick(db)
                        runtime["escalation_last"], runtime["escalation_error"] = \
                            datetime.now().isoformat(timespec="seconds"), ""
                    except Exception as ex:      # pragma: no cover - döngü hiçbir hatada durmamalı
                        runtime["escalation_error"] = str(ex)[:200]
                        log.exception("Üst kademeye iletme denetimi")
            threading.Thread(target=loop, daemon=True, name="gv-escalation").start()
        yield
        stop.set()

    app = FastAPI(title="GÖKVATAN merkezi sunucusu", version=VERSION, lifespan=lifespan,
                  docs_url="/v2/docs" if api_docs else None, redoc_url=None,
                  openapi_url="/v2/openapi.json" if api_docs else None)
    app.state.db = db
    guard = app.state.guard = LoginGuard(limits)
    cpol = app.state.clients = clients or ClientPolicy.from_env()
    feed = app.state.updates = updates or UpdateFeed()
    client_seen: dict = {}                 # aynı istasyonun aynı bulgusu saatte bir kez kayda geçer
    client_lock = threading.Lock()

    def client_check(w: "Who", request: Request, staff_id: str, info: Optional[dict]) -> ClientVerdict:
        """Oturum açmadan önce istemci denetimi; engellenen istemci PIN denetimine ulaşmaz."""
        v = cpol.judge(info)
        blocked = cpol.blocks(v)
        if v.record:
            key = (w.station, v.status, v.digest, tuple(v.signs), blocked)
            now = time.monotonic()
            with client_lock:
                fresh = now - client_seen.get(key, -1e9) > 3600
                if fresh:
                    if len(client_seen) > 5000:
                        client_seen.clear()
                    client_seen[key] = now
            if fresh:
                system_event(db, "CLIENT_INTEGRITY", event_details(v, w.station, staff_id.strip()[:16], blocked))
                if v.status == "tampered":
                    with use_store(ServerStore(db, SERVER_STATION)), station_context(SERVER_STATION):
                        try:
                            notify_mod.post("integrity", f"client:{w.station}:{v.digest[:16]}",
                                            f"İstemci programı değiştirilmiş: {w.station}",
                                            f"{w.station} istasyonundaki program dosyaları {v.version} sürümünün "
                                            f"onaylı kurulumundan farklı (özet {v.digest[:16]}…). "
                                            + ("Oturum açması engellendi." if blocked else
                                               "Oturum açmasına izin verildi (denetim kipi: report)."),
                                            actor="system")
                        except Exception:          # pragma: no cover - bildirim hatası girişi bozmasın
                            log.exception("İstemci bütünlüğü bildirimi")
        if blocked:
            if v.status == "outdated":
                raise ApiError(426, v.reason, "client_version")
            pin_failed(w, _address(request))           # tekrar eden denemeler hız sınırına takılır
            raise ApiError(403, v.reason, "client")
        return v

    def rate_error(seconds: int, scope: str) -> ApiError:
        whom = {"station": "Bu istasyondan", "address": "Bu ağ adresinden", "key": "Bu ağ adresinden"}[scope]
        what = "geçersiz istasyon anahtarıyla istek" if scope == "key" else "hatalı giriş denemesi"
        return ApiError(429, f"{whom} kısa sürede çok sayıda {what} yapıldı. {wait_text(seconds)} sonra tekrar "
                             "deneyin; durum bilgi güvenliği birimine bildirildi.", "rate",
                        {"Retry-After": str(seconds)})

    def rate_event(scope: str, station: str, address: str) -> None:
        rule = {"station": guard.limits.station, "address": guard.limits.address, "key": guard.limits.key}[scope]
        system_event(db, "LOGIN_RATE_LIMIT", {"scope": scope, "station": station, "address": address,
                                              "limit": rule.limit, "window_s": rule.window, "seconds": rule.block})

    def pin_guard(w: "Who", request: Request) -> str:
        address = _address(request)
        secs, scope = guard.pin_blocked(w.station, address)
        if secs:
            raise rate_error(secs, scope)
        return address

    def pin_failed(w: "Who", address: str) -> None:
        for scope in guard.pin_failed(w.station, address):
            rate_event(scope, w.station, address)

    # ------------------------------------------------------------ ara katmanlar
    # Gövde sınırı: Content-Length varsa aşağıdaki ara katman hemen reddeder; yoksa (parçalı aktarım) BodyLimit
    # okunurken sayar. BodyLimit, uç noktaya en yakın katman olmalı (önce eklenen içte kalır): böylece sınır
    # hatası doğrudan FastAPI'nin gövde okumasında çıkar ve 413 olarak döner.
    app.add_middleware(BodyLimit, limit=MAX_BODY)

    @app.middleware("http")
    async def limits_and_headers(request: Request, call_next):
        n = request.headers.get("content-length")
        if n is not None and (not n.isdigit() or int(n) > MAX_BODY):
            return JSONResponse({"error": "İstek çok büyük.", "code": "too_large"}, status_code=413)
        resp = await call_next(request)
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    @app.exception_handler(BodyTooLarge)
    async def _too_large(_req, _ex):
        return JSONResponse({"error": "İstek çok büyük.", "code": "too_large"}, status_code=413)

    @app.exception_handler(ApiError)
    async def _api_error(_req, ex: ApiError):
        return JSONResponse({"error": ex.message, "code": ex.code}, status_code=ex.status, headers=ex.headers)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_req, ex):
        return JSONResponse({"error": "Geçersiz istek.", "code": "invalid"}, status_code=400)

    @app.exception_handler(Exception)
    async def _crash(_req, ex):                    # pragma: no cover - beklenmeyen hata
        log.exception("Sunucu hatası")
        return JSONResponse({"error": "Sunucu hatası.", "code": "server"}, status_code=500)

    def _who(request: Request, key: str, authorization: str, allow_dead: bool) -> Who:
        address = _address(request)
        secs = guard.key.retry_after(address)
        if secs:
            raise rate_error(secs, "key")
        try:
            return make_who(db, key, authorization, allow_dead=allow_dead)
        except ApiError as ex:
            if ex.code == "station" and guard.key.fail(address):
                rate_event("key", "", address)
            raise

    def who(request: Request, x_station_key: str = Header(default=""), authorization: str = Header(default="")) -> Who:
        return _who(request, x_station_key, authorization, False)

    def who_any(request: Request, x_station_key: str = Header(default=""),
                authorization: str = Header(default="")) -> Who:
        return _who(request, x_station_key, authorization, True)

    # ------------------------------------------------------------ genel
    @app.get("/v2/health")
    def health():
        """Kimlik gerektirmez (yük dengeleyici, konteyner sağlık denetimi, istemci bağlantı yoklaması)."""
        if not db.ping():
            return JSONResponse({"ok": False, "api": API, "error": "Veritabanına ulaşılamıyor.", "code": "db"},
                                status_code=503)
        return {"ok": True, "api": API, "version": VERSION, "time": datetime.now().isoformat(timespec="seconds")}

    # ------------------------------------------------------------ istasyon güncellemesi (fark güncellemesi)
    @app.get("/v2/update/manifest")
    def update_manifest(w: Who = Depends(who)):
        """Dağıtılan istasyon sürümünün dosya listesi. İstasyon anahtarı yeterli (güncelleme görevi personelsiz
        çalışır)."""
        if not feed.enabled:
            raise ApiError(404, "Sunucu güncelleme dağıtmıyor (GOKVATAN_UPDATE=off).", "update_off")
        m = feed.manifest()
        if m is None:
            raise ApiError(503, f"Güncelleme dosya listesi hazırlanamadı: {feed.error}", "update_error")
        return m

    @app.get("/v2/update/file/{sha}")
    def update_file(sha: str, gz: int = 0, w: Who = Depends(who)):
        if not feed.enabled:
            raise ApiError(404, "Sunucu güncelleme dağıtmıyor (GOKVATAN_UPDATE=off).", "update_off")
        data = feed.file(sha)
        if data is None:
            raise ApiError(404, "Dosya bu sürümde yok.", "not_found")
        if gz:
            import gzip
            return Response(gzip.compress(data, compresslevel=6, mtime=0), media_type="application/gzip")
        return Response(data, media_type="application/octet-stream")

    @app.get("/v2/status")
    def status(w: Who = Depends(who)):
        data, _ = db.get_doc("accounts")
        return {"station": w.station, "has_accounts": bool((data or {}).get("accounts")), "api": API,
                "version": VERSION, "time": datetime.now().isoformat(timespec="seconds"),
                "user": actor_json(w.actor) if w.actor else None,
                "client": {"min_version": cpol.min_version, "mode": cpol.mode}}

    @app.get("/v2/admin/status")
    def admin_status(verify: bool = False, w: Who = Depends(who)):
        """Sunucu durumu (güvenlik merkezi). verify=true: tüm kayıt zincirleri baştan doğrulanır."""
        w.need("security.manage")
        from . import status as server_status
        st = server_status.collect(db, verify=verify)
        up = time.time() - runtime["started"]
        st["server"] = {"version": VERSION, "api": API, "started": runtime["started_at"], "uptime_s": int(up),
                        "uptime_text": server_status.uptime_text(up), "tls": tls if tls is not None else True,
                        "tls_known": tls is not None, "client_check": cpol.mode, "min_client": cpol.min_version,
                        "approved_digests": len(cpol.approved), "escalation_interval": escalation_interval,
                        "escalation_last": runtime["escalation_last"], "escalation_error": runtime["escalation_error"]}
        st["blocked"] = guard.blocked()
        st["warnings"] = server_status.warnings(st)
        if verify:
            system_event(db, "SERVER_VERIFY", {"by": w.staff, "station": w.station,
                                               "ok": all(x["ok"] for x in st["logs"])})
        return st

    @app.post("/v2/bootstrap")
    def bootstrap(body: BootstrapIn, w: Who = Depends(who)):
        """İlk kurulum: sunucuda hiç hesap yoksa ilk sistem yöneticisi tanımlanır."""
        with w.domain():
            store = AccountStore()
            if not store.empty:
                raise ApiError(409, "Sunucuda hesap tanımlı; ilk kurulum yapılamaz.", "not_empty")
            store.create(body.staff_id, body.full_name, "admin", body.pin, by="first-run")
        return {"ok": True}

    # ------------------------------------------------------------ kimlik
    @app.post("/v2/auth/login")
    def login(body: LoginIn, request: Request, w: Who = Depends(who)):
        address = pin_guard(w, request)
        client_check(w, request, body.staff_id, body.client)
        with w.domain():
            store = AccountStore()
            try:
                actor = store.authenticate(body.staff_id, body.pin, purpose="login")
            except AccountError as ex:
                pin_failed(w, address)
                raise ApiError(401, str(ex), "credentials") from None
            acc = store.accounts.get(actor.staff_id)
        token = db.create_token(actor.staff_id, w.station)
        return {"token": token, "actor": actor_json(actor, acc.__dict__ if acc else None), "station": w.station}

    @app.post("/v2/auth/verify")
    def verify(body: VerifyIn, request: Request, w: Who = Depends(who)):
        """PIN doğrulama: ekran kilidi, PIN değişikliği, vardiya devrinde devralan personel."""
        me = w.need()
        if body.purpose in ("unlock", "pin_change") and body.staff_id.strip() != me.staff_id:
            raise ApiError(403, "Yalnızca kendi PIN'inizi doğrulayabilirsiniz.", "forbidden")
        address = pin_guard(w, request)
        with w.domain():
            try:
                actor = AccountStore().authenticate(body.staff_id, body.pin, purpose=body.purpose)
            except AccountError as ex:
                pin_failed(w, address)
                raise ApiError(401, str(ex), "credentials") from None
        return {"actor": actor_json(actor)}

    @app.post("/v2/auth/logout")
    def logout(body: ReasonIn, w: Who = Depends(who_any)):
        if not w.token:
            return {"ok": True}
        if w.sid:
            with w.domain():
                SessionRegistry().close(w.sid, body.reason[:40] or "logout")
        db.close_token(w.token, body.reason[:40] or "logout")
        return {"ok": True}

    # ------------------------------------------------------------ oturumlar
    @app.post("/v2/session/open")
    def session_open(body: OpenIn, w: Who = Depends(who)):
        me = w.need()
        with w.domain():
            sid = SessionRegistry().open(me, body.app)
        db.bind_token(w.token, sid)
        return {"sid": sid}

    @app.post("/v2/session/heartbeat")
    def heartbeat(w: Who = Depends(who_any)):
        w.need()
        if not w.sid:
            return {"state": "unknown"}
        with w.domain():
            state = SessionRegistry().heartbeat(w.sid)
            info = SessionRegistry().get(w.sid) or {}
        if state in ("revoked", "expired"):
            db.close_token(w.token, state)
        return {"state": state, "reason": info.get("reason", ""), "revoked_by": info.get("revoked_by", "")}

    @app.post("/v2/session/close")
    def session_close(body: ReasonIn, w: Who = Depends(who_any)):
        w.need()
        if w.sid:
            with w.domain():
                SessionRegistry().close(w.sid, body.reason[:40] or "logout")
        db.close_token(w.token, body.reason[:40] or "logout")
        return {"ok": True}

    @app.get("/v2/sessions")
    def sessions(w: Who = Depends(who)):
        me = w.need()
        with w.domain():
            items = SessionRegistry().list()
        if not rules.any_of(me, rules.SESSIONS_ALL):
            items = [s for s in items if s.get("staff_id") == me.staff_id]
        return {"sessions": items}

    @app.post("/v2/sessions/{sid}/revoke")
    def revoke(sid: str, body: ReasonIn, w: Who = Depends(who)):
        me = w.need("session.revoke", "admin.users")
        if not body.reason.strip() or body.reason == "logout":
            raise ApiError(400, "Sonlandırma gerekçesi girilmelidir.", "invalid")
        with w.domain():
            ok = SessionRegistry().revoke(sid, me.staff_id, body.reason)
        return {"ok": ok}

    @app.post("/v2/sessions/revoke-user")
    def revoke_user(body: RevokeUserIn, w: Who = Depends(who)):
        me = w.need("session.revoke", "admin.users", "accounts.suspend")
        with w.domain():
            n = SessionRegistry().revoke_user(body.staff_id, me.staff_id, body.reason)
        return {"count": n}

    # ------------------------------------------------------------ hesaplar
    @app.get("/v2/accounts")
    def accounts(w: Who = Depends(who)):
        w.need()
        data, ver = db.get_doc("accounts")
        return {"data": rules.sanitize_accounts(data, w.actor), "version": ver}

    @app.post("/v2/accounts")
    def account_create(body: AccountIn, w: Who = Depends(who)):
        me = w.need("admin.users")
        with w.domain():
            AccountStore().create(body.staff_id, body.full_name, body.role, body.pin, by=me.staff_id,
                                  must_change_pin=body.must_change_pin)
        return {"ok": True}

    @app.post("/v2/accounts/{staff_id}/pin")
    def account_pin(staff_id: str, body: PinIn, w: Who = Depends(who)):
        me = w.need("admin.users")
        with w.domain():
            AccountStore().reset_pin(staff_id, body.pin, by=me.staff_id)
        return {"ok": True}

    @app.post("/v2/me/pin")
    def my_pin(body: ChangePinIn, w: Who = Depends(who)):
        me = w.need()
        with w.domain():
            AccountStore().change_pin(me.staff_id, body.old_pin, body.new_pin)
        return {"ok": True}

    @app.post("/v2/accounts/{staff_id}/active")
    def account_active(staff_id: str, body: ActiveIn, w: Who = Depends(who)):
        me = w.need("admin.users", "accounts.suspend")
        with w.domain():
            AccountStore().set_active(staff_id, body.active, by=me.staff_id)
        return {"ok": True}

    @app.post("/v2/accounts/{staff_id}/unlock")
    def account_unlock(staff_id: str, w: Who = Depends(who)):
        me = w.need("admin.users", "accounts.unlock")
        with w.domain():
            AccountStore().unlock(staff_id, by=me.staff_id)
        return {"ok": True}

    @app.post("/v2/accounts/{staff_id}/role")
    def account_role(staff_id: str, body: RoleIn, w: Who = Depends(who)):
        me = w.need("admin.users")
        if body.role not in ROLES:
            raise ApiError(400, f"Geçersiz rol: {body.role}", "invalid")
        with w.domain():
            AccountStore().set_role(staff_id, body.role, by=me.staff_id, cosign=_cosign(body.cosign))
        return {"ok": True}

    @app.post("/v2/accounts/{staff_id}/email")
    def account_email(staff_id: str, body: EmailIn, w: Who = Depends(who)):
        me = w.need()
        if staff_id != me.staff_id:
            w.need("admin.users")
        with w.domain():
            AccountStore().set_email(staff_id, body.email, by=me.staff_id)
        return {"ok": True}

    @app.delete("/v2/accounts/{staff_id}")
    def account_delete(staff_id: str, w: Who = Depends(who)):
        return account_delete_post(staff_id, DeleteIn(), w)

    @app.post("/v2/accounts/{staff_id}/delete")
    def account_delete_post(staff_id: str, body: DeleteIn, w: Who = Depends(who)):
        me = w.need("admin.users")
        with w.domain():
            AccountStore().delete(staff_id, by=me.staff_id, cosign=_cosign(body.cosign))
        db.close_tokens(staff_id=staff_id, reason="deleted")
        return {"ok": True}

    # ------------------------------------------------------------ belgeler
    @app.get("/v2/doc/{name}")
    def doc_get(name: str, w: Who = Depends(who)):
        if name not in DOCS:
            raise ApiError(404, "Bulunamadı.", "not_found")
        if name not in rules.DOC_READ_STATION_ONLY:
            w.need()
        data, ver = db.get_doc(name)
        if name == "accounts":
            data = rules.sanitize_accounts(data, w.actor)
        elif name == "sessions":
            data = rules.filter_sessions(data, w.actor)
        return {"data": data, "version": ver}

    @app.put("/v2/doc/{name}")
    def doc_put(name: str, body: DocIn, w: Who = Depends(who)):
        if name not in DOCS:
            raise ApiError(404, "Bulunamadı.", "not_found")
        if name in rules.DOC_DOMAIN_ONLY:
            raise ApiError(403, "Bu belge yalnızca ilgili işlem uçlarıyla değiştirilebilir.", "domain")
        w.need(*rules.DOC_WRITE.get(name, {"admin.users"}))
        data = body.data
        old, _ = db.get_doc(name)
        approved = None
        with w.domain():
            if name == "policy":
                from dataclasses import asdict
                known = {f for f in SecurityPolicy.__dataclass_fields__}
                try:
                    pol = SecurityPolicy(**{k: v for k, v in data.items() if k in known})
                except TypeError:
                    raise ApiError(400, "Geçersiz politika.", "invalid") from None
                pol.validate()
                data = asdict(pol)
                if data != asdict(SecurityPolicy.load()):
                    approved = pol.check_change(SecurityPolicy.load(), w.staff, _cosign(body.cosign))
            elif name == "notify":
                data = notify_mod.validate_rules(data)
        try:
            ver = db.put_doc(name, data, body.version, by=w.staff)
        except DocConflict:
            raise ApiError(409, "Belge başka bir istasyonda değiştirildi.", "conflict") from None
        _doc_audit(w, name, old or {}, data, approved)
        return {"version": ver}

    # ------------------------------------------------------------ e-posta bildirimi
    @app.get("/v2/notify/smtp")
    def smtp_get(w: Who = Depends(who)):
        w.need("notify.manage")
        with w.domain():
            cfg = notify_mod.load_smtp()
        return dict({k: v for k, v in cfg.items() if k != "password"}, password_set=bool(cfg.get("password")))

    @app.put("/v2/notify/smtp")
    def smtp_put(body: SmtpIn, w: Who = Depends(who)):
        me = w.need("notify.manage")
        with w.domain():
            cfg = notify_mod.save_smtp(body.model_dump(), me)
        return dict({k: v for k, v in cfg.items() if k != "password"}, password_set=bool(cfg.get("password")))

    @app.post("/v2/notify/test")
    def smtp_test(body: MailTestIn, w: Who = Depends(who)):
        me = w.need("notify.manage")
        with w.domain():
            notify_mod.send_test(me, body.to.strip())
        return {"ok": True}

    def _notify_request(station: str, user: str, body: dict, offline: bool) -> Optional[dict]:
        """İstasyonun bildirim kaydı isteği. Onay olduğu gibi yazılır (None döner); bildirim isteği sunucuda
        kurala göre işlenir: alıcılar belirlenir, BILDIRIM kaydı yazılır, e-posta sunucudan gönderilir."""
        ev = body.get("event")
        if ev not in rules.NOTIFY_CLIENT_EVENTS:
            raise ApiError(403, "Bildirim kayıtlarını sunucu yazar; istasyon yalnızca istek ve onay gönderebilir.",
                           "forbidden")
        if ev != notify_mod.EV_REQUEST:
            return None
        d = body.get("details") if isinstance(body.get("details"), dict) else {}
        cat = d.get("category")
        if cat not in notify_mod.CATEGORIES:
            raise ApiError(400, "Bilinmeyen olay türü.", "invalid")
        actor = str(body.get("actor") or user or "system")[:16]
        extra = {}
        if user and actor != "anonim":
            extra["requested_by"] = user
        if offline:
            extra.update(offline=True, requested_at=str(body.get("ts", ""))[:19])
        with use_store(ServerStore(db, station, user)), station_context(station):
            notify_mod.post(cat, str(d.get("key", ""))[:200], str(d.get("subject", ""))[:160],
                            str(d.get("body", ""))[:3000], str(d.get("ref", ""))[:80], actor, extra)
        return {"queued": True, "event": ev}

    def _doc_audit(w: Who, name: str, old: dict, new: dict, approved: Optional[str] = None) -> None:
        """Politika ve bildirim kuralı değişikliği sunucuda kayda geçer (istemci bu kaydı atlayamaz)."""
        st = ServerStore(db, w.station, w.staff)
        ts = datetime.now().isoformat(timespec="seconds")
        if name == "policy":
            base = SecurityPolicy()
            diff = {k: f"{old.get(k, getattr(base, k, None))} -> {v}" for k, v in new.items()
                    if old.get(k, getattr(base, k, None)) != v}
            if diff and approved:
                diff["approved_by"] = approved
            if diff:
                st.append("audit", {"ts": ts, "actor": w.staff, "event": "POLICY_CHANGE", "details": diff})
        elif name == "notify":
            st.append("audit", {"ts": ts, "actor": w.staff, "event": "NOTIFY_RULES_CHANGE", "details": {
                "enabled": new.get("enabled"),
                "active": [c for c, v in (new.get("categories") or {}).items() if v.get("enabled")],
                "escalation_minutes": new.get("escalation_minutes"),
                "escalation_roles": new.get("escalation_roles")}})

    # ------------------------------------------------------------ kayıtlar
    @app.get("/v2/log/{name}")
    def log_read(name: str, after: int = 0, w: Who = Depends(who)):
        if name not in LOGS:
            raise ApiError(404, "Bulunamadı.", "not_found")
        w.need()
        scope = rules.log_read_scope(w.actor, name)
        if scope == "none":
            raise ApiError(403, "Bu kaydı görme yetkiniz yok.", "forbidden")
        rows, nxt = db.read(name, max(0, after), own=w.staff if scope == "own" else None)
        return {"rows": rows, "next": nxt, "scope": scope}

    @app.get("/v2/log/{name}/verify")
    def log_verify(name: str, w: Who = Depends(who)):
        if name not in LOGS:
            raise ApiError(404, "Bulunamadı.", "not_found")
        w.need()
        ok, bad, total = db.verify(name)
        return {"ok": ok, "first_bad": bad, "total": total}

    @app.post("/v2/log/{name}")
    async def log_append(name: str, request: Request, x_station_key: str = Header(default=""),
                         authorization: str = Header(default=""), x_spool_user: str = Header(default=""),
                         x_spool_session: str = Header(default="")):
        if name not in LOGS:
            raise ApiError(404, "Bulunamadı.", "not_found")
        try:
            body = await request.json()
        except BodyTooLarge:
            raise
        except Exception:
            raise ApiError(400, "Geçersiz JSON.", "invalid") from None
        if not isinstance(body, dict):
            raise ApiError(400, "Kayıt bir nesne olmalı.", "invalid")
        from starlette.concurrency import run_in_threadpool
        return await run_in_threadpool(_append, request, name, body, x_station_key, authorization, x_spool_user,
                                       x_spool_session)

    def _append(request: Request, name: str, body: dict, key: str, authorization: str, spool_user: str,
                spool_sid: str) -> dict:
        rule = rules.LOG_RULES[name]
        for k in ("prev", "hash", "pending", "station", "by", "offline", "unverified", "claimed_by", "imported"):
            body.pop(k, None)
        actor_field = body.get("actor")
        anonymous = name in rules.ANONYMOUS_LOGS and actor_field == "anonim"
        if spool_user:                                         # çevrimdışı kuyruktan gelen kayıt
            w = _who(request, key, "", False)
            if actor_field not in (None, spool_user) and actor_field not in rule["actors"]:
                raise ApiError(403, "Kayıt başka bir personel adına yazılamaz.", "actor")
            body["offline"] = True
            verified = db.session_known(spool_sid, spool_user, w.station)
            if name == "notify":
                res = _notify_request(w.station, spool_user if verified else "", body, True)
                if res is not None:
                    return res
            if not anonymous:
                if verified:
                    body["by"] = spool_user
                else:
                    body.update(claimed_by=spool_user[:16], unverified=True)
                body["station"] = w.station
            return db.append(name, body)
        w = _who(request, key, authorization, False)
        if w.actor is None:
            allowed = rules.STATION_ONLY_APPEND.get(name, set())
            if actor_field not in allowed:
                raise ApiError(401, "Bu kayıt için oturum açılmalıdır.", "login_required")
            if name == "notify":
                res = _notify_request(w.station, "", body, False)
                if res is not None:
                    return res
            body["station"] = w.station
            return db.append(name, body)
        me = w.actor
        if not rules.any_of(me, rule["append"]):
            raise ApiError(403, f"'{me.role_label}' rolü bu kayda yazamaz.", "forbidden")
        if actor_field not in (None, me.staff_id) and actor_field not in rule["actors"]:
            raise ApiError(403, "Kayıt başka bir personel adına yazılamaz.", "actor")
        if name == "notify":
            res = _notify_request(w.station, me.staff_id, body, False)
            if res is not None:
                return res
        if not anonymous:
            body["by"] = me.staff_id
            body["station"] = w.station
        return db.append(name, body)

    return app


def system_event(db: ServerDB, event: str, details: dict) -> None:
    """Sunucunun kendi olayları (başlatma vb.) denetim kaydına 'system' olarak yazılır."""
    try:
        db.append("audit", {"ts": datetime.now().isoformat(timespec="seconds"), "actor": "system", "event": event,
                            "details": details, "station": SERVER_STATION})
    except Exception:          # pragma: no cover
        log.exception("Sunucu olayı yazılamadı")


__all__ = ["create_app", "ApiError", "system_event", "require"]
