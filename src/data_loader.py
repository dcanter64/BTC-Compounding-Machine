"""UTC daily BTC-USD candles, validation, refresh provenance and data gate."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import io
import json
from pathlib import Path
from uuid import uuid4

import numpy as np
import pandas as pd

from config import BTC_TICKER, CACHE_PATH, DATA_FREQUENCY, HISTORY_START, MAX_STALE_DAYS

REQUIRED_COLUMNS = ("date", "open", "high", "low", "close", "volume")
PRICE_COLUMNS = ("open", "high", "low", "close")
SOURCE = f"Yahoo Finance ({BTC_TICKER}, daily UTC)"
Downloader = Callable[[pd.Timestamp, pd.Timestamp], pd.DataFrame]


class DataValidationError(ValueError):
    """Raised when daily candles are malformed or unsafe to use."""


class DataUnavailableError(RuntimeError):
    """Raised when no usable historical data can be obtained."""


def utc_timestamp(value=None) -> pd.Timestamp:
    stamp = pd.Timestamp.now(tz="UTC") if value is None else pd.Timestamp(value)
    if pd.isna(stamp):
        raise DataValidationError("Evaluation timestamp is invalid.")
    return stamp.tz_localize("UTC") if stamp.tz is None else stamp.tz_convert("UTC")


def utc_day(value=None) -> pd.Timestamp:
    """Naive date label for the start of the current UTC day."""
    return utc_timestamp(value).normalize().tz_localize(None)


def expected_completed_date(value=None) -> pd.Timestamp:
    return utc_day(value) - pd.DateOffset(days=1)


@dataclass(frozen=True)
class MarketDataSnapshot:
    """Completed historical data plus the provenance required for a live decision."""

    history: pd.DataFrame
    checked_at: pd.Timestamp
    last_successful_refresh: pd.Timestamp | None
    status: str
    issue: str | None = None
    source: str = SOURCE

    @property
    def latest_completed_date(self) -> pd.Timestamp | None:
        return None if self.history.empty else pd.Timestamp(self.history["date"].max())

    def decision_issue(self, as_of=None) -> str | None:
        """Re-check readiness at evaluation time, including after midnight UTC."""
        now = utc_timestamp(as_of)
        latest = self.latest_completed_date
        expected = expected_completed_date(now)
        if self.issue:
            if latest is not None and latest < expected:
                return f"{self.issue} Latest completed candle is stale: expected {expected.date()}, got {latest.date()}."
            return self.issue
        if self.status != "fresh" or self.last_successful_refresh is None:
            return "No successful provider refresh is available for this evaluation."
        try:
            validate_contiguous_days(validate_btc_data(self.history))
        except DataValidationError as exc:
            return str(exc)
        if latest is None:
            return "No completed daily candles are available."
        if latest < expected:
            return f"Latest completed candle is stale or missing: expected {expected.date()}, got {latest.date()}."
        if latest > expected:
            return "History contains an unfinished or future daily candle."
        if self.last_successful_refresh < (latest + pd.DateOffset(days=1)).tz_localize("UTC"):
            return "The latest candle has not been refreshed after its UTC close."
        if self.last_successful_refresh > now or self.checked_at > now:
            return "The refresh timestamp is later than the evaluation time."
        return None


def _normalise_column_name(column: object) -> str:
    if isinstance(column, tuple):
        column = column[0]
    return str(column).strip().lower().replace(" ", "_")


def normalise_price_frame(raw_data: pd.DataFrame) -> pd.DataFrame:
    if raw_data is None or raw_data.empty:
        raise DataValidationError("BTC price source returned no rows.")
    frame = raw_data.reset_index().copy()
    frame.columns = [_normalise_column_name(column) for column in frame.columns]
    if "datetime" in frame.columns and "date" not in frame.columns:
        frame = frame.rename(columns={"datetime": "date"})
    missing = set(REQUIRED_COLUMNS).difference(frame.columns)
    if missing:
        raise DataValidationError(f"BTC data is missing required columns: {', '.join(sorted(missing))}.")
    return frame.loc[:, list(REQUIRED_COLUMNS)].copy()


def validate_daily_dates(data: pd.DataFrame) -> pd.DataFrame:
    """Require unique UTC-midnight candle labels; sort without repairing gaps."""
    if "date" not in data:
        raise DataValidationError("BTC data is missing the date column.")
    frame = data.copy()
    if frame["date"].map(lambda value: isinstance(value, (int, float, np.number))).any():
        raise DataValidationError("BTC data contains malformed numeric date labels.")
    parsed = pd.to_datetime(frame["date"], errors="coerce", utc=True, format="mixed")
    if parsed.isna().any():
        raise DataValidationError("BTC data contains malformed dates.")
    if (parsed != parsed.dt.normalize()).any():
        raise DataValidationError("Daily candle timestamps must identify midnight UTC.")
    frame["date"] = parsed.dt.tz_localize(None)
    if frame["date"].duplicated().any():
        raise DataValidationError("BTC data contains duplicate dates.")
    return frame.sort_values("date").reset_index(drop=True)


def completed_daily_rows(data: pd.DataFrame, as_of=None) -> pd.DataFrame:
    """Drop the current UTC day, reject future labels, never use unfinished rows."""
    frame = validate_daily_dates(data)
    current_day = utc_day(as_of)
    if (frame["date"] > current_day).any():
        raise DataValidationError("BTC data contains future-dated daily candles.")
    return frame.loc[frame["date"] < current_day].reset_index(drop=True)


def validate_contiguous_days(data: pd.DataFrame) -> None:
    if data.empty:
        return
    gaps = data["date"].diff().dt.days > 1
    if gaps.any():
        first_missing = data["date"].shift(1).loc[gaps].iloc[0] + pd.DateOffset(days=1)
        raise DataValidationError(
            f"Missing daily candle(s) starting {first_missing:%Y-%m-%d}; "
            "cannot establish consecutive daily signals."
        )


def validate_btc_data(data: pd.DataFrame) -> pd.DataFrame:
    """Validate the full OHLCV schema, numeric finiteness and candle geometry."""
    missing = set(REQUIRED_COLUMNS).difference(data.columns)
    if missing:
        raise DataValidationError(f"BTC data is missing required columns: {', '.join(sorted(missing))}.")
    frame = validate_daily_dates(data.loc[:, list(REQUIRED_COLUMNS)])
    if frame.empty:
        raise DataValidationError("BTC data contains no completed observations.")
    numeric_columns = [*PRICE_COLUMNS, "volume"]
    for column in numeric_columns:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    if not np.isfinite(frame[numeric_columns].to_numpy(dtype=float)).all():
        raise DataValidationError("BTC data contains missing, non-numeric or nonfinite values.")
    if (frame[list(PRICE_COLUMNS)] <= 0).any().any():
        raise DataValidationError("BTC data contains zero or negative prices.")
    if (frame["volume"] < 0).any():
        raise DataValidationError("BTC data contains negative volume.")
    if (
        (frame["high"] < frame[["open", "close", "low"]].max(axis=1)).any()
        or (frame["low"] > frame[["open", "close", "high"]].min(axis=1)).any()
    ):
        raise DataValidationError("BTC data contains inconsistent OHLC price ranges.")
    return frame


def _download_yahoo_data(start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """yfinance day start is inclusive, end exclusive; retain UTC timestamps."""
    try:
        import yfinance as yf
        raw_data = yf.download(
            BTC_TICKER,
            start=start.date().isoformat(),
            end=end.date().isoformat(),
            interval=DATA_FREQUENCY,
            auto_adjust=False,
            progress=False,
            threads=False,
            ignore_tz=False,
            keepna=True,
        )
    except Exception as exc:  # pragma: no cover - network/provider dependent
        raise DataUnavailableError(f"Could not retrieve {BTC_TICKER} from Yahoo Finance: {exc}") from exc
    if raw_data is None or raw_data.empty:
        raise DataUnavailableError("Yahoo Finance returned no daily candles.")
    # Do not silently reinterpret exchange-local daily labels as UTC.
    if not isinstance(raw_data.index, pd.DatetimeIndex) or raw_data.index.tz is None:
        raise DataValidationError("Provider daily candle timezone could not be verified.")
    return normalise_price_frame(raw_data)


def _empty_history() -> pd.DataFrame:
    return pd.DataFrame(columns=REQUIRED_COLUMNS)


def _metadata_path(path: Path) -> Path:
    return path.with_suffix(path.suffix + ".meta.json")


def _read_cache(path: Path, as_of) -> tuple[pd.DataFrame | None, pd.Timestamp | None]:
    if not path.exists():
        return None, None
    raw = path.read_bytes()
    raw_frame = validate_daily_dates(pd.read_csv(io.BytesIO(raw)))
    frame = validate_btc_data(completed_daily_rows(raw_frame, as_of))
    refreshed = None
    try:
        metadata = json.loads(_metadata_path(path).read_text(encoding="utf-8"))
        if isinstance(metadata, dict) and metadata.get("sha256") == hashlib.sha256(raw).hexdigest():
            candidate = utc_timestamp(metadata["last_successful_refresh"])
            if candidate <= utc_timestamp(as_of):
                refreshed = candidate
    except (OSError, ValueError, KeyError, TypeError):
        pass
    # Pre-Phase-7 cache files could have persisted an unfinished final candle.
    # Without matching provenance, never reuse that raw tail until refetched.
    if refreshed is None:
        frame = frame.loc[frame["date"] < raw_frame["date"].max()].reset_index(drop=True)
    validate_contiguous_days(frame)
    if not frame.empty and frame["date"].min() != pd.Timestamp(HISTORY_START):
        raise DataValidationError("Cached history does not start on the configured history start date.")
    return (None if frame.empty else frame), refreshed


def _write_cache(data: pd.DataFrame, path: Path, refreshed: pd.Timestamp) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = data.to_csv(index=False).encode("utf-8")
    meta = json.dumps({
        "last_successful_refresh": refreshed.isoformat(),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "source": SOURCE,
    }, indent=2).encode("utf-8")
    for target, content in ((path, raw), (_metadata_path(path), meta)):
        temporary = target.with_name(f"{target.name}.{uuid4().hex}.tmp")
        try:
            temporary.write_bytes(content)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)


def load_market_data(
    cache_path: Path = CACHE_PATH, *, downloader: Downloader | None = None, as_of=None,
) -> MarketDataSnapshot:
    """Fetch completed rows, preserve valid historical cache, fail closed on refresh failure.

    The request is anchored to its UTC start day, even if it completes after
    midnight. The latest expected candle must be present in the fresh response;
    legacy cache rows alone cannot establish its finality.
    """
    checked = utc_timestamp(as_of)
    current_day = utc_day(checked)
    expected = expected_completed_date(checked)
    path = Path(cache_path)
    cache_issue = None
    try:
        cached, last_refresh = _read_cache(path, checked)
    except (OSError, ValueError, TypeError) as exc:
        cached, last_refresh = None, None
        cache_issue = f"Cache unusable: {exc}"
    start = pd.Timestamp(HISTORY_START)
    if cached is not None:
        start = max(start, cached["date"].max() - pd.DateOffset(days=7))
    fetch = _download_yahoo_data if downloader is None else downloader
    try:
        fresh = validate_btc_data(completed_daily_rows(fetch(start, current_day), checked))
        frames = [fresh] if cached is None else [cached, fresh]
        history = validate_btc_data(pd.concat(frames, ignore_index=True).drop_duplicates("date", keep="last"))
        validate_contiguous_days(history)
    except Exception as exc:
        reason = f"Provider refresh unavailable or invalid: {exc}"
        if cache_issue:
            reason += f" {cache_issue}"
        return MarketDataSnapshot(
            cached if cached is not None else _empty_history(), checked, last_refresh,
            "cache" if cached is not None else "unavailable", reason,
        )

    refreshed = checked if as_of is not None else utc_timestamp()
    # Never attest the expected close if the response omitted it, even if cache
    # supplied that row. Retain the prior refresh provenance on failure.
    if not (fresh["date"] == expected).any():
        reason = f"Provider refresh missing the expected completed candle {expected.date()}."
        # A valid older series remains usable for explicitly historical analysis,
        # but do not overwrite a verified cache with a non-attesting refresh.
        return MarketDataSnapshot(history, checked, last_refresh, "historical", reason)
    if history["date"].min() != pd.Timestamp(HISTORY_START):
        return MarketDataSnapshot(
            history, checked, last_refresh, "historical",
            f"Required history starting {HISTORY_START} is incomplete.",
        )
    try:
        _write_cache(history, path, refreshed)
    except OSError:
        # Valid fresh data still supports this evaluation; no cache provenance
        # will be trusted unless the sidecar matches the exact written bytes.
        pass
    return MarketDataSnapshot(history, checked, refreshed, "fresh")


def load_btc_data(
    cache_path: Path = CACHE_PATH, *, downloader: Downloader | None = None, today=None,
) -> pd.DataFrame:
    """Compatibility loader for historical/retrospective scripts, not live decisions."""
    snapshot = load_market_data(cache_path, downloader=downloader, as_of=today)
    if snapshot.history.empty:
        raise DataUnavailableError(snapshot.issue or "No usable completed BTC history.")
    if snapshot.history["date"].min() != pd.Timestamp(HISTORY_START):
        raise DataValidationError(f"Required history starting {HISTORY_START} is incomplete.")
    if snapshot.latest_completed_date < utc_day(today) - pd.DateOffset(days=MAX_STALE_DAYS):
        raise DataValidationError(f"BTC data is stale: {snapshot.latest_completed_date.date()}.")
    return snapshot.history
