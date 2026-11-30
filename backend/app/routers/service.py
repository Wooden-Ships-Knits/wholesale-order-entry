"""/api/service — endpoints for PT Infashion's other internal apps, by token.

Not behind the admin session: another server calls these with its own token in
the X-Service-Token header (not Authorization, which the dev site's basic auth
already uses). Each endpoint has its own token, so one can be revoked alone,
and a blank token in .env turns that endpoint off.

POST /service/notice-card — one order's payment-notice card (email 5), for the
wholesale dashboard's email reminders, which put it in the email. Drawn in
memory by app/notices/card_service.py: the admin page's Cards folder is not
touched. The token opens this endpoint only, nothing under /admin.
"""
import base64
import hmac
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field

from app.config import settings
from app.notices import card_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/service")


def require_notice_card_token(x_service_token: str | None = Header(default=None)) -> None:
    expected = settings.notice_card_service_token
    if not expected:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="The notice-card service is not configured")
    if not x_service_token or not hmac.compare_digest(x_service_token.encode(), expected.encode()):
        # Never log the token that was sent.
        logger.warning("Notice-card service call with a wrong or missing token")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Wrong service token")


class NoticeCardRequest(BaseModel):
    season_code: str = Field(pattern=r"^[FS]\d{2}$")
    # Goes into the SOQL as is, so the same strict shape as /admin/notices/run.
    so_number: str = Field(pattern=r"^[A-Za-z0-9\-]{3,40}$")
    max_width: int = Field(1600, ge=400, le=4000)
    max_bytes: int = Field(1_000_000, ge=100_000, le=10_000_000)


@router.post("/notice-card", dependencies=[Depends(require_notice_card_token)])
def notice_card(payload: NoticeCardRequest) -> dict:
    """The order's card as a JPEG (base64), and the photos it was drawn without."""
    try:
        card = card_service.render(payload.season_code, payload.so_number,
                                   max_width=payload.max_width, max_bytes=payload.max_bytes)
    except card_service.CardBusy as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ValueError as exc:                     # no lines, or too large even when shrunk
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:                      # Salesforce or Drive
        logger.exception("Notice card failed for %s", payload.so_number)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY,
                            detail=f"Couldn't make the card: {exc}"[:300])
    logger.info("Notice card for %s (%s): %d bytes, %d photo(s) missing", payload.so_number,
                payload.season_code, len(card["jpeg"]), len(card["missing_photos"]))
    return {"so_number": payload.so_number, "season_code": payload.season_code,
            "content_type": "image/jpeg", "image_base64": base64.b64encode(card["jpeg"]).decode(),
            "width": card["width"], "height": card["height"], "missing_photos": card["missing_photos"]}
