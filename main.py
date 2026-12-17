"""Early-momentum paper bot for the pumpfun-replay/v2 sprint.

Idea in one line: only join a young bonding curve after its first trades
have already lifted the price a little, take a small fixed-size bite,
and leave quickly on a tight profit target, a tight stop, a trailing
give-back, or a short time stop.  Each coin is traded at most once, a
global buy cooldown and a hard cap on the number of buys keep churn
(and therefore fees) down, and late in the window the entry bar drops
just enough to clear the twenty-coin round-trip guardrail.
"""

import json
import sys
from collections import deque

LAMPORTS = 1_000_000_000
TARGET_BUY = 15_000_000          # 0.015 SOL when the size cap allows it
MIN_BUY = 11_500_000             # safely above the 0.01 SOL guardrail
MAX_BUYS = 34                    # hard churn cap for the whole window
MAX_OPEN = 4                     # stay under the harness cap of five
BUY_COOLDOWN_SLOTS = 40          # minimum gap between two entries
TAKE_PROFIT = 1.38               # exit at +38% over entry value
STOP_LOSS = 0.90                 # exit at -10% under entry value
TRAIL_ARM = 1.12                 # trailing exit arms at +12%
TRAIL_GIVEBACK = 0.90           # ...and fires on a 10% fall from peak
TIME_STOP_SLOTS = 1_400          # roughly nine minutes per position
LATE_SLOT = 38_000               # elapsed slots where entries relax
END_SLOT = 52_000                # elapsed slots where we flatten out


