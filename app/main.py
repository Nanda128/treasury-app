"""Web app: Discord login, receipt upload form, and "my receipts" list."""

import asyncio
import hmac
import logging
import re
import secrets
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode

import httpx
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from . import config, db, nextcloud, receipts
from .bot import bot

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("treasury")

AMOUNT_RE = re.compile(r"^\d{1,7}(\.\d{1,2})?$")
ALLOWED_EXTS = {"pdf", "png", "jpg", "jpeg", "webp", "heic"}
DISCORD_API = "https://discord.com/api/v10"

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init()
    try:
        await nextcloud.ensure_folders()
    except (nextcloud.NextcloudError, httpx.HTTPError) as exc:
        log.error("Nextcloud not reachable at startup: %s", exc)
    task = None
    if config.DISCORD_BOT_TOKEN:
        task = asyncio.create_task(bot.start(config.DISCORD_BOT_TOKEN))
    else:
        log.warning("DISCORD_BOT_TOKEN not set; Discord posting is off")
    yield
    if task:
        await bot.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    SessionMiddleware,
    secret_key=config.SECRET_KEY,
    https_only=config.PUBLIC_URL.startswith("https"),
    same_site="lax",
    max_age=7 * 24 * 3600,
)


def current_user(request: Request) -> dict | None:
    """The logged-in Discord user (discord mode only)."""
    if config.AUTH_MODE != "discord":
        return None
    return request.session.get("user")


def can_submit(request: Request) -> bool:
    if config.AUTH_MODE == "discord":
        return current_user(request) is not None
    return True  # code mode checks the code on submit


def _code_fingerprint() -> str:
    # Changing ACCESS_CODE invalidates everyone's remembered code.
    return hmac.new(config.SECRET_KEY.encode(), config.ACCESS_CODE.encode(), "sha256").hexdigest()[:16]


def code_remembered(request: Request) -> bool:
    return config.AUTH_MODE != "code" or request.session.get("code_ok") == _code_fingerprint()


def render(request: Request, name: str, **ctx):
    ctx.setdefault("user", current_user(request))
    ctx.setdefault("auth_mode", config.AUTH_MODE)
    ctx.setdefault("need_code", not code_remembered(request))
    ctx.setdefault("currency", config.CURRENCY)
    ctx.setdefault("max_mb", config.MAX_UPLOAD_MB)
    return templates.TemplateResponse(request, name, ctx)


@app.get("/healthz")
async def healthz():
    return {"ok": True}


# ---------- Discord login ----------


@app.get("/login")
async def login(request: Request):
    if config.AUTH_MODE != "discord":
        return RedirectResponse("/", status_code=303)
    state = secrets.token_urlsafe(24)
    request.session["oauth_state"] = state
    params = {
        "client_id": config.DISCORD_CLIENT_ID,
        "redirect_uri": f"{config.PUBLIC_URL}/callback",
        "response_type": "code",
        "scope": "identify",
        "state": state,
        "prompt": "none",
    }
    return RedirectResponse(f"https://discord.com/oauth2/authorize?{urlencode(params)}")


@app.get("/callback")
async def callback(request: Request, code: str = "", state: str = ""):
    if not code or state != request.session.pop("oauth_state", None):
        return render(request, "message.html", title="Login failed", text="Please try again.")
    async with httpx.AsyncClient(timeout=20) as client:
        token = await client.post(
            f"{DISCORD_API}/oauth2/token",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": f"{config.PUBLIC_URL}/callback",
            },
            auth=(config.DISCORD_CLIENT_ID, config.DISCORD_CLIENT_SECRET),
        )
        if token.status_code != 200:
            return render(request, "message.html", title="Login failed", text="Discord refused the login.")
        me = await client.get(
            f"{DISCORD_API}/users/@me",
            headers={"Authorization": f"Bearer {token.json()['access_token']}"},
        )
    profile = me.json()

    if not bot.is_ready():
        return render(
            request, "message.html", title="Starting up",
            text="The Discord bot isn't connected yet. Try again in a minute."
        )
    member = await bot.member(int(profile["id"]))
    if member is None:
        return render(
            request,
            "message.html",
            title="Not allowed",
            text="You need to be a member of the Discord server to submit receipts.",
        )
    request.session["user"] = {"id": profile["id"], "name": member.display_name}
    return RedirectResponse("/", status_code=303)


