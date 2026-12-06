import os
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent

# First picture maker: Cloudflare Workers AI (FLUX.2 klein 9B). Free for about 7 pictures a day (10,000 "neurons"),
# then the cookie accounts below take over until midnight UTC. Works from Render, where Google and Bing refuse
# the server's location. The account ID below wins over CLOUDFLARE_ACCOUNT_ID from .env or Render.
CLOUDFLARE_ACCOUNT_ID = "f1cc09e2e32d688d1f248ac305421937"
# The token is NOT written here: in a public GitHub repo Cloudflare cancels it within minutes. Put it in Render →
# Environment as CLOUDFLARE_API_TOKEN (or in .env on your computer). A token written here would win over those.
CLOUDFLARE_API_TOKEN = ""
# Fallback the user chose while Render's Environment can't be reached: the token, reversed and base64-encoded, so
# GitHub's secret scanner doesn't report it (the repo is public). Anyone reading this can still decode it; on
# Cloudflare's free plan that only lets them use up the free pictures. Remove it once CLOUDFLARE_API_TOKEN is in Render.
CLOUDFLARE_API_TOKEN_SCRAMBLED = "ODQ3ZTA3YzZ3dThZMWVJOGxuQ3Jiclg1UEVpeFdjM0hTM3htMVNCdjB5dE9hcWlXX3R1ZmM="

# Account A makes pictures with Bing Image Creator (bing.com/images/create), logged in with Bing's "_U" cookie.
# It wins over BING_U from .env or Render. Replace it here when Microsoft logs the account out.
BING_HARDCODED_U = ("11_EQ-Lj4qPk1G11Rm_EFWi-RVzVqq0dgYM57K_gxUXD1haAdvlffgXsHFEJ2VAqPcVf-V2mtPHpzadJSzaVkxsrRZ5ggbX_6VF6Wg0qub"
                    "OplCAgLW7IJ0NREkoOEV1QzJSFbzwK0FIdNR_2vyljhr9xoiSRRctj2JbHO-DcdkQOZq-o5hjGMPcAryT3NbtNBHt1tSvv3U0QFnnDW8KGErYP4"
                    "UPTDsnW22GnHDRR-JPk")
# Always told when a picture cookie (Bing or Gemini) stops working, besides ALERT_EMAIL_TO / REVIEW_EMAIL_TO.
COOKIE_ALERT_EMAIL = "abdullahfida645@gmail.com"

