# mdwatch runbook

## Quick health check

```bash
systemctl status mdwatch-monitor mdwatch-feedsim
journalctl -u mdwatch-monitor -n 50 --no-pager
curl -s localhost:9105/metrics
ss -ulpn | grep 5007 # is the monitor bound to the UDP port?
```

## Example Linux evidence

A normal Ubuntu/WSL health check showed both units active under systemd:

```text
● mdwatch-monitor.service - mdwatch market data monitor
   Loaded: loaded (/etc/systemd/system/mdwatch-monitor.service; enabled)
   Active: active (running)
   Main PID: 2269 (python)
   CPU: 31.530s

● mdwatch-feedsim.service - mdwatch feed simulator (test feed)
   Loaded: loaded (/etc/systemd/system/mdwatch-feedsim.service; enabled)
   Active: active (running)
   Main PID: 2237 (python)
```

The feed journal showed the multicast publisher start:

```text
Dec 18 16:00:44 MuhaiminClaw systemd[1]: Started mdwatch-feedsim.service - mdwatch feed simulator (test feed).
Dec 18 16:00:44 MuhaiminClaw python[2237]: feed_sim: 48 symbols -> 239.1.1.1:5007 at 20.0/s
```

A live metrics scrape returned:

```text
# TYPE mdwatch_ticks_total counter
mdwatch_ticks_total 249557
# TYPE mdwatch_symbols_tracked gauge
mdwatch_symbols_tracked 48
# TYPE mdwatch_symbols_stale gauge
mdwatch_symbols_stale 0
# TYPE mdwatch_last_tick_timestamp_seconds gauge
mdwatch_last_tick_timestamp_seconds 1797593472.565402
# TYPE mdwatch_alerts_total counter
mdwatch_alerts_total{kind="SEQ_GAP"} 229
mdwatch_alerts_total{kind="SPIKE"} 190
```

The monitor writes one JSON object per journal line. A split-brain publisher run produced an alternating sequence pattern and repeated spike alerts:

```json
{"ts":1797593425.893,"level":"WARNING","msg":"alert","kind":"SEQ_GAP","sym":null,"detail":"Sequence gap: 87 -> 249679"}
{"ts":1797593425.933,"level":"WARNING","msg":"alert","kind":"SEQ_GAP","sym":null,"detail":"Sequence gap: 249679 -> 88"}
{"ts":1797593425.943,"level":"WARNING","msg":"alert","kind":"SPIKE","sym":"SG007","detail":"Price changed by 56.8%"}
{"ts":1797593426.195,"level":"WARNING","msg":"alert","kind":"SPIKE","sym":"AU000","detail":"Price changed by 423.6%"}
```

This pattern indicates that two independently seeded publishers are sharing the group. Restarting or stopping the extra publisher is the first recovery step. On an isolated WSL run, use a temporary metrics port because the deployed monitor may already own port `9105`:

```bash
cp config/mdwatch.toml /tmp/mdwatch-wsl.toml
sed -i 's/port = 9105/port = 9106/' /tmp/mdwatch-wsl.toml
MDWATCH_CONFIG=/tmp/mdwatch-wsl.toml python3 -m mdwatch.monitor
```

## Scenario 1: Feed down (no ticks arriving)

- **Symptom:** FEED_DOWN alert; `mdwatch_last_tick_timestamp_seconds` stops moving.
- **Drill:** `sudo systemctl stop mdwatch-feedsim`; wait 12 seconds; run `journalctl -u mdwatch-monitor --since=-2min --no-pager`; restart with `sudo systemctl start mdwatch-feedsim`.
- **Before the heartbeat:**
  - Out of trading hours (14:00 UTC, all sessions closed): feed stopped → no alert at all.
  - Sessions forced open: JP/HK went stale at 10s, SG/AU at 15s → 48 STALE alerts over 7s,
    then `FEED_DOWN "48 out of 48 symbols are stale"`.
- **After the heartbeat:** All market sessions were forced open for the rerun. The two-minute journal showed `0` STALE alerts and `1` FEED_DOWN alert, about 5 seconds after the last packet:

```json
{"ts":1797603199.109,"level":"WARNING","msg":"alert","kind":"FEED_DOWN","sym":null,"detail":"no packets for 5s"}
```

- **Fix:** Restart the feed service and verify `mdwatch_last_tick_timestamp_seconds` advances again.
- **Takeaway:** Session-aware per-symbol thresholds are useful for stale prices but cannot reliably detect total feed silence; the global heartbeat makes the outage independent of symbols and trading hours.

## Scenario 2: Packet loss / sequence gaps

- **Symptom:** SEQ_GAP alerts with nonconsecutive packet numbers.
- **Drill:**
  1. `sudo tc qdisc add dev lo root netem loss 5%` had no effect; `tc -s qdisc` showed `Sent 0 pkt`. Multicast egress routes via `eth0` (`ip route get 239.1.1.1`).
  2. netem on `eth0` also did not create receiver gaps because multicast loopback delivered the local copy before the egress qdisc.
  3. Applied a receive-side drop with `sudo iptables -A INPUT -p udp --dport 5007 -m statistic --mode random --probability 0.05 -j DROP`.
