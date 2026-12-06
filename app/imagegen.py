"""Image generation: Cloudflare Workers AI first ("CF"), then three cookie accounts (A, then B, then C).

Cloudflare (FLUX.2 klein 9B) uses an API token and is free for about 7 pictures a day.
Account A is Bing Image Creator when a Bing "_U" cookie is set (BING_HARDCODED_U / BING_U), otherwise Gemini.
Accounts B and C are Gemini. When an account's cookie stops working it is marked dead, the next account is
used, and an alert email (to ALERT_EMAIL_TO) explains how to put a fresh cookie in app/config.py.
"""

import asyncio
import html
import logging
import os
import re
import tempfile
import urllib.parse
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx

import base64

from .config import (BING_HARDCODED_U, CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN,
                     CLOUDFLARE_API_TOKEN_SCRAMBLED, GEMINI_FULL_COOKIES,
                     GEMINI_HARDCODED, get_settings)

os.environ.setdefault("GEMINI_COOKIE_PATH", str(get_settings().data_dir / "gemini_cookies"))

from curl_cffi.requests import Cookies  # noqa: E402
from gemini_webapi import GeminiClient  # noqa: E402
from gemini_webapi.exceptions import (  # noqa: E402
    AuthError, TemporarilyBlockedError, UsageLimitExceededError,
)
from gemini_webapi.types.image import GeneratedImage  # noqa: E402

from . import emailer  # noqa: E402
from .store import get_store  # noqa: E402

log = logging.getLogger("gemini")
SLOTS = ("CF", "A", "B", "C")  # CF = Cloudflare, tried first


class ImageGenError(RuntimeError):
    pass


class NoImageReturned(ImageGenError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_cookie_line(line: str) -> dict[str, str]:
    """'a=1; b=2' (a browser's Cookie header, with or without "Cookie:" in front) -> {"a": "1", "b": "2"}."""
    line = (line or "").strip()
    if line.lower().startswith("cookie:"):
        line = line[7:]
    out = {}
    for part in line.split(";"):
        name, sep, value = part.strip().partition("=")
        if sep and name.strip():
            out[name.strip()] = value.strip().strip('"')
    return out


def gemini_cookie_line(slot: str) -> dict[str, str]:
    """All the browser cookies given for a Gemini account (empty when only the two main ones were given)."""
    return parse_cookie_line(GEMINI_FULL_COOKIES.get(slot) or getattr(get_settings(), f"gemini_{slot.lower()}_cookies", ""))


def cloudflare_creds() -> tuple[str, str]:
    """(account id, token). The token: app/config.py, then .env / Render, then the scrambled copy in app/config.py."""
    s = get_settings()
    token = (CLOUDFLARE_API_TOKEN or s.cloudflare_api_token or "").strip()
    if not token and CLOUDFLARE_API_TOKEN_SCRAMBLED:
        token = base64.b64decode(CLOUDFLARE_API_TOKEN_SCRAMBLED).decode()[::-1].strip()
    return (CLOUDFLARE_ACCOUNT_ID or s.cloudflare_account_id or "").strip(), token


def is_cloudflare(slot: str) -> bool:
    return slot == "CF"


def picture_size(prompt: str) -> tuple[int, int]:
    """Width and height for the shape the prompt asks for (the designer crops the rest)."""
    p = prompt.lower()
    for shape, size in (("portrait 1:2", (768, 1536)), ("portrait 4:5", (1024, 1280)),
                        ("landscape 3:2", (1536, 1024)), ("landscape 4:3", (1280, 960))):
        if shape in p:
            return size
    return 1024, 1024


class CloudflareLimited(ImageGenError):
    """The free daily Cloudflare allowance is used up (it resets at midnight UTC)."""


class CloudflareClient:
    """Cloudflare Workers AI text-to-image (default FLUX.2 klein 9B), with an API token."""

    API = "https://api.cloudflare.com/client/v4"

    def __init__(self, account: str, token: str, model: str):
        self.account, self.model = account, model
        self.http = httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=180)

    async def close(self):
        await self.http.aclose()

    async def check(self):
        r = await self.http.get(f"{self.API}/user/tokens/verify")
        if r.status_code != 200 or (r.json().get("result") or {}).get("status") != "active":
            raise AuthError(f"Cloudflare token not accepted (HTTP {r.status_code})")

    @staticmethod
    def _problem(r: httpx.Response, data: dict) -> Exception:
        errors = data.get("errors") or []
        text = "; ".join(f"{e.get('code')}: {e.get('message')}" for e in errors) or r.text[:300]
        low = text.lower()
        if r.status_code in (401, 403) or any(e.get("code") in (10000, 9109) for e in errors):
            return AuthError(f"Cloudflare token not accepted ({text})")
        if r.status_code == 429 or "neurons" in low or "allocation" in low or "4006" in low:
            return CloudflareLimited(f"Cloudflare daily free allowance used up ({text})")
        return ImageGenError(f"Cloudflare did not make the picture (HTTP {r.status_code}: {text})")

    async def generate(self, prompt: str) -> bytes:
        width, height = picture_size(prompt)
        url = f"{self.API}/accounts/{self.account}/ai/run/{self.model}"
        r = await self.http.post(url, json={"prompt": prompt[:2048], "width": width, "height": height})
        data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if not data.get("success") and "multipart" in str(data).lower():  # some image models only take form data
            r = await self.http.post(url, files={"prompt": (None, prompt[:2048]), "width": (None, str(width)),
                                                 "height": (None, str(height))})
            data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        image = (data.get("result") or {}).get("image") if data.get("success") else None
        if not image:
            raise self._problem(r, data)
        return base64.b64decode(image)


