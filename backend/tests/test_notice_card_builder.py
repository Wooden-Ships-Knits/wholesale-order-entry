"""The two hooks the card builder gained for the notice-card service:
order_items() (item_fetch's Salesforce read, without writing a file) and
build_card(missing=...) (which blocks were drawn without a photo).

Salesforce and Drive are faked; nothing here leaves the process.
"""
from unittest.mock import patch

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402

with patch("app.salesforce.client._client", return_value=None):
    from app.notices.number_5 import SO_order  # noqa: E402


def _line(name, product, price):
    return {"attributes": {}, "Name": name, "kugo2p__ProductName__c": product, "kugo2p__SalesPrice__c": price}


class FakeSF:
    def __init__(self, records):
        self.records = records
        self.soql = None

    def query(self, soql):
        self.soql = soql
        return {"records": self.records}


def _order(lines):
    return [{"Id": "a1", "Name": "SO-1", "kugo2p__Sales_Order_Product_Lines__r": lines and {"records": lines}}]


def test_order_items_groups_colors_by_style_in_order(monkeypatch):
    sf = FakeSF(_order([
        _line("L1", "EMILY CREW CHUNKY-KALE GREEN-X/S", 68.0),
        _line("L2", "EMILY CREW CHUNKY-KALE GREEN-M", 68.0),
        _line("L3", "EMILY CREW CHUNKY-PURE SNOW-S", 68.0),
        _line("L4", "MERRY EVERYTHING CREW-PURE SNOW-L", 72.0),
    ]))
    monkeypatch.setattr(SO_order, "sf", sf)
    assert SO_order.order_items("SO-1") == [
        ("EMILY CREW CHUNKY", ["KALE GREEN", "PURE SNOW"], 68.0),
        ("MERRY EVERYTHING CREW", ["PURE SNOW"], 72.0),
    ]
    assert "WHERE Name = 'SO-1'" in sf.soql


def test_order_items_unknown_order_is_lookup_error(monkeypatch):
    monkeypatch.setattr(SO_order, "sf", FakeSF([]))
    with pytest.raises(LookupError):
        SO_order.order_items("SO-404")


def test_order_items_order_without_lines_is_value_error(monkeypatch):
    monkeypatch.setattr(SO_order, "sf", FakeSF(_order(None)))
    with pytest.raises(ValueError):
        SO_order.order_items("SO-1")


class FakeDrive:
    """A Drive folder holding no photos at all."""

    def list_images(self, path):
        return []

    def open_image(self, path, filename):  # pragma: no cover - nothing to open
        raise AssertionError("no photo should be opened")


def test_build_card_lists_the_blocks_drawn_without_a_photo(monkeypatch, tmp_path):
    monkeypatch.setattr(SO_order, "drive", FakeDrive())
    monkeypatch.setattr(SO_order, "SHOW_SWATCHES", False)
    missing = []
    fig = SO_order.build_card([("EMILY CREW CHUNKY", ["KALE GREEN", "PURE SNOW"], 68.0)], missing=missing)
    plt.close(fig)
    assert missing == ["EMILY CREW CHUNKY / KALE GREEN", "EMILY CREW CHUNKY / PURE SNOW"]
    assert list(tmp_path.iterdir()) == []


def test_item_fetch_still_writes_the_card_file(monkeypatch, tmp_path):
    monkeypatch.setattr(SO_order, "sf", FakeSF(_order([_line("L1", "EMILY CREW CHUNKY-KALE GREEN-S", 68.0)])))
    monkeypatch.setattr(SO_order, "drive", FakeDrive())
    monkeypatch.setattr(SO_order.settings, "notice_output_dir", str(tmp_path))
    SO_order.item_fetch("SO-1")
    assert [p.name for p in tmp_path.iterdir()] == ["SO-1 card.png"]
