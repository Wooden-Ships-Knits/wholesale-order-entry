"""POST /api/service/notice-card: one order's payment-notice card, in memory, by token.

The card builder itself (matplotlib + Salesforce + Drive) is replaced by a fake
here; test_notice_card_builder covers the two hooks it gained for this.
"""
import base64
import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from app.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.notices import card_service  # noqa: E402

client = TestClient(app)
TOKEN = "test-service-token-0123456789abcdefghijklmn"
BODY = {"season_code": "F26", "so_number": "SO-260720-0073265"}


class FakeBuilder:
    """Stands in for app.notices.number_5.SO_order."""

    CARD_BG = "white"

    def __init__(self, *, missing=(), fail=None, width_in=8):
        self.season_code = None
        self.asked = []
        self._missing = list(missing)
        self._fail = fail
        self._width_in = width_in

    def order_items(self, so_number):
        self.asked.append(so_number)
        if self._fail:
            raise self._fail
        return [("EMILY CREW CHUNKY", ["KALE GREEN"], 68.0)]

    def build_card(self, items, missing=None):
        assert card_service.CARD_LOCK.locked(), "the season global is only set under the lock"
        missing.extend(self._missing)
        fig = plt.figure(figsize=(self._width_in, 4), dpi=300)
        fig.patch.set_facecolor(self.CARD_BG)
        ax = fig.add_axes([0, 0, 1, 1])          # fills the figure, so the tight bbox keeps its width
        ax.set_xticks([])
        ax.set_yticks([])
        ax.text(0.5, 0.5, items[0][0], ha="center")
        return fig


@pytest.fixture
def builder(monkeypatch, tmp_path):
    fake = FakeBuilder()
    monkeypatch.setattr(card_service, "_builder", lambda: fake)
    monkeypatch.setattr(settings, "notice_card_service_token", TOKEN)
    monkeypatch.setattr(settings, "notice_output_dir", str(tmp_path))
    return fake


def _post(body=BODY, token=TOKEN):
    headers = {"X-Service-Token": token} if token is not None else {}
    return client.post("/api/service/notice-card", json=body, headers=headers)


def test_blank_token_setting_turns_the_endpoint_off(builder, monkeypatch):
    monkeypatch.setattr(settings, "notice_card_service_token", "")
    resp = _post()
    assert resp.status_code == 503
    assert builder.asked == []


@pytest.mark.parametrize("token", [None, "", "wrong", TOKEN + "x"])
def test_wrong_or_missing_token_is_refused(builder, token):
    resp = _post(token=token)
    assert resp.status_code == 401
    assert builder.asked == []


def test_the_admin_session_is_not_a_token(builder):
    resp = client.post("/api/service/notice-card", json=BODY, headers={"Authorization": f"Bearer {TOKEN}"})
    assert resp.status_code == 401


@pytest.mark.parametrize("so", ["SO' OR Name != '", "SO 1", "", "x" * 41])
def test_a_so_number_that_could_break_the_soql_is_refused(builder, so):
    resp = _post({**BODY, "so_number": so})
    assert resp.status_code == 422
    assert builder.asked == []


@pytest.mark.parametrize("season", ["F2", "W26", "26F", "F26 Wholesale"])
def test_bad_season_is_refused(builder, season):
    assert _post({**BODY, "season_code": season}).status_code == 422


def test_returns_the_card_as_a_jpeg_no_wider_than_asked(builder, tmp_path):
    builder._missing = ["MERRY EVERYTHING CREW / PURE SNOW"]
    resp = _post({**BODY, "max_width": 1600})
    assert resp.status_code == 200
    out = resp.json()
    assert out["so_number"] == "SO-260720-0073265"
    assert out["season_code"] == "F26"
    assert out["content_type"] == "image/jpeg"
    assert out["missing_photos"] == ["MERRY EVERYTHING CREW / PURE SNOW"]
    img = Image.open(io.BytesIO(base64.b64decode(out["image_base64"])))
    assert img.format == "JPEG"
    assert img.width == out["width"] == 1600            # 8 in at 300 dpi is 2400 px before shrinking
    assert img.height == out["height"]
    assert builder.season_code == "F26"
    assert builder.asked == ["SO-260720-0073265"]
    assert list(tmp_path.iterdir()) == []               # the admin page's Cards folder is left alone


def test_a_narrow_card_is_not_enlarged(builder):
    builder._width_in = 2                               # 600 px
    out = _post({**BODY, "max_width": 1600}).json()
    assert 600 <= out["width"] < 700                   # 2 in at 300 dpi plus the tight bbox's padding


def test_unknown_order_is_404(builder):
    builder._fail = LookupError("SO-1 isn't in Salesforce")
    resp = _post()
    assert resp.status_code == 404
    assert "isn't in Salesforce" in resp.json()["detail"]


def test_order_without_lines_is_422(builder):
    builder._fail = ValueError("SO-1 has no product lines")
    assert _post().status_code == 422


def test_salesforce_or_drive_failure_is_502_with_a_short_reason(builder):
    builder._fail = RuntimeError("Drive said no")
    resp = _post()
    assert resp.status_code == 502
    assert "Drive said no" in resp.json()["detail"]


def test_busy_builder_is_503(builder, monkeypatch):
    monkeypatch.setattr(card_service, "LOCK_WAIT_SECONDS", 0.01)
    with card_service.CARD_LOCK:
        resp = _post()
    assert resp.status_code == 503
    assert builder.asked == []


def _noise(w, h):
    import random
    rnd = random.Random(1)
    return Image.frombytes("RGB", (w, h), bytes(rnd.getrandbits(8) for _ in range(w * h * 3)))


def test_shrink_lowers_jpeg_quality_until_it_fits():
    buf = io.BytesIO()
    _noise(800, 600).save(buf, "PNG")
    first, _, _ = card_service.shrink(buf.getvalue(), max_width=800, max_bytes=10_000_000)
    data, w, h = card_service.shrink(buf.getvalue(), max_width=800, max_bytes=len(first) - 1)
    assert len(data) < len(first)
    assert (w, h) == (800, 600)


def test_shrink_gives_up_when_even_the_lowest_quality_is_too_big():
    buf = io.BytesIO()
    _noise(400, 300).save(buf, "PNG")
    with pytest.raises(card_service.CardTooLarge):
        card_service.shrink(buf.getvalue(), max_width=400, max_bytes=1_000)


def test_shrink_flattens_transparency_onto_white():
    buf = io.BytesIO()
    Image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(buf, "PNG")
    data, _, _ = card_service.shrink(buf.getvalue(), max_width=10, max_bytes=100_000)
    assert Image.open(io.BytesIO(data)).convert("RGB").getpixel((5, 5)) > (250, 250, 250)