def bing_cookie() -> str:
    return (BING_HARDCODED_U or get_settings().bing_u or "").strip()


def is_bing(slot: str) -> bool:
    return slot == "A" and bool(bing_cookie())


class BingBlocked(ImageGenError):
    """Bing refused this prompt (its content rules); another account may still make it."""


class BingClient:
    """Bing Image Creator (bing.com/images/create), logged in with the "_U" cookie.
    Fast "boosts" are used while there are any, then Bing's free slower queue."""

    BASE = "https://www.bing.com"
    HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
                             "Chrome/131.0 Safari/537.36",
               "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
               "Accept-Language": "en-US,en;q=0.9", "Referer": "https://www.bing.com/images/create"}
    IMG_RE = re.compile(r'src="(https://tse\d*\.mm\.bing\.net/th/id/OIG[^"]+)"')

    def __init__(self, u: str, proxy: str | None = None):
        self.http = httpx.AsyncClient(headers=self.HEADERS, cookies={"_U": u}, proxy=proxy, timeout=60)

    async def close(self):
        await self.http.aclose()

    async def check(self):
        r = await self.http.get(f"{self.BASE}/images/create", follow_redirects=True)
        if r.status_code != 200 or '"isSignedIn":true' not in r.text:
            raise AuthError(f"Bing cookie is logged out (HTTP {r.status_code})")

    @staticmethod
    def _bing_error(r: httpx.Response) -> str:
        """What Bing said when it did not start a picture: its message, plus details for finding the cause."""
        said = [html.unescape(m).strip() for m in re.findall(r'class="gil_err_(?:mt|sbt)"[^>]*>([^<]+)', r.text)]
        where = (r.headers.get("location") or str(r.url)).split("?")[0].replace("https://www.bing.com", "")
        return f"{' / '.join(said) or 'no message'} (HTTP {r.status_code} {where}" + (
            ", not signed in" if '"isSignedIn":true' not in r.text and r.status_code == 200 else "") + ")"

    async def _start(self, prompt: str) -> str:
        """Ask Bing to start the picture; returns its request id."""
        q = urllib.parse.quote(prompt)
        errors = []
        for attempt in range(2):
            if attempt:
                await asyncio.sleep(6)
            # open the page first, like a browser, so Bing's own session cookies are fresh
            await self.http.get(f"{self.BASE}/images/create", follow_redirects=True)
            for rt in ("4", "3"):  # 4 = fast (uses a boost), 3 = free slower queue
                r = await self.http.post(f"{self.BASE}/images/create?q={q}&rt={rt}&FORM=GENCRE",
                                         data={"q": prompt, "qs": "ds"},
                                         headers={"Origin": self.BASE, "Sec-Fetch-Site": "same-origin",
                                                  "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"})
                m = re.search(r"[?&]id=([^&]+)", r.headers.get("location") or "")
                if r.status_code in (301, 302) and m:
                    return m.group(1)
                if "login.live.com" in (r.headers.get("location") or "") or r.status_code in (401, 403):
                    raise AuthError(f"Bing cookie is logged out (HTTP {r.status_code})")
                errors.append(f"rt{rt}: {self._bing_error(r)}")
                if any(w in errors[-1].lower() for w in ("blocked", "content policy", "unsafe")):
                    raise BingBlocked("Bing blocked the prompt: " + errors[-1])
        raise ImageGenError("Bing did not start the picture: " + " | ".join(errors))

    async def generate(self, prompt: str) -> bytes:
        q = urllib.parse.quote(prompt)
        rid = await self._start(prompt)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 300
        while loop.time() < deadline:
            await asyncio.sleep(4)
            r = await self.http.get(f"{self.BASE}/images/create/async/results/{rid}?q={q}")
            urls = [html.unescape(u) for u in self.IMG_RE.findall(r.text)]
            if urls:
                img = await self.http.get(urls[0], follow_redirects=True)
                img.raise_for_status()
                return img.content
            if "gil_err" in r.text:
                err = re.search(r'class="gil_err_(?:mt|sbt)"[^>]*>([^<]+)', r.text)
                raise BingBlocked("Bing did not make the picture: " + (html.unescape(err.group(1)) if err else "unsafe"))
        raise ImageGenError("Bing took more than 5 minutes to make the picture")


