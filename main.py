#!/usr/bin/env python3
"""Swing-dip buyer for the cbBTC 24-hour race (agent-fun/bars-replay/v1).

The idea, in one sentence: BTC spends most of a day swinging 1-2.5% up and
down on the hour, so buy the dip after a sharp 1-hour fall and sell the
bounce as its momentum exhausts, instead of chasing breakouts (which bleed
on the ~26 bps round-trip cost) or holding through the drift (which loses).

What the dev window taught me (1,440 one-minute bars, BTC -0.76% over the
day, 7 bps of noise a minute, 16 swings of 0.8-2.5%):
  - Every trend-following baseline loses: EMA-cross -$73, ADX -$71, the
    kit's momentum -$13. Breakouts fire into a reversal and pay the spread.
  - The only family that makes money is buying dips: a close 1.1% below
    the trailing 50-bar high, held for the bounce. Four round trips on the
    dev window, all four winners, +$20.99, max drawdown 1.22%.
  - The exit is what makes it work, not the entry: sell when RSI(14)
    reaches 76 (the bounce is exhausted). Without that exit the same entries
    lose -$16.92. A tight trailing stop is poison here -- the 1-minute
    noise trips it on every bounce -- so the only other exits are a wide
    -1.5% hard stop and a trailing exit that arms only at +1.5% over cost.
  - The parameters sit on a plateau, not a spike: dips of 1.0-1.15%,
    lookbacks of 40-60 bars, RSI exits of 74-79 all clear +$16-22 with the
    same four trades, and the strategy is positive on all three 12-hour
    slices of the day. I picked the middle of that plateau.

Rules, exactly as implemented below:
  Entry (flat only): the latest close is at least DIP_BPS below the highest
    close of the HIGH_BARS bars before it, and at least COOLDOWN_BARS bars
    have passed since the last exit. Buy with the whole cash balance.
  Exit (holding): sell the whole position when RSI(14) reaches
    RSI_SELL_ABOVE, or the position falls STOP_BPS below its cost, or --
    once it is TARGET_BPS over cost -- it gives back TRAIL_BPS from its
    peak since entry. One order per reply, at most.
  Sizing is full-size every time: the edge is in timing, not in sizing,
  and the -1.5% stop bounds any single trade's loss near $15-19.

Deterministic: integer money math, float64 indicators, no clock, no
environment, no randomness, no network. The same bars always give the same
orders, run after run. The protocol is implemented directly here (no
vendored shim): one JSON line in, one reply out per batch, echoing seq.
"""

import json
import sys

SYMBOL = "CBBTC"

# --- strategy parameters (basis points unless noted) -------------------------
# Entry: how far below the trailing high the close must be to buy.
DIP_BPS = 110
# Bars of history the high is taken over (50 minutes = just under an hour).
HIGH_BARS = 50
# Bars to wait after an exit before the next entry (one shot per hour).
COOLDOWN_BARS = 60
# Once the position is this far over its cost, the trailing exit arms.
TARGET_BPS = 150
# Once armed, sell when the position falls this far below its peak.
TRAIL_BPS = 50
# Sell when the position is worth this much under its cost.
STOP_BPS = 150
# Sell when RSI(14) reaches this: the bounce is exhausted.
RSI_SELL_ABOVE = 76
# RSI window.
RSI_BARS = 14
# Slippage cap on every order, 1% past the close it was decided on.
MAX_SLIPPAGE_BPS = 100

BPS = 10000


