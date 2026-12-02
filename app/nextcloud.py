"""Minimal async WebDAV client for Nextcloud."""

from urllib.parse import quote

import httpx

from . import config


class NextcloudError(Exception):
    pass


def _client() -> httpx.AsyncClient:
    if not config.NEXTCLOUD_URL:
        raise NextcloudError("NEXTCLOUD_URL is not set")
    return httpx.AsyncClient(
        auth=(config.NEXTCLOUD_USER, config.NEXTCLOUD_APP_PASSWORD), timeout=60
    )


def dav_url(path: str) -> str:
    user = quote(config.NEXTCLOUD_USER, safe="")
    return f"{config.NEXTCLOUD_URL}/remote.php/dav/files/{user}/{quote(path.strip('/'), safe='/')}"


def folder_link(folder: str) -> str:
    """Link to a folder in the Nextcloud web UI (works for people it is shared with)."""
    return f"{config.NEXTCLOUD_URL}/apps/files/?dir={quote('/' + folder.strip('/'), safe='/')}"


def _check(resp: httpx.Response, what: str, ok: tuple[int, ...] = ()) -> None:
    if resp.status_code >= 400 and resp.status_code not in ok:
        raise NextcloudError(f"{what} failed ({resp.status_code}): {resp.text[:200]}")


async def mkdir_p(path: str) -> None:
    parts = [p for p in path.strip("/").split("/") if p]
    async with _client() as client:
        for i in range(len(parts)):
            segment = "/".join(parts[: i + 1])
            resp = await client.request("MKCOL", dav_url(segment) + "/")
            # 201 created, 405 already exists
            _check(resp, f"Create folder /{segment}", ok=(405,))


async def exists(path: str) -> bool:
    async with _client() as client:
        resp = await client.request("HEAD", dav_url(path))
        return resp.status_code < 400


async def unique_name(folder: str, filename: str) -> str:
    stem, dot, ext = filename.rpartition(".")
    if not dot:
        stem, ext = filename, ""
    candidate, n = filename, 2
    while await exists(f"{folder}/{candidate}"):
        candidate = f"{stem}-{n}.{ext}" if ext else f"{stem}-{n}"
        n += 1
    return candidate


async def put(path: str, data: bytes) -> None:
    async with _client() as client:
        resp = await client.put(
            dav_url(path), content=data, headers={"Content-Type": "application/octet-stream"}
        )
        _check(resp, f"Upload /{path}")


async def move(src: str, dest: str) -> None:
    async with _client() as client:
        resp = await client.request(
            "MOVE", dav_url(src), headers={"Destination": dav_url(dest), "Overwrite": "F"}
        )
        _check(resp, f"Move /{src}")


async def ensure_folders() -> None:
    for folder in config.STATUS_FOLDERS.values():
        await mkdir_p(f"{config.RECEIPTS_ROOT}/{folder}")