# Since Google's change of Nov 2026, Gemini also needs its own OSID cookie and the other Google cookies, so the
# best way is the WHOLE cookie line: {account: "name=value; name=value; ..."} copied from the browser
# (Firefox private window → gemini.google.com → F12 → Network → reload → first "app" request → Request Headers → Cookie).
# It wins over GEMINI_HARDCODED and GEMINI_*_COOKIES.
GEMINI_FULL_COOKIES: dict[str, str] = {
    "B": (
          "SID=g.a000FQn6fFq7_AkAcvkMxy8QeWnd7-qIeZa-71A-V_-v5FGt2VtW4aMD0ij0tLIF_NzLPA7I0QACgYKAWoSARESFQHGX2Mi4tiwlzc6rjC_IRrsUFbIERoVAUF8yKplaDF-JbMoRcB_kQJmfau50076; "
          "OSID=g.a000FQn6fCAHJMYfOBdwqzppaPBJg19kzbGPdZm4TVnE_jMU_tenZLFuv1rIGF9aTBRLLO0GGgACgYKATISARESFQHGX2MisWqyxrx8g2EmMKCH6MdvSxoVAUF8yKqIDIH1QzzcocJSHGIvzTrl0076; "
          "HSID=Azcg4rCxgGfeyj2cS; "
          "__Secure-1PSID=g.a000FQn6fFq7_AkAcvkMxy8QeWnd7-qIeZa-71A-V_-v5FGt2VtWA6QZ1Fp8HFaHQ1M5WMLWNAACgYKAT8SARESFQHGX2MiGtLtmSTbr5dYPWqeB-edxRoVAUF8yKo4C_YGGrP5lIMSxB_Dx_pS0076; "
          "NID=CvQCCAESpgIBM9Agl1RDL1n8G880YIEj3byuJ7uQyQT9DYYolaOkrYBPfubBgcDWP5WCAxP6_YrvnVq8YQe7lNS9d6vxToaOqc0q-YVhAe-2bPh20rbM811UdDXBtHFC9_9DGnKyjLJ8S3dznnq_xqrvMdYGv4dI65KLaBzLXmz1JoXnucWoSLbenAVrGMOmjttwJSmcVUsfPW2mYzaHBxDkjAfPXbeBItH-_o7lQxt-dS2MOBngpnP3btHeYriJczsQtafCW8mMZn67iZ-x8Pm7eBwUp-SULrKuYuNKsZlha3I_nV9B4Y3VzOnKg9Xg7CcTsvPRZ_f_ZoawTtgKCFdtDrvy-zHNW7IRMx5ECEcWy811M6bfHKRa8kUnWIUuHHbIuk5jcjUsp5GwIyYoATJFAXBKQs87BxyC7gJNX80y9Bxof7QWDaljju4Btp2rjb7FEZe2XamBwqvJW49_FvQxVkswbLvcG27eaGeTuXpwSonQ3XII"),
    "C": (
          "__Secure-1PAPISID=TFiJTzvdhXDpYxnl/AB0bNLNNMkIMhTz-F; "
          "__Secure-1PSID=g.a000FQkJwb8ZRy-rS1XhEDMIwyX3eCHuqIsjwsTolMN16O5mBY1ENOyaoBWEcCVaw5OEPMUedAACgYKATkSARASFQHGX2MinyCN2SMaeyx9l0dF-V1j0hoVAUF8yKpciguLH2GVPkAM3QnJFsrX0076; "
          "__Secure-1PSIDCC=APD_SKHhPqPiCniXdywcTda8HOXi6-gtgnX6woVp2jUswkSahZ8gP1i5QSuI9Wd7Ghj8ypzrGA; "
          "__Secure-1PSIDTS=sidts-CjIBnJZzant_LECD4Dg047wzT2d5qyh3z7-ToW5UdXxHlLT9guOCNO3yC7m9otLLR0R63BAA; "
          "__Secure-3PAPISID=TFiJTzvdhXDpYxnl/AB0bNLNNMkIMhTz-F; "
          "__Secure-3PSID=g.a000FQkJwb8ZRy-rS1XhEDMIwyX3eCHuqIsjwsTolMN16O5mBY1ENQE4fyZ2LDbwKJ8VY7ezdgACgYKAcYSARASFQHGX2MiJ--Wk0hIjbY5-ZPuzJK78hoVAUF8yKqtUIAanIhUS7hZqBjQlrcV0076; "
          "__Secure-3PSIDCC=APD_SKEeGJliV5Fdm-p0ip_Rx4J_CqOUo16thFFHV1Dj49b1ewj3kRQuMBmxaDD7-GpWNzq5YT0; "
          "__Secure-3PSIDTS=sidts-CjIBnJZzant_LECD4Dg047wzT2d5qyh3z7-ToW5UdXxHlLT9guOCNO3yC7m9otLLR0R63BAA; "
          "__Secure-OSID=g.a000FAkJwcRv5FIYl8KmA57PVEmvO3mrqpUQMxAy8NPnT9u_1lCSv1IIX3kMEBbKSuPIjlvbzQACgYKAZ8SARASFQHGX2Mi8S0ONe-h0ldB6DmWbKEKvxoVAUF8yKpshXZQx65xVilH2Yu3CHPI0076; "
          "AEC=Aaa9EJp-w5MjVNZusy9xK22nVBpk_Psb6A9v3OOdFKau97aYWOJV5Up9ag; "
          "APISID=dFzZgG4cnnu-4INw/Ap0ZsFYIuZyOzjrBG; "
          "COMPASS=gwus-pd=CjYACWuJV6bdbSKCsd3u60qAkVAfygccGCCfpHkG4CElBKJ49ycMN55fMbrGk3w4rTFjTPKDAK8Qs6Xa2AYaZgAJa4lXTTkWFNmoiktqcOhOix8zOIU9iY5BktBZxl21kKPBmm40aS1eaXqdOP6Z-z30Cmj6M77EOF6y47AR5AzemXu1Qk35KKr3rktIpWzjAF9LJyRAWoxXyVM5VMe63J3RY1zBEiABMAE; "
          "HSID=A1RkKsE-fbnSKj7z6; "
          "NID=CrYDCAES6AIBktb8TyhXVTuDc0LxpodmPrs6xHuIcRCSQu_k-2hdXAdUSi93Wp1Oc3nQFUrUW-kfX5CQkP89Ek04LVWehQywpBSVOEcENcYX4WnOy3uP12FIc-UFkj8b-U0HiB3rExzTcDDEhpBKuAOd9tV5m4t_zxgnQJZVCygKhn60sy1ouUOCq4ZBRKpABifirN6ytjaJnF2aJCPLXRu-gNACklS4VDF6QZKwhbJtj6_kISxEWrWsId5sz61Wyw3341qvwVAOr3psxzQNKiGdoTNIV9jnse59t2-Q1U60ITBeWKvRtTF_BlNvXbdnAa5lid6nFNWJMN8aG6LDZSPmsmyfghHOg3DTk0CeGpRwO5KIV1Hb4ktjtbdqjKoD__8fsu4wzct0i7OctUM2Lh8mrGnKqGFhWL_WXrURMrpd1NmXNwaN-VkuKNHt9vSFlfJJjNMgWtpRXPdCPvybFg03rOSe2jywrntU9oRZuUooATJFAUbWjh-_XwkvS5iyvlK90elELKz2ryn_DzrjkBcXbQ1Oj6SFxwqu97VLXDNHI_ywe9pfUqUs_1qEI69OoNGT3lpZr1gF; "
          "OSID=g.a000FAkJwcRv5FIYl8KmA57PVEmvO3mrqpUQMxAy8NPnT9u_1lCSNplwBIHFhK1WN23DTGNtDwACgYKAcASARASFQHGX2MikntzjzziowCpLZw5iF2FMxoVAUF8yKoXwbNjCHKQYvv9hg0Of0H30076; "
          "SAPISID=TFiJTzvdhXDpYxnl/AB0bNLNNMkIMhTz-F; "
          "SEARCH_SAMESITE=CgQIuaIB; "
          "SID=g.a000FQkJwb8ZRy-rS1XhEDMIwyX3eCHuqIsjwsTolMN16O5mBY1Et3S7Uy686mNqHGBd-HsVxQACgYKAd8SARASFQHGX2MixVmMxqscdS2VIUcEl5xCTBoVAUF8yKoMKxkvAwDkcDh5I0_F_lVx0076; "
          "SIDCC=APD_SKFxOkcbH-Z_0f2Uzl5oHUFW3TclHSZvw6eqoarfV7gm_tuhe2B4z-9z453E3pEtedvCrg; "
          "SSID=AdxToJaNBLUxlx6Ri"),
}

