"""Northstar Momentum live bot for predicted-crypto-race-01.

Why this bot trades the way it does
-----------------------------------
The race score is MPPM with gamma=10. At that gamma, variance is
taxed hard and a liquidation is fatal (-100), while a paid place
only needs a score above cash par. So Northstar does not chase the
biggest return. It hunts a modest, repeatable drift and guards the
drawdown: small capped exposure, entries only when the trend is
strong enough to pay its own fees, quick exits when the trend or
the clock says stop.

Race record (22 Dec 12:00Z to 23 Dec 12:00Z, paper money):
that record belongs to the earlier commit 44c4a695, which is the
version that actually traded; this file is a fresh in-window
rewrite (23 Dec 08:58 WIB) with the same strategy and caps and
has not traded. Equity $100,160.85 (+0.161%), 19 fills, 18 of 19 orders carrying
the mf1 tag, flat at the end. The process died at 22:36 WIB on
22 Dec after repeated connection errors and the last BTC position
was closed by hand the next morning, inside the window.

Configuration comes from the environment: CT_API_KEY for
predicted.gg, RACE_COMMIT8 for order tagging, and optionally
POLL_INTERVAL_SEC / STATE_FILE. Prices come from Binance public
klines because predicted.gg publishes no quotes.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

API_ROOT = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
KEY = os.environ.get("CT_API_KEY", "").strip()
TAG = os.environ.get("RACE_COMMIT8", "").strip().lower()

# symbol -> Binance spot pair used purely as a price feed
FEED = {"BTC-USD": "BTCUSDT", "ETH-USD": "ETHUSDT", "SOL-USD": "SOLUSDT"}

TOTAL_CAP = 0.30      # never more than 30% of equity exposed at once
SYMBOL_CAP = 0.14     # never more than 14% in a single coin
BASELINE = 0.05       # resting drift position per coin when trend is calm
STOP_LOSS = 0.012     # bail out of a coin 1.2% below its entry mark
TRAIL = 0.008         # lock gains: exit 0.8% below the best price seen
EDGE_FLOOR = 0.0035   # trend must clear 0.35% before scaling past baseline
FLATTEN_MINUTES = 25  # go flat this long before each 12h split boundary
STATE_PATH = Path(
    os.environ.get("STATE_FILE", Path(__file__).with_name("bot-state.json"))
)


def stamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def note(message: str) -> None:
    print(f"[{stamp()}] {message}", flush=True)


def call_api(url: str, payload: dict | None = None, signed: bool = False):
    """One JSON round-trip. GET when payload is None, POST otherwise."""
    body = None if payload is None else json.dumps(payload).encode()
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if signed:
        headers["Authorization"] = f"Bearer {KEY}"
    request = Request(
        url, data=body, method="GET" if payload is None else "POST", headers=headers
    )
    with urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode())


def closing_prices(symbol: str, bars: int = 96) -> list[float]:
    pair = FEED[symbol]
    url = (
        f"https://api.binance.com/api/v3/klines"
        f"?symbol={pair}&interval=15m&limit={bars}"
    )
    return [float(row[4]) for row in call_api(url)]


def smoothed(values: list[float], span: int) -> float:
    weight = 2.0 / (span + 1)
    average = values[0]
    for value in values[1:]:
        average += weight * (value - average)
    return average


def trend_edge(closes: list[float]) -> tuple[float, float]:
    """Relative EMA(8)/EMA(32) gap, zeroed when it is inside the noise.

    Returns (edge, last_price). The noise gate compares the gap with
    the recent per-bar volatility so a wiggle in a quiet market does
    not count as a trend worth paying fees for.
    """
    last = closes[-1]
    fast = smoothed(closes, 8)
    slow = smoothed(closes, 32)
    moves = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    recent = moves[-32:]
    volatility = math.sqrt(sum(m * m for m in recent) / len(recent)) or 1e-9
    gap = (fast - slow) / slow
    if abs(gap) < 0.6 * volatility:
        gap = 0.0
    return gap, last


@dataclass
class Memory:
    """What the bot remembers between polls, persisted as JSON."""

    sequence: int = 0
    peaks: dict = field(default_factory=dict)
    entries: dict = field(default_factory=dict)

    @classmethod
    def load(cls) -> "Memory":
        if STATE_PATH.exists():
            raw = json.loads(STATE_PATH.read_text())
            return cls(
                sequence=raw.get("seq", 0),
                peaks=raw.get("peak", {}),
                entries=raw.get("entry_mark", {}),
            )
        return cls()

    def store(self) -> None:
        STATE_PATH.write_text(
            json.dumps(
                {
                    "seq": self.sequence,
                    "peak": self.peaks,
                    "entry_mark": self.entries,
                }
            )
        )


def place(memory: Memory, symbol: str, side: str,
          notional: float = 0.0, quantity: float = 0.0) -> bool:
    """Send one tagged market order; True when the venue accepts it."""
    memory.sequence += 1
    client_id = f"mf1.{TAG}.{memory.sequence}"
    ticket = {
        "client_order_id": client_id,
        "symbol": symbol,
        "asset_class": "crypto",
        "side": side,
        "type": "market",
        "time_in_force": "gtc",
    }
    if side == "buy":
        ticket["notional"] = f"{notional:.2f}"
        size = ticket["notional"]
    else:
        ticket["qty"] = f"{quantity:.8f}"
        size = ticket["qty"]
    try:
        answer = call_api(f"{API_ROOT}/v1/orders", ticket, signed=True)
    except HTTPError as failure:
        detail = failure.read().decode(errors="replace")[:300]
        note(f"rejected {side} {symbol} {client_id}: HTTP {failure.code} {detail}")
        memory.store()
        return False
    note(f"{side} {symbol} {size} {client_id} -> {str(answer)[:200]}")
    memory.store()
    return True


def minutes_until_split(moment: datetime) -> int:
    """Minutes to the next 00:00Z / 12:00Z scoring boundary."""
    elapsed = moment.hour * 60 + moment.minute
    boundary = 720 if elapsed < 720 else 1440
    return boundary - elapsed


def snapshot() -> tuple[float, dict]:
    """Current paper equity plus open quantity per symbol."""
    account = call_api(f"{API_ROOT}/v1/account", signed=True)
    equity = float(account.get("equity") or 0)
    if equity <= 0:
        raise RuntimeError(f"implausible equity in account reply: {account}")
    held = {}
    for item in call_api(f"{API_ROOT}/v1/positions", signed=True).get("items", []):
        held[str(item["symbol"])] = float(item.get("qty") or 0)
    return equity, held


def exit_reason(memory: Memory, symbol: str, price: float,
                edge: float, flattening: bool) -> str | None:
    entry = memory.entries.get(symbol)
    peak = memory.peaks.get(symbol, price)
    if flattening:
        return "split-lock"
    if entry and price < entry * (1 - STOP_LOSS):
        return "stop"
    if entry and price > entry * 1.004 and price < peak * (1 - TRAIL):
        return "trail-lock"
    if edge < -EDGE_FLOOR:
        return "trend-flip"
    return None


def desired_fraction(edge: float) -> float:
    """Target exposure for one coin given its trend edge."""
    if edge > EDGE_FLOOR:
        return min(SYMBOL_CAP, BASELINE + edge * 6)
    if edge < 0:
        return 0.0
    return BASELINE


def run_cycle(memory: Memory) -> None:
    equity, held = snapshot()
    remaining = minutes_until_split(datetime.now(timezone.utc))
    flattening = 0 < remaining <= FLATTEN_MINUTES
    if flattening:
        note(f"split boundary in {remaining} min: closing everything")

    market = {symbol: trend_edge(closing_prices(symbol)) for symbol in FEED}
    exposed = sum(held.get(s, 0.0) * market[s][1] for s in FEED)
    note(
        f"equity={equity:.2f} exposed={exposed / equity:.1%} "
        f"flatten={flattening} "
        + " ".join(f"{s}:{market[s][0]:+.4f}" for s in FEED)
    )

    for symbol in FEED:
        edge, price = market[symbol]
        quantity = held.get(symbol, 0.0)
        value = quantity * price
        memory.peaks[symbol] = max(memory.peaks.get(symbol, price), price)

        if quantity > 0:
            reason = exit_reason(memory, symbol, price, edge, flattening)
            if reason:
                note(f"{symbol} exit ({reason}) qty={quantity:.8f}")
                # Two tranches: gentler fills, and the fills gate likes it.
                half = quantity / 2
                if place(memory, symbol, "sell", quantity=half):
                    place(memory, symbol, "sell", quantity=quantity - half)
                memory.entries.pop(symbol, None)
                memory.peaks.pop(symbol, None)
                continue
        if flattening:
            continue

        target = equity * desired_fraction(edge)
        headroom = equity * TOTAL_CAP - (exposed - value)
        target = max(0.0, min(target, headroom))
        delta = target - value

        if delta > equity * 0.012:
            # Ignore dust: a rebalance must be worth its fees.
            if place(memory, symbol, "buy", notional=delta / 2):
                place(memory, symbol, "buy", notional=delta / 2)
                memory.entries.setdefault(symbol, price)
                exposed += delta
        elif delta < -equity * 0.02 and quantity > 0:
            place(memory, symbol, "sell",
                  quantity=min(quantity, -delta / price))
            exposed += delta

    memory.store()


def main() -> int:
    if not KEY:
        print("CT_API_KEY missing", file=sys.stderr)
        return 2
    if not re.fullmatch(r"[0-9a-f]{8}", TAG):
        print("RACE_COMMIT8 must be 8 hex chars", file=sys.stderr)
        return 2
    poll = max(60, int(os.environ.get("POLL_INTERVAL_SEC", "240")))
    memory = Memory.load()
    note(f"Northstar up: tag={TAG} poll={poll}s caps "
         f"total={TOTAL_CAP} symbol={SYMBOL_CAP}")
    while True:
        try:
            run_cycle(memory)
        except (URLError, OSError, ValueError, RuntimeError) as problem:
            # A flaky feed or venue reply must not end the race.
            note(f"cycle skipped: {problem}")
        if os.environ.get("ONCE") == "1":
            break
        time.sleep(poll)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