@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)


# ---------- Pages ----------


@app.get("/", response_class=HTMLResponse)
async def form(request: Request):
    if not can_submit(request):
        return render(request, "login.html")
    return render(request, "form.html", today=date.today().isoformat(), values={})


@app.post("/", response_class=HTMLResponse)
async def submit(
        request: Request,
        purchase_date: str = Form(...),
        paid_by: str = Form(...),
        description: str = Form(...),
        amount: str = Form(...),
        receipt: UploadFile = File(...),
        proof: UploadFile | None = File(None),
        submitter: str = Form(""),
        access_code: str = Form(""),
):
    if not can_submit(request):
        return RedirectResponse("/", status_code=303)
    user = current_user(request)

    values = {
        "purchase_date": purchase_date,
        "paid_by": paid_by,
        "description": description,
        "amount": amount,
        "submitter": submitter,
    }

    def fail(msg: str):
        return render(request, "form.html", today=date.today().isoformat(), values=values, error=msg)

    if not code_remembered(request):
        if not hmac.compare_digest(access_code.strip().encode(), config.ACCESS_CODE.encode()):
            await asyncio.sleep(1)  # slow down guessing
            return fail("That access code isn't right.")
        request.session["code_ok"] = _code_fingerprint()

    if user:
        submitter_id, submitter_name = user["id"], user["name"]
    else:
        submitter_id, submitter_name = "", submitter.strip()[:80]
        if not submitter_name:
            return fail("Fill in your name.")

    paid_by, description, amount = paid_by.strip(), description.strip(), amount.strip().lstrip("€$£")
    if not paid_by or not description:
        return fail("Fill in who paid and what it was for.")
    if not AMOUNT_RE.match(amount):
        return fail("Amount should be a number like 12.50.")
    amount = f"{Decimal(amount):.2f}"
    try:
        when = date.fromisoformat(purchase_date)
    except ValueError:
        return fail("That date doesn't look right.")
    if when > date.today():
        return fail("The date of purchase can't be in the future.")

    limit = config.MAX_UPLOAD_MB * 1024 * 1024
    receipt_bytes = await receipt.read()
    if not receipt_bytes:
        return fail("Attach the receipt.")
    proof_bytes = await proof.read() if proof and proof.filename else None
    for upload, data in ((receipt, receipt_bytes), (proof, proof_bytes)):
        if data is None:
            continue
        if receipts.file_ext(upload.filename or "") not in ALLOWED_EXTS:
            return fail("Files must be PDF or an image (PNG, JPG, WEBP, HEIC).")
        if len(data) > limit:
            return fail(f"Each file must be under {config.MAX_UPLOAD_MB} MB.")

    try:
        receipt_id = await receipts.store_new(
            purchase_date=when,
            paid_by=paid_by,
            description=description,
            amount=amount,
            submitter_id=submitter_id,
            submitter_name=submitter_name,
            receipt_name=receipt.filename or "receipt.pdf",
            receipt_bytes=receipt_bytes,
            proof_name=proof.filename if proof_bytes else None,
            proof_bytes=proof_bytes,
        )
    except (nextcloud.NextcloudError, httpx.HTTPError) as exc:
        log.exception("upload failed")
        return fail(f"Couldn't save to Nextcloud, please try again later. ({exc})")

    if bot.is_ready():
        await bot.post_receipt(receipt_id, receipt_bytes, receipt.filename or "receipt.pdf")

    return RedirectResponse(f"/r/{db.get(receipt_id)['token']}?new=1", status_code=303)


@app.get("/r/{token}", response_class=HTMLResponse)
async def status_page(request: Request, token: str, new: int = 0):
    row = db.by_token(token)
    if row is None:
        return render(request, "message.html", title="Not found", text="No receipt at this link.")
    return render(
        request,
        "status.html",
        r=row,
        new=bool(new),
        link=f"{config.PUBLIC_URL}/r/{token}",
        dm=row["submitter_id"].isdigit(),
    )


@app.get("/mine", response_class=HTMLResponse)
async def mine(request: Request):
    user = current_user(request)
    if not user:
        return RedirectResponse("/", status_code=303)
    return render(request, "mine.html", rows=db.by_submitter(user["id"]))
