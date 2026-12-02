"""Receipt naming and the status-folder moves."""

import re
import secrets
from datetime import date

from . import config, db, nextcloud

PROOF_SUFFIX = "_Proof"


def slug(value: str, limit: int = 60) -> str:
    value = re.sub(r"[^\w\s-]", "", value.strip())
    value = re.sub(r"[\s_-]+", "_", value).strip("_")
    return value[:limit].rstrip("_") or "receipt"


def file_ext(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else "bin"


def base_name(purchase_date: date, paid_by: str, amount: str, description: str) -> str:
    whole, _, cents = amount.partition(".")
    amount_token = f"{whole}p{(cents + '00')[:2]}"
    return f"{purchase_date.isoformat()}_{slug(paid_by, 30)}_{amount_token}_{slug(description)}"


def folder(status: str) -> str:
    return f"{config.RECEIPTS_ROOT}/{config.STATUS_FOLDERS[status]}"


async def store_new(
        *,
        purchase_date: date,
        paid_by: str,
        description: str,
        amount: str,
        submitter_id: str,
        submitter_name: str,
        receipt_name: str,
        receipt_bytes: bytes,
        proof_name: str | None,
        proof_bytes: bytes | None,
) -> int:
    """Upload the files to the pending folder and record the receipt. Returns its id."""
    dest = folder("pending")
    await nextcloud.mkdir_p(dest)
    stem = base_name(purchase_date, paid_by, amount, description)
    receipt_file = await nextcloud.unique_name(dest, f"{stem}.{file_ext(receipt_name)}")
    await nextcloud.put(f"{dest}/{receipt_file}", receipt_bytes)

    proof_path = None
    if proof_bytes:
        receipt_stem = receipt_file.rsplit(".", 1)[0]
        proof_file = await nextcloud.unique_name(
            dest, f"{receipt_stem}{PROOF_SUFFIX}.{file_ext(proof_name or '')}"
        )
        proof_path = f"{dest}/{proof_file}"
        await nextcloud.put(proof_path, proof_bytes)

    return db.insert(
        purchase_date=purchase_date.isoformat(),
        paid_by=paid_by,
        description=description,
        amount=amount,
        submitter_id=submitter_id,
        submitter_name=submitter_name,
        receipt_path=f"{dest}/{receipt_file}",
        proof_path=proof_path,
        token=secrets.token_urlsafe(16),
    )


async def move_to(receipt_id: int, status: str) -> None:
    """Move a receipt's files into the folder for `status` and save the new paths."""
    row = db.get(receipt_id)
    dest = folder(status)
    await nextcloud.mkdir_p(dest)
    paths = {}
    for key in ("receipt_path", "proof_path"):
        src = row[key]
        if not src:
            continue
        name = await nextcloud.unique_name(dest, src.rsplit("/", 1)[-1])
        await nextcloud.move(src, f"{dest}/{name}")
        paths[key] = f"{dest}/{name}"
    db.update(receipt_id, **paths)
