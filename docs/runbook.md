# mdwatch runbook

Fill each section in by actually breaking the system on your VM and writing down
what you saw. Paste real command output. This file is what shows Linux depth.

## Quick health check

```bash
systemctl status mdwatch-monitor mdwatch-feedsim
journalctl -u mdwatch-monitor -n 50 --no-pager
curl -s localhost:9105/metrics
ss -ulpn | grep 5007 # is the monitor bound to the UDP port?
```

## Scenario 1: Feed down (no ticks arriving)

- **Symptom:** FEED_DOWN alert; `mdwatch_last_tick_timestamp_seconds` stops moving.
- **Drill:** `python -m mdwatch.feed_sim --down-after 30`
- **Diagnose:** TODO. Is the sender alive? Is traffic on the wire?
  `sudo tcpdump -ni any udp port 5007 -c 10`
  Has the monitor joined the group? `ip maddr show` / `netstat -gn`
- **Fix / escalate:** TODO

## Scenario 2: Packet loss / sequence gaps

- **Symptom:** SEQ_GAP alerts.
- **Drill:** TODO (hint: `sudo tc qdisc add dev lo root netem loss 5%`, remove with `tc qdisc del dev lo root`)
- **Diagnose:** TODO. Check `netstat -su` for receive buffer errors. What does `net.core.rmem_max` do?
- **Fix:** TODO

## Scenario 3: Monitor process crashes

- **Drill:** `sudo kill -9 $(pgrep -f mdwatch.monitor)`
- **What systemd does:** TODO (look at `Restart=` and `RestartSec=`, and the journal)
- **Diagnose:** `journalctl -u mdwatch-monitor --since "10 min ago"`

## Scenario 4: Disk full

- **Drill:** TODO (e.g. `fallocate -l` a big file on a small test disk)
- **Diagnose:** `df -h`, `du -sh /var/log/* | sort -h`, `journalctl --disk-usage`
- **Fix:** TODO (`journalctl --vacuum-size=`, journald `SystemMaxUse=`)

## Scenario 5: High CPU / slow processing

- **Diagnose:** `top -p $(pgrep -f mdwatch.monitor)`, `pidstat 1`, `py-spy top --pid <pid>`
- **Notes:** TODO

## Scenario 6: Two publishers on the same group (split brain)

- **Symptom:** continuous SEQ_GAP alerts alternating between two number ranges
  (e.g. 7975 -> 306 -> 7976 -> 307), plus SPIKE alerts on almost every symbol.
- **Drill:** start two `feed_sim` processes at the same time.
- **Diagnose:**
  - The alternating sequence pattern is the giveaway.
  - `sudo tcpdump -ni any udp port 5007 -c 20`: two different source addresses or ports.
  - `ps aux | grep feed_sim` (Linux) / `tasklist | grep -i python` (Windows).
- **Root cause:** a second publisher was left running (in production: a backup
  feed handler starting during failover while the primary is still alive).
- **Fix:** stop the extra publisher; consider alerting on multiple source addresses.