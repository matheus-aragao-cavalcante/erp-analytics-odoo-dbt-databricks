import json
from datetime import datetime

import pytest

from ingestion.config import OdooSettings
from ingestion.state import Cursor, Watermarks


def test_state_round_trip_is_per_table_and_replaces_atomically(tmp_path):
    state = Watermarks(tmp_path / "some" / "odoo.json")
    assert state.read() == {}
    prior = Cursor(datetime(2026, 11, 23, 13, 34, 54), 233)
    later = Cursor(datetime(2026, 11, 23, 13, 34, 54), 234)
    assert later > prior
    with state.lock():
        state.write({"sale_order": prior, "stock_move": later})
        assert state.read() == {"sale_order": prior, "stock_move": later}
        state.write({"sale_order": later, "stock_move": later})
    assert json.loads(state.path.read_text(encoding="utf-8")) == {
        name: {"write_date": "2026-11-23T13:34:54", "id": 234}
        for name in ("sale_order", "stock_move")
    }


def test_state_lock_rejects_a_second_writer_and_releases_on_error(tmp_path):
    state = Watermarks(tmp_path / "odoo.json")
    with pytest.raises(ValueError, match="stop"):
        with state.lock():
            with pytest.raises(RuntimeError, match="another extraction"):
                with Watermarks(state.path).lock():
                    pytest.fail("A second extractor acquired the state lock")
            raise ValueError("stop")
    with state.lock():
        assert state.read() == {}


def test_state_is_isolated_by_database_and_excludes_keys(monkeypatch, tmp_path):
    monkeypatch.setenv("STATE_DIR", str(tmp_path))
    first = OdooSettings("https://erp.example.com", "db", "fake-key")
    rotated = OdooSettings("https://erp.example.com", "db", "new-key")
    other_db = OdooSettings("https://erp.example.com", "other", "fake-key")
    assert first.state_path == rotated.state_path
    assert first.state_path != other_db.state_path
    assert "fake-key" not in repr(first)
