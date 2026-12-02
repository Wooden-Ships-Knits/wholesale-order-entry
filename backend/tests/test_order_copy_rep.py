"""Who the order copy is addressed to besides the buyer."""
from types import SimpleNamespace

from app.routers import orders


def _order(filled_by, writer=None, territory="FL - Jason Hilsenrad"):
    return SimpleNamespace(filled_by=filled_by, order_written_by=writer, sales_territory=territory)


def test_customer_filled_order_goes_to_the_buyer_alone(monkeypatch):
    calls = []
    monkeypatch.setattr(
        orders.sheets_client, "rep_email_for_order",
        lambda w, t: calls.append((w, t)) or "jason@example.com",
    )
    assert orders._order_copy_rep(_order("customer")) is None
    assert calls == []  # the territory isn't even looked up


def test_rep_filled_order_still_goes_to_the_rep(monkeypatch):
    monkeypatch.setattr(orders.sheets_client, "rep_email_for_order", lambda w, t: f"{w}@example.com")
    assert orders._order_copy_rep(_order("rep", writer="Julie Mandell")) == "Julie Mandell@example.com"
