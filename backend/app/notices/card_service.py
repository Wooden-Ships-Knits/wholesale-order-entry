"""One payment-notice card, drawn in memory for another internal app.

POST /api/service/notice-card (routers/service.py) uses this: the wholesale
dashboard's email reminders ask for one order's card to put in email 5.
Unlike /admin/notices/run it writes nothing to the output folder and clears
nothing, so the Cards list on the admin page is left as PPIC last made it.

The card builder reads the season from a module global (it was a script
driven by varia.py), so every build — this one and /admin/notices/run —
holds CARD_LOCK while it sets the season and draws.
"""
import io
import threading

from PIL import Image

CARD_LOCK = threading.Lock()
# A caller waits this long for a build already running (an admin run of 50
# cards can take minutes) before it is told to try again later.
LOCK_WAIT_SECONDS = 60
# Tried in turn until the JPEG fits max_bytes.
JPEG_QUALITIES = (85, 75, 65, 55)


class CardBusy(RuntimeError):
    """Another card build held the lock for LOCK_WAIT_SECONDS."""


class CardTooLarge(ValueError):
    """Even the lowest JPEG quality is over max_bytes."""


def _builder():
    """The card builder, imported on first use: matplotlib and its Salesforce
    client are heavy, and nothing else in the app needs them. Tests replace
    this."""
    from app.notices.number_5 import SO_order
    return SO_order


def shrink(png: bytes, *, max_width: int, max_bytes: int) -> tuple[bytes, int, int]:
    """The card as a JPEG on white, at most max_width wide (never enlarged) and
    max_bytes big -> (bytes, width, height). The builder writes 300 DPI, far
    more than an email needs."""
    img = Image.open(io.BytesIO(png))
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        flat = Image.new("RGB", img.size, "white")
        flat.paste(img, mask=img.getchannel("A"))
        img = flat
    else:
        img = img.convert("RGB")
    if img.width > max_width:
        img = img.resize((max_width, max(round(img.height * max_width / img.width), 1)), Image.LANCZOS)
    for quality in JPEG_QUALITIES:
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality, optimize=True)
        if buf.tell() <= max_bytes:
            return buf.getvalue(), img.width, img.height
    raise CardTooLarge(f"The card is over {max_bytes:,} bytes even at JPEG quality {JPEG_QUALITIES[-1]}")


def render(season_code: str, so_number: str, *, max_width: int, max_bytes: int) -> dict:
    """Draw one order's card -> {jpeg, width, height, missing_photos}.

    missing_photos names every block drawn without its photo ("STYLE / COLOR"),
    the ones PPIC would otherwise find by hand. LookupError: no such order;
    ValueError: it has no lines; CardBusy: another build is running."""
    import matplotlib.pyplot as plt

    so = _builder()
    if not CARD_LOCK.acquire(timeout=LOCK_WAIT_SECONDS):
        raise CardBusy("Another card is being made; try again in a few minutes")
    try:
        so.season_code = season_code
        missing: list[str] = []
        fig = so.build_card(so.order_items(so_number), missing=missing)
        try:
            png = io.BytesIO()
            fig.savefig(png, format="png", facecolor=so.CARD_BG, bbox_inches="tight")
        finally:
            # pyplot keeps every open figure (and its photos) until closed
            plt.close(fig)
    finally:
        CARD_LOCK.release()
    jpeg, width, height = shrink(png.getvalue(), max_width=max_width, max_bytes=max_bytes)
    return {"jpeg": jpeg, "width": width, "height": height, "missing_photos": missing}
