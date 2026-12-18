"""Monitor service: joins the multicast group, tracks every symbol, raises alerts"""

from __future__ import annotations

import json
import logging
import signal
import socket
import struct
import sys
import time

from . import config, rules
from .metrics import Metrics

log = logging.getLogger("mdwatch")


class JsonFormatter(logging.Formatter):
    """One JSON object per line, so journalctl / grep / jq can parse it."""

    def format(self, record: logging.LogRecord) -> str:
        out = {"ts": round(record.created, 3), "level": record.levelname, "msg": record.getMessage()}
        out.update(getattr(record, "extra_fields", {}))
        return json.dumps(out)


def setup_logging() -> None:
    h = logging.StreamHandler(sys.stdout)  # systemd captures stdout into the journal
    h.setFormatter(JsonFormatter())
    log.addHandler(h)
    log.setLevel(logging.INFO)


def join_multicast(group: str, port: int, iface: str) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("", port))
    mreq = struct.pack("4s4s", socket.inet_aton(group), socket.inet_aton(iface))
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
    sock.settimeout(1.0)  # wake up every second to run stale checks even if no packets
    return sock


def alert(a: rules.Alert, metrics: Metrics) -> None:
    metrics.alerts_total[a.kind] = metrics.alerts_total.get(a.kind, 0) + 1
    log.warning("alert", extra={"extra_fields": {"kind": a.kind, "sym": a.sym, "detail": a.detail}})


def main() -> None:
    setup_logging()
    s = config.load()
    metrics = Metrics(port=s.metrics_port)
    metrics.start()

    running = True

    def stop(signum, _frame):  # systemd sends SIGTERM on `systemctl stop`
        nonlocal running
        log.info("shutdown", extra={"extra_fields": {"signal": signum}})
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    sock = join_multicast(s.group, s.port, s.interface)
    log.info("started", extra={"extra_fields": {"group": s.group, "port": s.port}})

    monitor_start = time.time()

    last_seen: dict[str, float] = {}
    last_price: dict[str, float] = {}
    market_of: dict[str, str] = {}
    prev_seq: int | None = None
    last_stale_check = 0.0
    already_stale: set[str] = set() # created ONCE, it survives across loops
    feed_down_active = False
    silent_feed_down_active = False

    while running:
        try:
            data, _addr = sock.recvfrom(65535)
        except socket.timeout:
            data = None

        now = time.time()

        if data:
            try:
                tick = json.loads(data)
                sym, mkt, seq = tick["sym"], tick["mkt"], tick["seq"]
            except (ValueError, KeyError):
                log.warning("bad_packet")
                continue

            metrics.ticks_total += 1
            market_of[sym] = mkt
            last_seen[sym] = now
            metrics.last_tick_ts = now
            already_stale.discard(sym)  # it ticked, so it's no longer stale

            mr = s.markets.get(mkt)
            checks = [
                rules.check_seq_gap(prev_seq, seq),
                rules.check_crossed(sym, tick["bid"], tick["ask"]),
            ]
            if mr:
                checks.append(rules.check_spike(sym, last_price.get(sym), tick["last"], mr.spike_pct))
            for a in checks:
                if a:
                    alert(a, metrics)

            prev_seq = seq
            last_price[sym] = tick["last"]

        if now - last_stale_check >= 1.0:
            last_stale_check = now

            last_packet_age = now - metrics.last_tick_ts if metrics.last_tick_ts else now - monitor_start
            last_tick_for_check = metrics.last_tick_ts or monitor_start
            silent_alert = rules.check_feed_silent(last_tick_for_check, now, s.feed_down_silent_seconds)
            if silent_alert:
                if not silent_feed_down_active:
                    alert(silent_alert, metrics)
                    silent_feed_down_active = True
                feed_down_active = False
                metrics.symbols_tracked = len(last_seen)
                metrics.symbols_stale = 0
                continue

            if silent_feed_down_active:
                log.info("feed_recovered")
                silent_feed_down_active = False

            stale: list[rules.Alert] = []
            in_session_count = 0

            for sym, last in last_seen.items():
                mr = s.markets.get(market_of.get(sym, ""))
                if not mr or not rules.in_session(rules.utcnow(), mr.open_utc, mr.close_utc):
                    continue
                in_session_count += 1
                a = rules.check_stale(sym, last, now, mr.stale_seconds)
                if a:
                    stale.append(a)

            collapsed = rules.collapse(stale, in_session_count, s.feed_down_ratio)

            if collapsed and collapsed[0].kind == "FEED_DOWN":
                if not feed_down_active:        # alert once, not every second
                    alert(collapsed[0], metrics)
                    feed_down_active = True
            else:
                if feed_down_active:
                    log.info("feed_recovered")
                feed_down_active = False
                for a in collapsed:
                    if a.sym not in already_stale:   # alert each symbol once
                        alert(a, metrics)
                        already_stale.add(a.sym) # type: ignore

            metrics.symbols_tracked = len(last_seen)
            metrics.symbols_stale = len(stale)

    sock.close()
    log.info("stopped")


if __name__ == "__main__":
    main()
