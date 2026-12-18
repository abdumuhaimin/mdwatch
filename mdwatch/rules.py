"""Alert rules"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time as dtime, timezone


@dataclass
class Alert:
    kind: str # "STALE", "SPIKE", "CROSSED", "FEED_DOWN", "SEQ_GAP"
    sym: str | None
    detail: str


def in_session(now_utc: datetime, open_utc: str, close_utc: str) -> bool:
    """True if now_utc's time of day is between open and close (inclusive)."""
    open_time = dtime.fromisoformat(open_utc)
    close_time = dtime.fromisoformat(close_utc)
    current_time = now_utc.time()

    if open_time <= close_time:
        return open_time <= current_time <= close_time
    else:
        return open_time <= current_time or current_time <= close_time


def check_stale(sym: str, last_seen: float, now: float, stale_seconds: float) -> Alert | None:
    """Return a STALE alert if no tick for longer than stale_seconds, else None."""
    if now - last_seen > stale_seconds:
        return Alert(kind="STALE", sym=sym, detail=f"No tick for {now - last_seen:.1f} seconds")
    return None


def check_feed_silent(last_tick_ts: float, now: float, silent_seconds: float) -> Alert | None:
    """Return a FEED_DOWN alert when no packet has arrived within the heartbeat threshold."""
    if last_tick_ts and now - last_tick_ts > silent_seconds:
        return Alert(kind="FEED_DOWN", sym=None, detail=f"no packets for {now - last_tick_ts:.0f}s")
    return None


def check_spike(sym: str, prev_last: float | None, new_last: float, spike_pct: float) -> Alert | None:
    """Return a SPIKE alert if |new/prev - 1| * 100 > spike_pct. None if no previous price."""
    if not prev_last or prev_last is None:
        return None
    change_pct = (new_last - prev_last) / prev_last * 100
    if abs(change_pct) > spike_pct:
        return Alert(kind="SPIKE", sym=sym, detail=f"Price changed by {change_pct:.1f}%")
    return None


def check_crossed(sym: str, bid: float, ask: float) -> Alert | None:
    """Return a CROSSED alert if bid > ask."""
    if bid > ask:
        return Alert(kind="CROSSED", sym=sym, detail=f"Bid {bid} > Ask {ask}")
    return None


def check_seq_gap(prev_seq: int | None, seq: int) -> Alert | None:
    """Return a SEQ_GAP alert if seq != prev_seq + 1 (packets lost or reordered)."""
    if not prev_seq or prev_seq is None:
        return None
    if seq != prev_seq + 1:
        return Alert(kind="SEQ_GAP", sym=None, detail=f"Sequence gap: {prev_seq} -> {seq}")
    return None


def collapse(stale_alerts: list[Alert], total_symbols: int, feed_down_ratio: float) -> list[Alert]:
    """If stale symbols >= feed_down_ratio * total, return ONE FEED_DOWN alert."""
    if not stale_alerts or total_symbols == 0:
        return stale_alerts
    
    if len(stale_alerts) >= total_symbols * feed_down_ratio:
        return [Alert(kind="FEED_DOWN", sym=None, detail=f"{len(stale_alerts)} out of {total_symbols} symbols are stale")]
    return stale_alerts


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
