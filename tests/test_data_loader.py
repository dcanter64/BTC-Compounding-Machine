"""Tests for UTC daily candle finality, quality gate and cache provenance."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src import data_loader
from src.data_loader import (
    DataUnavailableError, DataValidationError, load_btc_data, load_market_data,
    validate_btc_data, validate_contiguous_days,
)


def valid_prices() -> pd.DataFrame:
    return pd.DataFrame({
        "date": pd.date_range("2024-01-01", periods=5, freq="D"),
        "open": [40_000, 40_100, 40_200, 40_300, 40_400],
        "high": [40_200, 40_300, 40_400, 40_500, 40_600],
        "low": [39_800, 39_900, 40_000, 40_100, 40_200],
        "close": [40_100, 40_200, 40_300, 40_400, 40_500],
        "volume": [1_000, 1_100, 1_200, 1_300, 1_400],
    })


@pytest.fixture(autouse=True)
def history_start(monkeypatch):
    monkeypatch.setattr(data_loader, "HISTORY_START", "2024-01-01")


def test_validation_sorts_and_accepts_equivalent_utc_midnight_labels():
    data = valid_prices().iloc[::-1].copy()
    data["date"] = data["date"].astype("object")
    data.loc[data.index[0], "date"] = "2024-01-04T19:00:00-05:00"
    validated = validate_btc_data(data)
    assert validated["date"].tolist() == list(pd.date_range("2024-01-01", periods=5, freq="D"))


@pytest.mark.parametrize("label", ["2024-01-01T17:00:00Z", "bad date", 0])
def test_validation_rejects_non_daily_or_malformed_dates(label):
    data = valid_prices()
    data["date"] = data["date"].astype("object")
    data.loc[0, "date"] = label
    with pytest.raises(DataValidationError, match="midnight UTC|malformed"):
        validate_btc_data(data)


@pytest.mark.parametrize(
    "column,value,message",
    [
        ("close", 0, "zero or negative"),
        ("volume", -1, "negative volume"),
        ("open", np.inf, "nonfinite"),
        ("volume", np.nan, "nonfinite"),
        ("high", -np.inf, "nonfinite"),
        ("low", 41000, "OHLC"),
        ("high", 39900, "OHLC"),
    ],
)
def test_validation_rejects_unsafe_numeric_values(column, value, message):
    data = valid_prices()
    data[column] = data[column].astype(float)
    data.loc[0, column] = value
    with pytest.raises(DataValidationError, match=message):
        validate_btc_data(data)


def test_validation_rejects_duplicate_dates():
    data = valid_prices()
    data.loc[1, "date"] = data.loc[0, "date"]
    with pytest.raises(DataValidationError, match="duplicate"):
        validate_btc_data(data)


def test_missing_day_cannot_be_silently_interpolated():
    with pytest.raises(DataValidationError, match="2024-01-03"):
        validate_contiguous_days(validate_btc_data(valid_prices().drop(index=2)))


def outage(_start, _end):
    raise DataUnavailableError("provider offline")


def test_utc_midnight_finality_and_cache_provenance(tmp_path):
    path = tmp_path / "btc.csv"
    source = valid_prices()
    requested = []

    def downloader(start, end):
        requested.append((start, end))
        return source  # deliberately includes the current, incomplete row

    before = pd.Timestamp("2024-01-05T23:59:59Z")
    old = load_market_data(path, downloader=downloader, as_of=before)
    assert requested[-1] == (pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-05"))
    assert old.latest_completed_date == pd.Timestamp("2024-01-04")
    assert old.decision_issue(before) is None
    assert len(pd.read_csv(path)) == 4
    assert old.last_successful_refresh == before
    after = pd.Timestamp("2024-01-06T00:00:00Z")
    assert "stale or missing" in old.decision_issue(after)
    new = load_market_data(path, downloader=downloader, as_of=after)
    assert requested[-1][1] == pd.Timestamp("2024-01-06")
    assert new.latest_completed_date == pd.Timestamp("2024-01-05")
    assert new.decision_issue(after) is None
    assert len(pd.read_csv(path)) == 5
    assert path.with_suffix(".csv.meta.json").exists()


def test_partial_row_with_missing_numeric_value_is_excluded(tmp_path):
    source = valid_prices()
    source.loc[4, "close"] = np.nan
    snapshot = load_market_data(
        tmp_path / "btc.csv", downloader=lambda *_: source, as_of="2024-01-05T12:00:00Z",
    )
    assert snapshot.decision_issue("2024-01-05T12:00:00Z") is None
    assert snapshot.latest_completed_date == pd.Timestamp("2024-01-04")


@pytest.mark.parametrize("kind,expected_reason", [
    ("future", "future-dated"),
    ("gap", "Missing daily candle"),
    ("invalid", "nonfinite"),
    ("malformed", "malformed dates"),
    ("missing_latest", "missing the expected completed candle"),
    ("truncated", "Required history"),
])
def test_unreliable_provider_snapshot_blocks_decisions(tmp_path, kind, expected_reason):
    source = valid_prices()
    if kind == "future":
        source.loc[4, "date"] = pd.Timestamp("2024-01-07")
    elif kind == "gap":
        source = source.drop(index=2)
    elif kind == "invalid":
        source["close"] = source["close"].astype(float)
        source.loc[4, "close"] = np.inf
    elif kind == "malformed":
        source["date"] = source["date"].astype(object)
        source.loc[4, "date"] = "not a date"
    elif kind == "missing_latest":
        source = source.iloc[:-1]
    elif kind == "truncated":
        source = source.iloc[1:]
    now = "2024-01-06T12:00:00Z"
    snapshot = load_market_data(tmp_path / "btc.csv", downloader=lambda *_: source, as_of=now)
    assert expected_reason in snapshot.decision_issue(now)
    assert snapshot.status != "fresh"


def test_outage_uses_verified_history_for_description_but_never_action(tmp_path):
    path = tmp_path / "btc.csv"
    now = "2024-01-06T08:00:00Z"
    fresh = load_market_data(path, downloader=lambda *_: valid_prices(), as_of=now)
    cache_bytes = path.read_bytes()
    for check in ("2024-01-06T09:00:00Z", "2024-01-08T10:00:00Z"):
        fallback = load_market_data(path, downloader=outage, as_of=check)
        assert fallback.status == "cache"
        assert fallback.last_successful_refresh == fresh.last_successful_refresh
        pd.testing.assert_frame_equal(fallback.history, fresh.history)
        assert "provider offline" in fallback.decision_issue(check)
        assert path.read_bytes() == cache_bytes


def test_provider_omission_cannot_be_masked_by_cached_latest_candle(tmp_path):
    path = tmp_path / "btc.csv"
    now = "2024-01-06T08:00:00Z"
    load_market_data(path, downloader=lambda *_: valid_prices(), as_of=now)
    snapshot = load_market_data(path, downloader=lambda *_: valid_prices().iloc[:-1], as_of=now)
    assert snapshot.latest_completed_date == pd.Timestamp("2024-01-05")
    assert "missing the expected completed candle" in snapshot.decision_issue(now)


def test_legacy_cache_tail_is_not_trusted_until_refetched(tmp_path):
    path = tmp_path / "btc.csv"
    valid_prices().to_csv(path, index=False)
    now = "2024-01-06T12:00:00Z"
    snapshot = load_market_data(path, downloader=outage, as_of=now)
    assert snapshot.latest_completed_date == pd.Timestamp("2024-01-04")
    assert snapshot.last_successful_refresh is None
    assert snapshot.decision_issue(now)
    updated = valid_prices()
    updated.loc[4, "close"] = 40550
    fresh = load_market_data(path, downloader=lambda *_: updated, as_of=now)
    assert fresh.decision_issue(now) is None
    assert fresh.history.iloc[-1]["close"] == 40550


def test_changed_cache_does_not_inherit_old_refresh_provenance(tmp_path):
    path = tmp_path / "btc.csv"
    now = "2024-01-06T12:00:00Z"
    fresh = load_market_data(path, downloader=lambda *_: valid_prices(), as_of=now)
    assert fresh.decision_issue(now) is None
    edited = pd.read_csv(path)
    edited.loc[4, "close"] = 40550
    edited.to_csv(path, index=False)
    fallback = load_market_data(path, downloader=outage, as_of=now)
    assert fallback.last_successful_refresh is None
    assert fallback.latest_completed_date == pd.Timestamp("2024-01-04")
    assert fallback.decision_issue(now)


def test_corrupt_cache_is_rebuilt_by_full_refresh(tmp_path):
    path = tmp_path / "btc.csv"
    path.write_text("invalid,cache\nx,y\n")
    starts = []

    def downloader(start, _end):
        starts.append(start)
        return valid_prices()

    snapshot = load_market_data(path, downloader=downloader, as_of="2024-01-06T12:00:00Z")
    assert starts == [pd.Timestamp("2024-01-01")]
    assert snapshot.decision_issue("2024-01-06T12:00:00Z") is None


def test_compatibility_loader_only_returns_completed_history(tmp_path):
    path = tmp_path / "btc.csv"
    now = "2024-01-05T12:00:00Z"
    history = load_btc_data(path, downloader=lambda *_: valid_prices(), today=now)
    assert history["date"].max() == pd.Timestamp("2024-01-04")
    # Historical-only scripts retain their three-day maximum cache age.
    with pytest.raises(DataValidationError, match="stale"):
        load_btc_data(path, downloader=outage, today="2024-01-09T12:00:00Z")


def test_yahoo_fetch_retains_timezone_and_excludes_current_day_request(monkeypatch):
    import yfinance as yf
    source = valid_prices().set_index("date")
    source.index = source.index.tz_localize("UTC")
    source.index.name = "Date"
    def download(*args, **kwargs):
        assert kwargs["end"] == "2024-01-06"
        assert kwargs["interval"] == "1d"
        assert kwargs["ignore_tz"] is False
        return source
    monkeypatch.setattr(yf, "download", download)
    raw = data_loader._download_yahoo_data(pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-06"))
    assert validate_btc_data(raw)["date"].iloc[-1] == pd.Timestamp("2024-01-05")
    source.index = source.index.tz_localize(None)
    with pytest.raises(DataValidationError, match="timezone"):
        data_loader._download_yahoo_data(pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-06"))


def test_yahoo_fetch_normalises_multiindex_columns(monkeypatch):
    import yfinance as yf
    source = valid_prices().set_index("date")
    source.index = source.index.tz_localize("UTC")
    source.index.name = "Date"
    source.columns = pd.MultiIndex.from_product(
        [source.columns, ["BTC-USD"]], names=["Price", "Ticker"]
    )
    monkeypatch.setattr(yf, "download", lambda *args, **kwargs: source)

    raw = data_loader._download_yahoo_data(pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-06"))

    assert tuple(raw.columns) == ("date", "open", "high", "low", "close", "volume")
    assert validate_btc_data(raw)["date"].iloc[-1] == pd.Timestamp("2024-01-05")
