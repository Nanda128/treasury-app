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
# Local testing only: skip Discord login and act as a fake user.
AUTH_DISABLED = _env("AUTH_DISABLED", "false").lower() == "true"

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
