"""HAFIZTECH configuration — everything from environment, no secrets in code."""
import os


def _bool(name: str, default: bool = False) -> bool:
    v = os.environ.get(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


class Settings:
    db_path: str = os.environ.get("HAFIZTECH_DB", os.path.join(os.path.dirname(__file__), "..", "hafiztech.db"))
    host: str = os.environ.get("HAFIZTECH_HOST", "127.0.0.1")
    port: int = int(os.environ.get("HAFIZTECH_PORT", "8000"))

    # Login: email code
    smtp_host: str = os.environ.get("SMTP_HOST", "")
    smtp_port: int = int(os.environ.get("SMTP_PORT", "587"))
    smtp_user: str = os.environ.get("SMTP_USER", "")
    smtp_pass: str = os.environ.get("SMTP_PASS", "")
    smtp_from: str = os.environ.get("SMTP_FROM", os.environ.get("SMTP_USER", ""))
    smtp_use_tls: bool = _bool("SMTP_USE_TLS", True)

    # Login: Google OAuth
    google_client_id: str = os.environ.get("GOOGLE_CLIENT_ID", "")
    google_client_secret: str = os.environ.get("GOOGLE_CLIENT_SECRET", "")
    app_url: str = os.environ.get("APP_URL", "http://127.0.0.1:8000")

    # Koneksi GitHub via OAuth (3 Des 2026): client dari GitHub OAuth App
    # milik owner — dibuat di GitHub (Settings > Developer settings >
    # OAuth Apps), lalu diisi ke Dokploy sebagai env. Sampai terisi,
    # tombol OAuth GitHub memberi 503 yang jujur.
    github_client_id: str = os.environ.get("GITHUB_CLIENT_ID", "")
    github_client_secret: str = os.environ.get("GITHUB_CLIENT_SECRET", "")

    # Registration contact shown to unlisted emails (agreed text)
    registration_contact: str = os.environ.get(
        "REGISTRATION_CONTACT", "ashabulymn@gmail.com atau wa.me/6289655455661"
    )

    # Owner bootstrap: first account that logs in becomes owner unless an
    # owner email is set; that email is always treated as the owner account.
    owner_email: str = os.environ.get("OWNER_EMAIL", "").strip().lower()

    # Dev helper: when true, request-code returns the code in the response
    # (local testing only — never enable on a public deployment).
    allow_dev_code: bool = _bool("ALLOW_DEV_CODE", False)

    # TEMPORARY direct login (until SMTP is configured): when true, the
    # owner email may log in without an email code via /api/auth/direct-login.
    # Owner-only, env-gated. Disable (remove the env var) once SMTP works.
    temp_direct_login: bool = _bool("TEMP_DIRECT_LOGIN", False)

    code_ttl_minutes: int = 10
    session_ttl_days: int = 30

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host and self.smtp_user and self.smtp_pass)

    @property
    def oauth_configured(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def github_oauth_configured(self) -> bool:
        return bool(self.github_client_id and self.github_client_secret)


settings = Settings()