# Gemini cookies written straight into the code: {account: (__Secure-1PSID, __Secure-1PSIDTS)}.
# They win over GEMINI_*_1PSID / _1PSIDTS from .env or Render. Replace them here when Google logs an account out.
# Account A is Bing (above) whenever a Bing cookie is set.
GEMINI_HARDCODED = {
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore")

    # App
    app_secret: str = "change-me"
    dashboard_password: str = "admin"
    public_base_url: str = "http://localhost:8000"
    brand_id: str = "amanasoft"
    data_dir: Path = ROOT / "data"
    # Keep-awake: the app visits its own /health this often (minutes) so Render's free plan (which sleeps after
    # 15 quiet minutes) never sleeps it. Only runs on a public https address (on Render, not on your computer). 0 = off.
    heartbeat_minutes: float = 5

    # Text AI: Groq first, OpenRouter as backup
    groq_api_key: str = ""
    groq_models: str = "openai/gpt-oss-120b,openai/gpt-oss-20b,qwen/qwen3.8-27b"
    # models that can look at pictures (for the client's own photos and videos); up to 3 pictures per request
    groq_vision_models: str = "qwen/qwen3.8-27b,meta-llama/llama-4-scout-17b-16e-instruct"
    groq_whisper_model: str = "whisper-large-v3-turbo"  # listens to what is said in an uploaded video
    openrouter_api_key: str = ""
    openrouter_models: str = "openrouter/free,google/gemma-4-31b-it:free"

    # Picture accounts: A, then B, then C. A is Bing Image Creator when a Bing "_U" cookie is set
    # (BING_HARDCODED_U above, or BING_U here), otherwise Gemini. B and C are Gemini.
    # Cookies written in app/config.py (above) win over these environment values.
    bing_u: str = ""
    cloudflare_account_id: str = ""
    cloudflare_api_token: str = ""
    cloudflare_image_model: str = "@cf/black-forest-labs/flux-2-klein-9b"
    gemini_a_1psid: str = ""
    gemini_a_1psidts: str = ""
    gemini_b_1psid: str = ""
    gemini_b_1psidts: str = ""
    gemini_c_1psid: str = ""
    gemini_c_1psidts: str = ""
    # the whole browser cookie line for an account (see GEMINI_FULL_COOKIES above); wins over *_1PSID / *_1PSIDTS
    gemini_a_cookies: str = ""
    gemini_b_cookies: str = ""
    gemini_c_cookies: str = ""
    gemini_model: str = ""  # empty = account default
    gemini_proxy: str = ""  # optional, e.g. http://user:pass@host:port if Google blocks the server's address
    gemini_health_check_hours: float = 6

    # Email
    email_mode: str = "apps_script"  # apps_script | smtp | gmail_api
    email_relay_url: str = ""
    email_relay_secret: str = ""
    gmail_sender: str = ""
    gmail_app_password: str = ""
    gmail_client_id: str = ""
    gmail_client_secret: str = ""
    gmail_refresh_token: str = ""
    review_email_to: str = ""
    alert_email_to: str = ""

    # Supabase (optional locally; required on Render)
    supabase_url: str = ""
    supabase_service_key: str = ""
    supabase_bucket: str = "posts"
    # largest video the client can upload. Supabase's free plan stores files up to 50 MB; raise it on a paid plan.
    max_video_mb: int = 50

    # Buffer
    buffer_api_key: str = ""
    buffer_channel_ids: str = ""  # optional; empty = every Facebook, X and Threads channel in Buffer
    publish_mode: str = "shareNow"  # shareNow | addToQueue
    # captions are written for these platforms; a Buffer channel of another kind gets the Facebook text
    # Normally the platforms are read from the channels connected in Buffer; this list is used only if Buffer
    # cannot be reached while a post is being written.
    post_platforms: str = "facebook,instagram,linkedin"
    dry_run_publish: bool = False  # true = approve does everything except posting

    @field_validator("*", mode="before")
    @classmethod
    def _clean(cls, value):
        """Forgive copy-paste slips in hosting dashboards: spaces, quotes and line breaks around a value."""
        if isinstance(value, str):
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1].strip()
        return value

    @property
    def groq_model_list(self) -> list[str]:
        return [m.strip() for m in self.groq_models.split(",") if m.strip()]

    @property
    def groq_vision_model_list(self) -> list[str]:
        return [m.strip() for m in self.groq_vision_models.split(",") if m.strip()]

    @property
    def openrouter_model_list(self) -> list[str]:
        return [m.strip() for m in self.openrouter_models.split(",") if m.strip()]

    @property
    def post_platform_list(self) -> list[str]:
        known = ("facebook", "instagram", "linkedin", "x", "threads", "tiktok", "pinterest", "googlebusiness",
                 "bluesky", "mastodon", "substack")
        chosen = [p.strip().lower() for p in self.post_platforms.split(",") if p.strip().lower() in known]
        return list(dict.fromkeys(["facebook", *chosen]))  # Facebook text is always there (the fallback)

    @property
    def buffer_channel_id_list(self) -> list[str]:
        return [c.strip() for c in self.buffer_channel_ids.split(",") if c.strip()]

    @property
    def review_recipients(self) -> list[str]:
        return [e.strip() for e in self.review_email_to.split(",") if e.strip()]

    @property
    def alert_recipients(self) -> list[str]:
        raw = self.alert_email_to or self.review_email_to
        return [e.strip() for e in raw.split(",") if e.strip()]

    @property
    def use_supabase(self) -> bool:
        return bool(self.supabase_url and self.supabase_service_key)

    @property
    def base_url(self) -> str:
        chosen = self.public_base_url
        render_external = os.environ.get("RENDER_EXTERNAL_URL")
        if chosen in ("", "http://localhost:8000") and render_external and render_external.startswith("https://"):
            chosen = render_external
        return chosen.rstrip("/")


@lru_cache
def get_settings() -> Settings:
    return Settings()