- **What I saw:** The iptables counter recorded 21 dropped packets:

```text
   21  3077 DROP       17   --  *      *       0.0.0.0/0            0.0.0.0/0            udp dpt:5007 statistic mode random probability 0.04999999981
```

  The monitor logged sequence gaps such as:

```json
{"level":"WARNING","msg":"alert","kind":"SEQ_GAP","sym":null,"detail":"Sequence gap: 677 -> 679"}
```

- **Fix:** Remove the rule with `sudo iptables -D INPUT -p udp --dport 5007 -m statistic --mode random --probability 0.05 -j DROP`; verify the sequence advances normally.
- **Takeaway:** Fault injection must sit in the actual packet path: loopback and egress qdiscs did not drop the local multicast copy, while receive-side iptables did.

## Scenario 3: Monitor process crashes

- **Drill:** `sudo kill -9 $(pgrep -f mdwatch.monitor)`; wait 5 seconds; then `systemctl status mdwatch-monitor --no-pager` and `journalctl -u mdwatch-monitor --since "1 min ago" --no-pager | tail -8`.
- **What I saw:** The service runs as the `mdwatch` user, so an unprivileged direct kill is denied:

```text
2269 mdwatch python /opt/mdwatch/venv/bin/python -m mdwatch.monitor
bash: line 1: kill: (2269) - Operation not permitted
```

  Using sudo, `systemctl show -p MainPID mdwatch-monitor` changed from `2269` to `3832` after systemd restarted the monitor. The journal captured:

```text
21:59:40 mdwatch-monitor.service: Main process exited, code=killed, status=9/KILL
21:59:40 mdwatch-monitor.service: Failed with result 'signal'.
21:59:43 mdwatch-monitor.service: Scheduled restart job, restart counter is at 2.
21:59:43 Started mdwatch-monitor.service - mdwatch market data monitor.
21:59:43 python[3832]: {"msg": "started", "group": "239.1.1.1", "port": 5007}
```

- **Fix:** No manual repair is needed for `on-failure`; preserve crash logs and verify fresh metrics after the new PID starts.
- **Takeaway:** The monitor is resilient to process crashes only because systemd is configured to restart it, and least-privilege ownership means the kill needs sudo.

## Scenario 4: Disk full

- **Drill:** `sudo mkdir -p /mnt/mdwatch-full; sudo mount -t tmpfs -o size=20m tmpfs /mnt/mdwatch-full; sudo fallocate -l 25m /mnt/mdwatch-full/drill.img`; then check `df -h /mnt/mdwatch-full` and unmount.
- **What I saw:** The 25 MB allocation failed against the 20 MB tmpfs:

```text
fallocate: fallocate failed: No space left on device
```

  The tmpfs itself remained empty because the allocation failed before writing data:

```text
tmpfs   20M   0   20M   0%  /mnt/mdwatch-full
```

  `fallocate` is all-or-nothing: the 25 MB request failed outright instead of partly filling the filesystem. A process writing logs gradually would reach 100% first.
- **Fix:** Remove the drill file and unmount it with `sudo umount /mnt/mdwatch-full`; for real journal growth use `sudo journalctl --vacuum-size=500M` and set `SystemMaxUse=500M` under `[Journal]` in `/etc/systemd/journald.conf`.
- **Takeaway:** A small tmpfs is a reversible way to prove disk-full behavior without risking the host filesystem.

## Scenario 5: High CPU / slow processing

- **Drill:** `yes >/dev/null &; yes >/dev/null &`; observe `top -p $(pgrep -d, -f mdwatch.monitor)` and metrics, then `kill %1 %2`.
- **What I saw:** Two CPU drills started successfully and showed:

```text
PID STAT %CPU %MEM COMMAND
3778 R+ 100 0.0 yes
3779 R+ 100 0.0 yes
```

  A process check after the drill showed the monitor and feed simulator still running normally.

  A post-drill metrics scrape showed 48 tracked symbols, 0 stale symbols and an advancing timestamp.
- **Fix:** Stop the `yes` processes; if the monitor itself stays CPU-bound, use `pidstat 1 10`, `top -H -p <pid>`, or `py-spy top --pid <pid>` to isolate the hot path.
- **Takeaway:** CPU saturation in external workloads should not be confused with monitor saturation; compare the process-specific CPU and metric counters before escalating.

## Scenario 6: Two publishers on the same group (split brain)

- **Symptom:** continuous SEQ_GAP alerts alternating between two number ranges
  (e.g. 7975 -> 306 -> 7976 -> 307), plus SPIKE alerts on almost every symbol.
- **Drill:** start two `feed_sim` processes at the same time.
- **What I saw:** See the JSON lines under Example Linux evidence: sequence `87 -> 249679 -> 88`, followed by repeated SPIKE alerts.
- **Diagnose:**
  - The alternating sequence pattern is the giveaway.
  - `sudo tcpdump -ni any udp port 5007 -c 20`: two different source addresses or ports.
  - `ps aux | grep feed_sim` (Linux) / `tasklist | grep -i python` (Windows).
- **Root cause:** a second publisher was left running (in production: a backup
  feed handler starting during failover while the primary is still alive).
- **Fix:** stop the extra publisher; consider alerting on multiple source addresses.