def as_int(value, fallback=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def as_bool(value):
    if isinstance(value, bool):
        return value
    return str(value).lower() in ("true", "1", "yes")


class Coin:
    """Everything remembered about one mint while it is watched."""

    __slots__ = (
        "mint", "first_slot", "first_price", "price", "peak_price",
        "trades", "buys", "sells", "real_quote", "complete",
        "history", "entered", "entry_slot", "entry_price",
        "peak_ratio", "sell_sent",
    )

    def __init__(self, mint, slot):
        self.mint = mint
        self.first_slot = slot
        self.first_price = None
        self.price = None
        self.peak_price = None
        self.trades = 0
        self.buys = 0
        self.sells = 0
        self.real_quote = 0
        self.complete = False
        self.history = deque(maxlen=48)
        self.entered = False
        self.entry_slot = None
        self.entry_price = None
        self.peak_ratio = 1.0
        self.sell_sent = False

    def note_price(self, slot, virtual_quote, virtual_token, real_quote):
        if virtual_quote <= 0 or virtual_token <= 0:
            return
        price = virtual_quote / virtual_token
        if self.first_price is None:
            self.first_price = price
        self.price = price
        if self.peak_price is None or price > self.peak_price:
            self.peak_price = price
        self.real_quote = real_quote
        self.history.append((slot, price))

    def drift(self, lookback_slots):
        """Price change versus the oldest sample inside the lookback."""
        if self.price is None or not self.history:
            return 1.0
        newest_slot = self.history[-1][0]
        base = None
        for slot, price in self.history:
            if slot >= newest_slot - lookback_slots:
                base = price
                break
        if not base:
            return 1.0
        return self.price / base


class SprintBot:
    def __init__(self, hello):
        caps = hello.get("caps") or {}
        self.max_orders = as_int(caps.get("max_orders_per_batch"), 16) or 16
        self.order_bps = as_int(caps.get("max_order_bps_of_real_reserve"), 100)
        capital = (hello.get("capital") or {}).get("lamports")
        self.cash = as_int(capital, 10 * LAMPORTS)
        self.coins = {}
        self.positions = {}
        self.pending = {}
        self.start_slot = None
        self.last_buy_slot = -10 ** 9
        self.buys_sent = 0
        self.round_trips = 0
        self.counter = 0

    def coin_for(self, mint, slot):
        coin = self.coins.get(mint)
        if coin is None:
            coin = Coin(mint, slot)
            self.coins[mint] = coin
        return coin

    def ingest(self, batch):
        slot = as_int(batch.get("slot"))
        if self.start_slot is None:
            self.start_slot = slot
        for fill in batch.get("fills") or []:
            self.pending.pop(fill.get("client_id"), None)
            if fill.get("side") == "sell" and fill.get("status") == "filled":
                self.round_trips += 1
        account = batch.get("account") or {}
        self.cash = as_int(account.get("cash_lamports"), self.cash)
        self.positions = {}
        for pos in account.get("positions") or []:
            tokens = as_int(pos.get("token_amount"))
            if tokens > 0:
                self.positions[pos.get("mint")] = (
                    tokens, as_int(pos.get("cost_lamports")))
        for mark in batch.get("marks") or []:
            coin = self.coin_for(mark.get("mint"), as_int(mark.get("slot"), slot))
            coin.note_price(
                as_int(mark.get("slot"), slot),
                as_int(mark.get("virtual_quote_reserves")),
                as_int(mark.get("virtual_token_reserves")),
                as_int(mark.get("real_quote_reserves")),
            )
        for event in batch.get("events") or []:
            self.ingest_event(event, slot)
        return slot

    def ingest_event(self, event, batch_slot):
        mint = event.get("mint")
        if not mint:
            return
        slot = as_int(event.get("slot"), batch_slot)
        coin = self.coin_for(mint, slot)
        kind = event.get("event")
        if kind == "CompleteEvent":
            coin.complete = True
            return
        virtual_quote = as_int(event.get("virtual_quote_reserves"))
        virtual_token = as_int(event.get("virtual_token_reserves"))
        real_quote = as_int(event.get("real_quote_reserves"))
        if kind == "TradeEvent":
            coin.trades += 1
            if as_bool(event.get("is_buy")):
                coin.buys += 1
            else:
                coin.sells += 1
            # The first traded price anchors the momentum measurement;
            # the create-event reserves alone never set that anchor.
            coin.note_price(slot, virtual_quote, virtual_token, real_quote)
        elif kind == "CreateEvent":
            coin.real_quote = real_quote
            if coin.price is None and virtual_quote > 0 and virtual_token > 0:
                coin.price = virtual_quote / virtual_token
                coin.peak_price = coin.price

    def pending_mints(self):
        return {order["mint"] for order in self.pending.values()}

    def next_id(self):
        self.counter += 1
        return "rw2-%d" % self.counter

    def exit_orders(self, slot, elapsed):
        orders = []
        busy = self.pending_mints()
        for mint, (tokens, cost) in sorted(self.positions.items()):
            coin = self.coins.get(mint)
            if coin is None or coin.sell_sent or mint in busy:
                continue
            if coin.price is None or cost <= 0:
                continue
            ratio = tokens * coin.price / cost
            if ratio > coin.peak_ratio:
                coin.peak_ratio = ratio
            held = slot - (coin.entry_slot or slot)
            trailing = (
                coin.peak_ratio >= TRAIL_ARM
                and ratio <= coin.peak_ratio * TRAIL_GIVEBACK
            )
            should_exit = (
                ratio >= TAKE_PROFIT
                or ratio <= STOP_LOSS
                or trailing
                or held >= TIME_STOP_SLOTS
                or elapsed >= END_SLOT
                or coin.complete
            )
            if should_exit:
                coin.sell_sent = True
                order = {
                    "side": "sell",
                    "client_id": self.next_id(),
                    "mint": mint,
                    "token_amount": str(tokens),
                    "max_slippage_bps": 900,
                }
                orders.append(order)
                self.pending[order["client_id"]] = order
        return orders

    def entry_candidate(self, coin, slot, elapsed):
        if coin.entered or coin.complete or coin.price is None:
            return None
        if coin.first_price is None or coin.trades < 3:
            return None
        age = slot - coin.first_slot
        if age < 0 or age > 9_000:
            return None
        lift = coin.price / coin.first_price
        late = elapsed >= LATE_SLOT and self.round_trips + len(self.positions) < 24
        low = 1.02 if late else 1.12
        high = 1.85 if late else 1.50
        if not (low <= lift <= high):
            return None
        if coin.drift(90) < (0.995 if late else 1.03):
            return None
        if coin.buys < coin.sells + (0 if late else 1):
            return None
        cap = coin.real_quote * self.order_bps // 10_000
        size = min(TARGET_BUY, cap * 95 // 100)
        if size < MIN_BUY:
            return None
        score = (lift - 1.0) + 0.35 * (coin.drift(90) - 1.0)
        score += min(coin.real_quote, 8 * LAMPORTS) / (40 * LAMPORTS)
        return score, size

    def entry_orders(self, slot, elapsed, slots_left):
        if slots_left <= 0 or self.buys_sent >= MAX_BUYS:
            return []
        if elapsed >= END_SLOT - 600:
            return []
        if slot - self.last_buy_slot < BUY_COOLDOWN_SLOTS:
            return []
        open_count = len(self.positions) + sum(
            1 for order in self.pending.values() if order["side"] == "buy")
        room = min(MAX_OPEN - open_count, slots_left)
        if room <= 0:
            return []
        busy = self.pending_mints()
        ranked = []
        for coin in self.coins.values():
            if coin.mint in busy or coin.mint in self.positions:
                continue
            found = self.entry_candidate(coin, slot, elapsed)
            if found is not None:
                ranked.append((found[0], coin.mint, found[1], coin))
        ranked.sort(key=lambda item: (-item[0], item[1]))
        orders = []
        for _score, mint, size, coin in ranked[:room]:
            if size + 200_000 > self.cash:
                continue
            coin.entered = True
            coin.entry_slot = slot
            coin.entry_price = coin.price
            coin.peak_ratio = 1.0
            order = {
                "side": "buy",
                "client_id": self.next_id(),
                "mint": mint,
                "quote_lamports": str(size),
                "max_slippage_bps": 700,
            }
            orders.append(order)
            self.pending[order["client_id"]] = order
            self.buys_sent += 1
            self.last_buy_slot = slot
            self.cash -= size + 200_000
        return orders

    def decide(self, batch):
        slot = self.ingest(batch)
        elapsed = slot - (self.start_slot or slot)
        orders = self.exit_orders(slot, elapsed)
        orders += self.entry_orders(
            slot, elapsed, self.max_orders - len(orders))
        return orders[: self.max_orders]


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        message = json.loads(line)
        kind = message.get("type")
        if kind == "hello":
            bot = SprintBot(message)
        elif kind == "batch":
            if bot is None:
                bot = SprintBot({})
            reply = {
                "type": "reply",
                "seq": message.get("seq"),
                "orders": bot.decide(message),
            }
            out.write(json.dumps(reply, separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()
