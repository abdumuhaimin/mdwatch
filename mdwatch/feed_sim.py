"""Feed simulator: sends fake price ticks over UDP multicast"""

from __future__ import annotations

import argparse
import itertools
import json
import random
import socket
import time

MARKETS = ["JP", "HK", "SG", "AU"]


def make_universe(n_per_market: int = 12) -> dict[str, dict]:
    universe = {}
    for m in MARKETS:
        for i in range(n_per_market):
            sym = f"{m}{i:03d}"
            mid = round(random.uniform(10, 500), 2)
            universe[sym] = {"market": m, "mid": mid}
    return universe


def make_socket(ttl: int = 1) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, ttl)
    # Lets a receiver on the same host see our packets (handy on one VM).
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
    return sock


def next_tick(sym: str, state: dict, seq: int) -> dict:
    state["mid"] = max(0.01, state["mid"] * (1 + random.gauss(0, 0.0005)))
    spread = state["mid"] * 0.0005
    return {
        "seq": seq,
        "sym": sym,
        "mkt": state["market"],
        "bid": round(state["mid"] - spread, 4),
        "ask": round(state["mid"] + spread, 4),
        "last": round(state["mid"], 4),
        "ts": time.time(),
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--group", default="239.1.1.1")
    p.add_argument("--port", type=int, default=5007)
    p.add_argument("--rate", type=float, default=20, help="ticks per second")

    # Fault switches.
    p.add_argument("--stale", nargs="*", default=[], help="symbols that stop ticking")
    p.add_argument("--spike", default=None, help="symbol that jumps 20%% once")
    p.add_argument("--cross", default=None, help="symbol whose bid goes above ask")
    p.add_argument("--down-after", type=float, default=None,
                   help="stop the whole feed after N seconds (feed-down drill)")
    p.add_argument("--loss", type=float, default=0.0,
                   help="probability of dropping a tick before sending (0.0 to 1.0)")
    args = p.parse_args()

    universe = make_universe()
    sock = make_socket()
    seq = 0
    start = time.time()
    print(f"feed_sim: {len(universe)} symbols -> {args.group}:{args.port} at {args.rate}/s", flush=True)

    symbols = itertools.cycle(list(universe))

    stale_symbols = set(args.stale)
    spike_sent = False

    while True:
        if args.down_after is not None and time.time() - start >= args.down_after:
            time.sleep(1 / args.rate)
            continue

        sym = next(symbols)
        if sym in stale_symbols:
            time.sleep(1 / args.rate)
            continue

        seq += 1
        if args.loss > 0.0 and random.random() < args.loss:
            time.sleep(1 / args.rate)
            continue

        tick = next_tick(sym, universe[sym], seq)

        if args.spike == sym and not spike_sent and time.time() - start > 5:
            tick["last"] = round(tick["last"] * 1.2, 4)
            tick["bid"] = round(tick["bid"] * 1.2, 4)
            tick["ask"] = round(tick["ask"] * 1.2, 4)
            spike_sent = True

        if args.cross == sym:
            tick["bid"], tick["ask"] = tick["ask"], tick["bid"]

        sock.sendto(json.dumps(tick).encode(), (args.group, args.port))
        time.sleep(1 / args.rate)


if __name__ == "__main__":
    main()
