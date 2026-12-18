# mdwatch

A small market data feed monitor built to run as a proper Linux service.

A simulator publishes price ticks over UDP multicast. The monitor joins the group,
tracks every symbol, and raises alerts for stale prices (aware of each market's
trading hours), price spikes, crossed markets and sequence gaps, and a global heartbeat
raises one FEED_DOWN when the feed goes silent. When most of the feed goes stale at once
it also raises a single FEED_DOWN alert instead of one per symbol.

Both processes run under systemd, log JSON to the journal, and the monitor exposes
Prometheus metrics. `docs/runbook.md` covers diagnosing failures on Linux.

```
feed_sim ──UDP multicast 239.1.1.1:5007──▶ monitor ──▶ JSON logs (journald)
                                              └──────▶ /metrics (Prometheus)
```

## Run locally

```bash
python3 -m venv venv && . venv/bin/activate
pip install -e . pytest
pytest -q

python -m mdwatch.feed_sim --rate 20 # terminal 1
MDWATCH_CONFIG=config/mdwatch.toml python -m mdwatch.monitor # terminal 2
curl -s localhost:9105/metrics # terminal 3
```

## Deploy as services (Ubuntu VM)

```bash
sudo useradd --system --shell /usr/sbin/nologin mdwatch
sudo mkdir -p /opt/mdwatch /etc/mdwatch
sudo cp -r . /opt/mdwatch && sudo python3 -m venv /opt/mdwatch/venv
sudo /opt/mdwatch/venv/bin/pip install /opt/mdwatch
sudo cp config/mdwatch.toml /etc/mdwatch/
sudo cp deploy/systemd/*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now mdwatch-feedsim mdwatch-monitor
journalctl -fu mdwatch-monitor
```

## Design notes

**Why UDP multicast?** Exchanges and market data vendors distribute prices over
multicast: one sender, many receivers, no per-subscriber cost. The trade-off is
no delivery guarantee, so the monitor tracks sequence numbers to detect loss.

**Stale detection runs on a timer, not on packet arrival.** A stale symbol is one
that has *stopped* sending, so you can't detect it by waiting for its next
message. The socket has a 1-second timeout so stale checks run even when the
feed is completely silent.

**Thresholds are session-aware and per market.** A symbol isn't stale if its
market is closed. Each market has its own trading hours (UTC) and stale
threshold. Sessions that cross midnight are handled.

**Global heartbeat and FEED_DOWN collapse.** The monitor detects any 5-second
period with no packets before running per-symbol checks. This catches total
silence immediately, independent of trading hours or individual stale thresholds.
The 80% stale-symbol ratio remains active for partial outages such as one market
losing its feed.

The feed-down rerun found two gaps in the old behavior: out-of-hours silence was
excluded from per-symbol checks, and per-market thresholds could delay or defeat
collapse. Forcing all sessions open and stopping the publisher for 12 seconds
produced 0 STALE alerts and 1 FEED_DOWN alert:
`{"kind":"FEED_DOWN","sym":null,"detail":"no packets for 5s"}`.

**One FEED_DOWN alert instead of dozens of STALE alerts.** If 80% or more of
in-session symbols go stale at once, the cause is almost certainly shared (the
feed, network or publisher), so the monitor raises a single FEED_DOWN alert.
50% would misreport a single-market outage as a global one; 100% would never
fire if one illiquid symbol happened to be quiet. *Next step: group by market,
so "all of JP stale, HK fine" is reported as a JP feed problem.*

**Alert deduplication.** Each symbol alerts once when it goes stale and is
cleared when it ticks again; FEED_DOWN alerts once and logs recovery. Without
this, the same alert fires every second and on-call engineers start ignoring it
(alert fatigue).

**Sequence gaps don't always mean the network lost packets.** A slow receiver
can overflow its socket buffer and the kernel silently drops packets
(`netstat -su` shows receive buffer errors). A publisher restart resets the
sequence. Two publishers on the same group produce alternating sequence ranges
(see runbook scenario 6).

**False positives from normal tick rates.** With random tick arrival, quiet
symbols exceeded a 10s threshold by chance. The simulator now ticks round-robin,
but in production thresholds should be set per symbol from its normal update
interval (e.g. alert when 5x later than usual), not one value per market.

**Bad ticks look like a spike and a reversal.** A single bad price shows as a
large move followed by an immediate move back. A production system might hold
the first spike for confirmation before alerting.

**Operability.** Runs under systemd (auto-restart, journald, non-root user,
basic hardening). Logs are one JSON object per line so they can be searched
with `journalctl`, `grep` or `jq`. A Prometheus `/metrics` endpoint exposes tick
counts, stale counts, last-tick time and alert counts.

**What I'd change for a real low-latency feed.** Binary messages instead of
JSON; a compiled feed handler (C++ or Rust) with kernel-bypass networking for
the hot path; A/B feed arbitration (two redundant feeds, take whichever packet
arrives first); per-symbol adaptive thresholds; and alerts routed to a paging
system rather than logs.

**Background.** This mirrors the stale price monitoring I designed for a
structured products desk across JP, HK, SG and AU, rebuilt here as a standalone
Linux service.

