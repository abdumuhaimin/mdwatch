"""Load settings from a TOML file (default: /etc/mdwatch/mdwatch.toml)"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_PATH = Path(os.environ.get("MDWATCH_CONFIG", "/etc/mdwatch/mdwatch.toml"))


@dataclass
class MarketRules:
    stale_seconds: float # no tick for this long = stale
    spike_pct: float # move bigger than this vs last price = spike
    open_utc: str # "HH:MM", only alert inside trading hours
    close_utc: str


@dataclass
class Settings:
    group: str = "239.1.1.1"
    port: int = 5007
    interface: str = "0.0.0.0"
    feed_down_ratio: float = 0.8  # if this share of symbols is stale -> one FEED DOWN alert
    feed_down_silent_seconds: float = 5.0
    metrics_port: int = 9105
    markets: dict[str, MarketRules] = field(default_factory=dict)


def load(path: Path = DEFAULT_PATH) -> Settings:
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    feed = raw.get("feed", {})
    markets = {
        name: MarketRules(**rules) for name, rules in raw.get("markets", {}).items()
    }
    return Settings(
        group=feed.get("group", "239.1.1.1"),
        port=feed.get("port", 5007),
        interface=feed.get("interface", "0.0.0.0"),
        feed_down_ratio=raw.get("alerts", {}).get("feed_down_ratio", 0.8),
        feed_down_silent_seconds=raw.get("alerts", {}).get("feed_down_silent_seconds", 5.0),
        metrics_port=raw.get("metrics", {}).get("port", 9105),
        markets=markets,
    )