class GeminiPool:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.clients: dict[str, GeminiClient | BingClient | CloudflareClient] = {}

    # ----- cookies and status (kept in the store so they survive restarts) -----

    async def cookies(self, slot: str) -> tuple[str, str]:
        """The cookie to use for an account.

        The app saves Gemini's refreshed copy of the cookie (so restarts keep working). A cookie you put in
        .env (or Render's Environment tab) wins whenever it is new: a different login, or the same login with a
        fresh __Secure-1PSIDTS that you pasted. Otherwise the newest refreshed copy is used."""
        if is_cloudflare(slot):
            account, token = cloudflare_creds()
            return (token if account else ""), ""
        if is_bing(slot):
            return bing_cookie(), ""
        s = get_settings()
        store = get_store()
        env_psid = (getattr(s, f"gemini_{slot.lower()}_1psid") or "").strip()
        env_ts = (getattr(s, f"gemini_{slot.lower()}_1psidts") or "").strip()
        if GEMINI_HARDCODED.get(slot):  # cookies written in app/config.py win over .env / Render
            env_psid, env_ts = (v.strip() for v in GEMINI_HARDCODED[slot])
        full = gemini_cookie_line(slot)
        if full.get("__Secure-1PSID"):  # the whole cookie line wins over everything else
            env_psid, env_ts = full["__Secure-1PSID"], full.get("__Secure-1PSIDTS", "")
        saved = await store.get_setting(f"gemini_cookie_{slot}") or {}
        if env_psid:
            same_login = saved.get("psid") == env_psid
            if same_login and "env_psidts" not in saved:
                saved = {**saved, "env_psidts": env_ts}  # older saved copy: remember which .env value it came from
                await store.set_setting(f"gemini_cookie_{slot}", saved)
            elif not same_login or saved.get("env_psidts") != env_ts:
                saved = {"psid": env_psid, "psidts": env_ts, "env_psidts": env_ts, "saved_at": _now()}
                await store.set_setting(f"gemini_cookie_{slot}", saved)
                await store.set_setting(f"gemini_status_{slot}", {"state": "unknown", "checked_at": _now()})
                log.info("New cookie for Gemini account %s taken from the environment", slot)
        if saved.get("psid"):
            return saved["psid"], saved.get("psidts", "")
        return env_psid, env_ts

    async def status(self, slot: str) -> dict:
        psid, _ = await self.cookies(slot)
        st = await get_store().get_setting(f"gemini_status_{slot}") or {}
        if not psid:
            st = {**st, "state": "missing"}
        return {"slot": slot, "state": st.get("state", "unknown"), "error": st.get("error"),
                "checked_at": st.get("checked_at"), "last_ok": st.get("last_ok")}

    async def _set_status(self, slot: str, state: str, error: str | None = None):
        store = get_store()
        prev = await store.get_setting(f"gemini_status_{slot}") or {}
        st = {**prev, "state": state, "error": error, "checked_at": _now()}
        if state == "ok":
            st["last_ok"] = _now()
        await store.set_setting(f"gemini_status_{slot}", st)
        if state == "dead" and prev.get("state") != "dead":
            others = [f"{s}: {(await self.status(s))['state']}" for s in SLOTS if s != slot]
            await emailer.alert_cookie_dead(slot, error or "", others)

    async def _persist_rotated(self, slot: str, client: GeminiClient):
        """Gemini refreshes __Secure-1PSIDTS over time; save the newest value so a restart keeps working."""
        if not isinstance(client, GeminiClient):
            return
        try:
            jar = {c.name: c.value for c in client.cookies.jar}
        except Exception:
            return
        store = get_store()
        saved = await store.get_setting(f"gemini_cookie_{slot}") or {}
        psid, psidts = await self.cookies(slot)
        new_ts = jar.get("__Secure-1PSIDTS")
        if new_ts and jar.get("__Secure-1PSID") == psid and new_ts != psidts:
            await store.set_setting(f"gemini_cookie_{slot}", {**saved, "psid": psid, "psidts": new_ts, "saved_at": _now()})

    # ----- clients -----

    async def _drop_client(self, slot: str):
        client = self.clients.pop(slot, None)
        if client:
            try:
                await client.close()
            except Exception:
                pass

    async def _client(self, slot: str) -> GeminiClient | BingClient | CloudflareClient:
        if slot in self.clients:
            return self.clients[slot]
        psid, psidts = await self.cookies(slot)
        if not psid:
            raise AuthError(f"No cookie saved for account {slot}")
        if is_cloudflare(slot):
            cf = CloudflareClient(cloudflare_creds()[0], psid, get_settings().cloudflare_image_model)
            try:
                await cf.check()
            except BaseException:
                await cf.close()
                raise
            self.clients[slot] = cf
            return cf
        if is_bing(slot):
            bing = BingClient(psid, proxy=get_settings().gemini_proxy or None)
            try:
                await bing.check()
            except BaseException:
                await bing.close()
                raise
            self.clients[slot] = bing
            return bing
        client = GeminiClient(psid, psidts or None, proxy=get_settings().gemini_proxy or None)
        extra = {k: v for k, v in gemini_cookie_line(slot).items() if k not in ("__Secure-1PSID", "__Secure-1PSIDTS")}
        if extra:  # Google now also wants Gemini's OSID cookie and the other Google cookies (Nov 2026 change)
            jar = Cookies()
            for name, value in extra.items():
                host_only = name in ("OSID", "__Secure-OSID", "__Host-GAPS")
                jar.set(name, value, domain="gemini.google.com" if host_only else ".google.com", secure=True)
            client.cookies = jar
        try:
            # a logged-out cookie can leave Google redirecting to its sign-in page and the login waiting forever
            await asyncio.wait_for(client.init(timeout=120, auto_close=False, auto_refresh=True, refresh_interval=600), 150)
        except asyncio.TimeoutError:
            try:
                await asyncio.wait_for(client.close(), 10)
            except BaseException:
                pass
            raise AuthError("Google did not log in with this cookie within 150 seconds (it sends it to the sign-in page)")
        if not client._check_account_status():
            status = getattr(client.account_status, "name", str(client.account_status))
            await client.close()
            raise AuthError(f"Google account not usable for Gemini ({status})")
        self.clients[slot] = client
        await self._persist_rotated(slot, client)
        return client

    async def check(self, slot: str) -> dict:
        """Fresh login test for one account (no image is generated)."""
        async with self.lock:
            await self._drop_client(slot)
            try:
                await self._client(slot)
                await self._set_status(slot, "ok")
            except AuthError as e:
                await self._set_status(slot, "missing" if "No cookie" in str(e) else "dead", str(e))
            except Exception as e:
                await self._set_status(slot, "error", f"{type(e).__name__}: {e}")
        return await self.status(slot)

    # ----- generation -----

    async def _generate_with(self, slot: str, prompt: str) -> bytes:
        client = await self._client(slot)
        if isinstance(client, (BingClient, CloudflareClient)):
            return await client.generate(prompt)
        chat = client.start_chat(model=get_settings().gemini_model or None)
        out = await chat.send_message(prompt)
        images = [i for i in out.images if isinstance(i, GeneratedImage)]
        if not images:
            # Gemini sometimes answers with a question first; nudge it once in the same chat.
            out = await chat.send_message("Please generate the image now exactly as described, with no text in it.")
            images = [i for i in out.images if isinstance(i, GeneratedImage)]
        if not images:
            raise NoImageReturned(f"Gemini replied without an image: {(out.text or '')[:300]}")
        tmp = Path(tempfile.gettempdir()) / "post-agent"
        path = await images[0].save(path=str(tmp), filename=f"{uuid.uuid4().hex}.png", full_size=True)
        data = Path(path).read_bytes()
        Path(path).unlink(missing_ok=True)
        await self._persist_rotated(slot, client)
        return data

    async def generate(self, prompt: str, only_slot: str | None = None) -> tuple[bytes, str]:
        """Returns (image bytes, slot used). Tries Cloudflare, then A, B, C (or only `only_slot`)."""
        errors = []
        async with self.lock:
            for slot in ([only_slot] if only_slot else SLOTS):
                st = await self.status(slot)
                if st["state"] == "missing":
                    continue
                try:
                    data = await self._generate_with(slot, prompt)
                    await self._set_status(slot, "ok")
                    return data, slot
                except NoImageReturned:
                    raise
                except BingBlocked as e:
                    errors.append(f"{slot}: {e}")  # the account is fine; the next account may accept the prompt
                except AuthError as e:
                    await self._drop_client(slot)
                    await self._set_status(slot, "dead", str(e))
                    errors.append(f"{slot}: cookie expired ({e})")
                except (UsageLimitExceededError, TemporarilyBlockedError, CloudflareLimited) as e:
                    await self._set_status(slot, "limited", str(e))
                    errors.append(f"{slot}: usage limit ({e})")
                except Exception as e:
                    await self._drop_client(slot)
                    await self._set_status(slot, "error", f"{type(e).__name__}: {e}")
                    errors.append(f"{slot}: {type(e).__name__}: {e}")
                    log.exception("Gemini account %s failed", slot)
        if not errors:
            raise ImageGenError("No picture account set: add the Cloudflare token or cookies in app/config.py.")
        raise ImageGenError("All picture accounts failed. " + " | ".join(errors))

    async def describe(self, prompt: str, pictures: list[bytes]) -> tuple[str, str]:
        """Backup for looking at the client's own pictures: Gemini reads them and answers in text.
        Returns (answer, slot). Cookie states are left to the regular checks."""
        tmp = Path(tempfile.gettempdir()) / "post-agent"
        tmp.mkdir(parents=True, exist_ok=True)
        paths = []
        for data in pictures:
            p = tmp / f"look-{uuid.uuid4().hex}.jpg"
            p.write_bytes(data)
            paths.append(p)
        errors = []
        try:
            async with self.lock:
                for slot in SLOTS:
                    if is_cloudflare(slot) or is_bing(slot) or (await self.status(slot))["state"] in ("missing", "dead"):
                        continue  # Cloudflare and Bing only make pictures; they can't look at them
                    try:
                        client = await self._client(slot)
                        out = await client.generate_content(prompt, files=[str(p) for p in paths], temporary=True)
                        if (out.text or "").strip():
                            return out.text, slot
                        errors.append(f"{slot}: empty answer")
                    except Exception as e:
                        await self._drop_client(slot)
                        errors.append(f"{slot}: {type(e).__name__}: {e}")
        finally:
            for p in paths:
                p.unlink(missing_ok=True)
        raise ImageGenError("Gemini could not look at the pictures: " + (" | ".join(errors) or "no working Gemini account"))

    async def health_loop(self):
        """Test every cookie shortly after start and then every few hours. In between, save the
        cookie values Gemini refreshes in the background, so a Render restart doesn't lose them."""
        every = max(get_settings().gemini_health_check_hours, 0.5) * 3600
        next_check = asyncio.get_running_loop().time() + 30
        while True:
            await asyncio.sleep(30 if not self.clients else 600)
            for slot, client in list(self.clients.items()):
                try:
                    await self._persist_rotated(slot, client)
                except Exception:
                    log.exception("Could not save refreshed cookie for %s", slot)
            if asyncio.get_running_loop().time() < next_check:
                continue
            next_check = asyncio.get_running_loop().time() + every
            for slot in SLOTS:
                try:
                    if (await self.status(slot))["state"] != "missing":
                        await self.check(slot)
                except Exception:
                    log.exception("Cookie health check failed for %s", slot)


pool = GeminiPool()
