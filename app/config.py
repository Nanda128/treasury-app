"""Settings, read once from environment variables."""

import os


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _int(name: str, default: int = 0) -> int:
    value = _env(name)
    return int(value) if value else default


# Web app
PUBLIC_URL = _env("PUBLIC_URL", "http://localhost:8000").rstrip("/")
SECRET_KEY = _env("SECRET_KEY", "dev-only-insecure-key")
CURRENCY = _env("CURRENCY", "€")
MAX_UPLOAD_MB = _int("MAX_UPLOAD_MB", 20)
DATA_DIR = _env("DATA_DIR", "/data")
# Who can submit:
#   code    - anyone with the link who enters ACCESS_CODE (no accounts)
#   discord - log in with Discord; must be a member of DISCORD_GUILD_ID
#   open    - anyone with the link (only for local testing)
AUTH_MODE = _env("AUTH_MODE", "code").lower()
ACCESS_CODE = _env("ACCESS_CODE")
if AUTH_MODE not in {"code", "discord", "open"}:
    raise SystemExit(f"AUTH_MODE must be code, discord or open (got {AUTH_MODE!r})")
if AUTH_MODE == "code" and not ACCESS_CODE:
    raise SystemExit("AUTH_MODE=code needs ACCESS_CODE to be set")

# Nextcloud (WebDAV, using a dedicated user + app password)
NEXTCLOUD_URL = _env("NEXTCLOUD_URL").rstrip("/")
NEXTCLOUD_USER = _env("NEXTCLOUD_USER")
NEXTCLOUD_APP_PASSWORD = _env("NEXTCLOUD_APP_PASSWORD")
RECEIPTS_ROOT = _env("RECEIPTS_ROOT", "Treasury/Receipts").strip("/")
FOLDER_PENDING = _env("FOLDER_PENDING", "Un-Expensed")
FOLDER_APPROVED = _env("FOLDER_APPROVED", "Expensed")
FOLDER_DENIED = _env("FOLDER_DENIED", "Denied")

# Discord
DISCORD_BOT_TOKEN = _env("DISCORD_BOT_TOKEN")
DISCORD_CLIENT_ID = _env("DISCORD_CLIENT_ID")
DISCORD_CLIENT_SECRET = _env("DISCORD_CLIENT_SECRET")
DISCORD_GUILD_ID = _int("DISCORD_GUILD_ID")
DISCORD_CHANNEL_ID = _int("DISCORD_CHANNEL_ID")
# Members with this role can approve/deny. If unset, "Manage Server" is required.
DISCORD_APPROVER_ROLE_ID = _int("DISCORD_APPROVER_ROLE_ID")

STATUS_FOLDERS = {
    "pending": FOLDER_PENDING,
    "approved": FOLDER_APPROVED,
    "denied": FOLDER_DENIED,
}