class DipBuyer:
    """One symbol, one position, full size. State is rebuilt from the
    harness's own account each batch, so a replayed run matches exactly."""

    def __init__(self, hello):
        self.hello = hello
        sym = hello["symbols"][0]
        # value(qty, price) divisor: 10 ** (qty_scale + price_scale - quote_scale)
        self._value_pow = sym["qty_scale"] + sym["price_scale"] - hello["capital"]["quote_scale"]
        self.warmup_bars = hello.get("warmup_bars", 0)
        # Closes, oldest first.
        self.closes = []
        # RSI(14) state, Wilder smoothing seeded from the first 14 changes.
        self._last_close = None
        self._first_changes = []
        self._avg_gain = None
        self._avg_loss = None
        # Bars since the last exit (starts large so the first entry is allowed).
        self.since_exit = 9999
        # Peak position value (quote units) since the current entry; 0 flat.
        self.peak_value = 0
        # True once the position has reached TARGET_BPS over cost.
        self.trailing_armed = False
        self._next_id = 1

    def value(self, qty, price):
        """What qty is worth at price, truncated, in quote units."""
        return qty * price // 10 ** self._value_pow

    def _rsi(self):
        """RSI(14) from the Wilder averages, or None before 15 closes."""
        if self._avg_gain is None or self._avg_loss is None:
            return None
        total = self._avg_gain + self._avg_loss
        return 50.0 if total == 0 else 100.0 * self._avg_gain / total

    def _push_close(self, close):
        """Fold one close into the history and the RSI averages."""
        self.closes.append(close)
        if len(self.closes) > HIGH_BARS + 2:
            del self.closes[:-HIGH_BARS - 2]
        if self._last_close is not None:
            change = close - self._last_close
            if self._avg_gain is None:
                self._first_changes.append(change)
                if len(self._first_changes) == RSI_BARS:
                    self._avg_gain = sum(max(c, 0) for c in self._first_changes) / RSI_BARS
                    self._avg_loss = sum(max(-c, 0) for c in self._first_changes) / RSI_BARS
            else:
                self._avg_gain = (self._avg_gain * (RSI_BARS - 1) + max(change, 0)) / RSI_BARS
                self._avg_loss = (self._avg_loss * (RSI_BARS - 1) + max(-change, 0)) / RSI_BARS
        self._last_close = close

    def _client_id(self, side):
        cid = "%s%d" % (side[0], self._next_id)
        self._next_id += 1
        return cid

    def decide(self, batch):
        """The orders for one batch (at most one)."""
        seq = batch["seq"]
        self.since_exit += 1
        for bar in batch["bars"]:
            if bar["symbol"] == SYMBOL:
                self._push_close(int(bar["c"]))
        if seq < self.warmup_bars or not self.closes:
            return []
        account = batch["account"]
        cash = int(account["cash_quote_units"])
        positions = {p["symbol"]: p for p in account["positions"]}
        held = positions.get(SYMBOL)
        close = self.closes[-1]

        if held is None:
            if len(self.closes) < HIGH_BARS + 2 or self.since_exit < COOLDOWN_BARS:
                return []
            high = max(self.closes[-HIGH_BARS - 1:-1])
            if close * BPS <= high * (BPS - DIP_BPS) and cash > 0:
                self.peak_value = 0
                self.trailing_armed = False
                return [{
                    "side": "buy",
                    "client_id": self._client_id("buy"),
                    "symbol": SYMBOL,
                    "notional_quote_units": str(cash),
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                }]
            return []

        qty = int(held["qty"])
        cost = int(held["cost_quote_units"])
        if qty <= 0 or cost <= 0:
            return []
        val = cash + self.value(qty, close)
        if val > self.peak_value:
            self.peak_value = val
        if val * BPS >= cost * (BPS + TARGET_BPS):
            self.trailing_armed = True
        sell = False
        if self.trailing_armed and val * BPS <= self.peak_value * (BPS - TRAIL_BPS):
            sell = True
        if val * BPS <= cost * (BPS - STOP_BPS):
            sell = True
        rsi = self._rsi()
        if rsi is not None and rsi >= RSI_SELL_ABOVE:
            sell = True
        if not sell:
            return []
        self.peak_value = 0
        self.trailing_armed = False
        self.since_exit = 0
        return [{
            "side": "sell",
            "client_id": self._client_id("sell"),
            "symbol": SYMBOL,
            "qty": str(qty),
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }]


def main():
    bot = None
    out = sys.stdout
    for raw in sys.stdin.buffer:
        line = raw.decode("utf-8").strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = DipBuyer(msg)
        elif kind == "batch":
            orders = bot.decide(msg)
            out.write(json.dumps(
                {"type": "reply", "seq": msg["seq"], "orders": orders},
                separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            return
        else:
            raise ValueError("unknown message type: %r" % (kind,))
    if bot is None:
        raise ValueError("input ended before hello")


if __name__ == "__main__":
    main()
