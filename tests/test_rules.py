from datetime import datetime, timezone

from mdwatch import rules


def test_in_session():
    t = datetime(2027, 1, 5, 3, 0, tzinfo=timezone.utc)  # Tuesday, 03:00 UTC
    assert rules.in_session(t, "00:00", "06:00")
    assert not rules.in_session(t, "04:00", "06:00")


def test_stale():
    assert rules.check_stale("JP001", last_seen=100.0, now=105.0, stale_seconds=10) is None
    a = rules.check_stale("JP001", last_seen=100.0, now=111.0, stale_seconds=10)
    assert a is not None and a.kind == "STALE"


def test_spike():
    assert rules.check_spike("HK001", None, 100.0, 5) is None
    assert rules.check_spike("HK001", 100.0, 103.0, 5) is None
    assert rules.check_spike("HK001", 100.0, 120.0, 5).kind == "SPIKE" # type: ignore


def test_crossed():
    assert rules.check_crossed("SG001", 10.0, 10.1) is None
    assert rules.check_crossed("SG001", 10.2, 10.1).kind == "CROSSED" # type: ignore


def test_seq_gap():
    assert rules.check_seq_gap(None, 1) is None
    assert rules.check_seq_gap(1, 2) is None
    assert rules.check_seq_gap(1, 5).kind == "SEQ_GAP" # type: ignore


def test_collapse_to_feed_down():
    stale = [rules.Alert("STALE", f"JP{i:03d}", "") for i in range(45)]
    out = rules.collapse(stale, total_symbols=48, feed_down_ratio=0.8)
    assert len(out) == 1 and out[0].kind == "FEED_DOWN"


def test_collapse_keeps_few():
    stale = [rules.Alert("STALE", "JP001", "")]
    assert rules.collapse(stale, total_symbols=48, feed_down_ratio=0.8) == stale

def test_collapse_empty():
    assert rules.collapse([], 0, 0.8) == []

def test_spike_zero_prev():
    assert rules.check_spike("HK001", 0.0, 100.0, 5) is None # no crash

def test_stale_exact_boundary():
    # exactly at the threshold is NOT stale
    assert rules.check_stale("JP001", 100.0, 110.0, 10) is None


def test_feed_silent():
    alert = rules.check_feed_silent(last_tick_ts=100.0, now=106.0, silent_seconds=5.0)
    assert alert is not None
    assert alert.kind == "FEED_DOWN"
    assert alert.sym is None


def test_feed_not_silent():
    assert rules.check_feed_silent(last_tick_ts=100.0, now=105.0, silent_seconds=5.0) is None


def test_feed_silent_at_startup():
    assert rules.check_feed_silent(last_tick_ts=0.0, now=100.0, silent_seconds=5.0) is None

def test_in_session_overnight():
    t = datetime(2027, 1, 5, 23, 0, tzinfo=timezone.utc)
    assert rules.in_session(t, "22:00", "02:00") # session crosses midnight
    t2 = datetime(2027, 1, 5, 12, 0, tzinfo=timezone.utc)
    assert not rules.in_session(t2, "22:00", "02:00")
