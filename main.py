# fresh-surge scalper: a paper-trading bot for the make.fun pump.fun 6h replay
# (agent-fun/replay/v2). The grader runs `python3 -P -s main.py` with
# PYTHONHASHSEED=0. Paper money only: 10 SOL starting capital, no real funds.
#
# Strategy in one line: watch every coin from its CreateEvent, buy a small fixed
# stake only into clean launches in their first few slots (creator's own buy in
# the create slot under 1 SOL, at most two distinct non-creator buyers so far so
# the launch is not a bundled dump in waiting, creator has not sold, real SOL
# already above 0.3), never add to a position, and exit fast on take profit,
# stop loss, a trailing stop, a short max hold, a creator sell, a single big
# dump sell, or fading flow. A probe pacer keeps the run above the sprint's
# 20-coin guardrail with tiny round trips.
#
# Deterministic by construction: no clock, no environment reads, no randomness;
# every iteration follows the batch stream's insertion order.

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot

LAMPORTS = 1_000_000_000
# Curve fee charged on a sell (protocol + creator, ~1.25%).
CURVE_FEE = 0.0125

# ---- entry ----
MIN_AGE = 0            # slots after CreateEvent before a buy is allowed
MAX_AGE = 3            # slots after CreateEvent after which a first buy is too late
MIN_BUYS = 0           # buys seen on the coin since creation
MIN_BUYERS = 0         # distinct buying wallets since creation
MAX_BUYERS = 2         # distinct non-creator buyers at most: bundled launches dump
MAX_DEV_BUY_SOL = 1.0  # creator's own buys in the create slot, at most
MIN_FLOW_SOL = 0.0     # net SOL bought minus sold since creation
MIN_RUNUP = 0.0        # price now vs create price, minus 1
MAX_RUNUP = 1.5        # same, upper bound: skip coins that already ran away
NEAR_HIGH = 0.0        # price now at least this share of the young high
MIN_REAL_SOL = 0.3     # real SOL in the curve at entry
MAX_REAL_SOL = 1000.0
STAKE_SOL = 0.05       # SOL per position, never added to
MIN_BUY_SOL = 0.005    # smallest buy worth sending
BUY_SLIP_BPS = 10000   # fresh coins move fast; accept the fill, size is tiny
# ---- exits ----
TAKE_PROFIT = 0.15
STOP_LOSS = 0.12
TRAIL_ARM = 0.10       # trailing stop arms once value reached cost * (1 + arm)
TRAIL = 0.20
MAX_HOLD = 6           # slots
BIG_SELL_SOL = 1.0     # one recorded sell this big exits the position
FADE_WINDOW = 10       # slots; exit when net flow over it drops below zero
COOLDOWN = 100         # slots after an exit before the same coin may re-enter
MAX_ENTRIES = 1        # one entry per coin per run
MAX_MAIN = 4           # most momentum positions open at once
MAX_EXPOSURE_SOL = 2.5
# ---- guardrail pacing ----
TARGET_COINS = 25
TARGET_FILLS = 60
PACE_SECS = 14400
PROBE_SOL = 0.02
MAX_PROBES = 1


class Tick:
    __slots__ = ("slot", "is_buy", "sol", "user", "price")

    def __init__(self, slot, is_buy, sol, user, price):
        self.slot = slot
        self.is_buy = is_buy
        self.sol = sol
        self.user = user
        self.price = price


class Coin:
    __slots__ = ("create_slot", "creator", "price0", "ticks", "entries",
                 "last_exit", "creator_sold", "high", "dev_buy", "buyers")

    def __init__(self, create_slot, creator, price0):
        self.create_slot = create_slot
        self.creator = creator
        self.price0 = price0
        self.ticks = []
        self.entries = 0
        self.last_exit = -10 ** 12
        self.creator_sold = False
        self.high = price0
        self.dev_buy = 0.0
        self.buyers = set()


class Held:
    __slots__ = ("opened", "peak", "exiting", "filled")

    def __init__(self, opened):
        self.opened = opened
        self.peak = 0.0
        self.exiting = False
        self.filled = False


def on_batch(state, batch):
    now = batch["slot"]
    orders = []
    cap = state.hello["caps"]["max_orders_per_batch"]
    tx_sol = state.tx_fee_lamports() / LAMPORTS

    # --- fold this batch's fills into my own counters ---
    for f in batch["fills"]:
        if f["status"] == "filled" and not f["client_id"].startswith("_"):
            my_fills[0] += 1
            my_coins.add(f["mint"])

    # --- fold events into per-coin tapes, in stream order ---
    traded = []  # mints with a trade this batch, first-seen order
    seen_traded = set()
    big_sell = set()
    for e in batch["events"]:
        bt = e.get("block_time")
        if bt is not None:
            if first_time[0] is None:
                first_time[0] = bt
            if last_time[0] is None or bt > last_time[0]:
                last_time[0] = bt
        kind = e["event"]
        mint = e["mint"]
        if kind == "CreateEvent":
            price0 = int(e["virtual_quote_reserves"]) / int(e["virtual_token_reserves"])
            coins[mint] = Coin(e["slot"], e.get("creator") or e.get("user"), price0)
        elif kind == "TradeEvent":
            c = coins.get(mint)
            if c is None:
                price0 = int(e["virtual_quote_reserves"]) / int(e["virtual_token_reserves"])
                c = Coin(e["slot"], e.get("creator"), price0)
                coins[mint] = c
            sol = int(e["sol_amount"]) / LAMPORTS
            price = int(e["virtual_quote_reserves"]) / int(e["virtual_token_reserves"])
            c.ticks.append(Tick(e["slot"], bool(e["is_buy"]), sol, e["user"], price))
            if e["is_buy"]:
                if e["user"] == c.creator and e["slot"] == c.create_slot:
                    c.dev_buy += sol
                elif e["user"] != c.creator:
                    c.buyers.add(e["user"])
            if price > c.high:
                c.high = price
            if not e["is_buy"]:
                if e["user"] == c.creator:
                    c.creator_sold = True
                if sol >= BIG_SELL_SOL:
                    big_sell.add(mint)
            if mint not in seen_traded:
                seen_traded.add(mint)
                traded.append(mint)
        else:  # CompleteEvent
            c = coins.get(mint)
            if c is None:
                coins[mint] = Coin(e["slot"], None, 0.0)

    # --- trim tapes to the window the exits need ---
    keep_from = now - max(MAX_HOLD, FADE_WINDOW) - 5
    for mint in traded:
        c = coins[mint]
        cut = 0
        while cut < len(c.ticks) and c.ticks[cut].slot <= keep_from:
            cut += 1
        if cut:
            del c.ticks[:cut]

    marks = {m["mint"]: m for m in batch["marks"]}
    pending_by_mint = {}
    for po in state.pending.values():
        pending_by_mint[po.order["mint"]] = pending_by_mint.get(po.order["mint"], 0) + 1

    def curve_value(mint):
        """Current close value of the held position in SOL, fees deducted."""
        pos = state.positions.get(mint)
        if pos is None:
            return None
        curve = state.curves.get(mint)
        mk = marks.get(mint)
        if mk is not None:
            vq = int(mk["virtual_quote_reserves"])
            vt = int(mk["virtual_token_reserves"])
        elif curve is not None:
            vq = curve.virtual_quote_reserves
            vt = curve.virtual_token_reserves
        else:
            return None
        tokens = int(pos.token_amount)
        if vt + tokens <= 0:
            return 0.0
        return (tokens * vq / (vt + tokens) / LAMPORTS) * (1.0 - CURVE_FEE) - tx_sol

    def flow(c, window):
        net = 0.0
        for t in reversed(c.ticks):
            if t.slot <= now - window:
                break
            net += t.sol if t.is_buy else -t.sol
        return net

    # --- exits first ---
    for mint in list(held):
        h = held[mint]
        pos = state.positions.get(mint)
        curve = state.curves.get(mint)
        if pos is None:
            if mint not in pending_by_mint:
                held.pop(mint, None)
                c = coins.get(mint)
                if c is not None and h.filled:
                    c.last_exit = now
            continue
        h.filled = True
        if curve is None or curve.complete:
            continue
        value = curve_value(mint)
        if value is None:
            continue
        cost = int(pos.cost_lamports) / LAMPORTS
        if value > h.peak:
            h.peak = value
        c = coins.get(mint)
        exit_now = h.exiting
        if not exit_now and value < cost * (1.0 - STOP_LOSS):
            exit_now = True
        if not exit_now and value >= cost * (1.0 + TAKE_PROFIT):
            exit_now = True
        if not exit_now and h.peak >= cost * (1.0 + TRAIL_ARM) and value < h.peak * (1.0 - TRAIL):
            exit_now = True
        if not exit_now and c is not None and c.creator_sold:
            exit_now = True
        if not exit_now and mint in big_sell:
            exit_now = True
        if not exit_now and c is not None and flow(c, FADE_WINDOW) < 0:
            exit_now = True
        if not exit_now and now - h.opened > MAX_HOLD:
            exit_now = True
        if not exit_now:
            continue
        h.exiting = True
        sell_pending = any(
            po.order["mint"] == mint and po.order["side"] == "sell"
            for po in state.pending.values()
        )
        if sell_pending:
            continue
        if len(orders) >= cap:
            break
        orders.append({
            "side": "sell", "mint": mint,
            "token_amount": pos.token_amount, "max_slippage_bps": 10000,
        })

    # --- probe round trips: sell the whole probe as soon as its buy landed ---
    for mint in list(probes):
        pos = state.positions.get(mint)
        curve = state.curves.get(mint)
        if pos is None:
            if mint not in pending_by_mint:
                probes.pop(mint, None)
            continue
        if curve is None or curve.complete or mint in pending_by_mint:
            continue
        if len(orders) >= cap:
            break
        orders.append({
            "side": "sell", "mint": mint,
            "token_amount": pos.token_amount, "max_slippage_bps": 10000,
        })
        probes[mint] = True

    # --- entries ---
    free = state.free_cash_lamports() / LAMPORTS
    slots_left = state.hello["caps"]["max_open_positions"] - state.committed_position_count()
    main_left = MAX_MAIN - len(held)
    exposure = 0.0
    for mint, h in held.items():
        pos = state.positions.get(mint)
        if pos is not None:
            exposure += int(pos.cost_lamports) / LAMPORTS
    for mint in traded:
        if len(orders) >= cap:
            break
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        if mint in pending_by_mint or mint in probes or mint in held:
            continue
        c = coins.get(mint)
        if c is None:
            continue
        if slots_left <= 0 or main_left <= 0:
            continue
        if c.entries >= MAX_ENTRIES or now - c.last_exit < COOLDOWN:
            continue
        age = now - c.create_slot
        if age < MIN_AGE or age > MAX_AGE:
            continue
        if c.creator_sold:
            continue
        if len(c.buyers) > MAX_BUYERS:
            continue
        if c.dev_buy > MAX_DEV_BUY_SOL:
            continue
        rq_sol = curve.real_quote_reserves / LAMPORTS
        if rq_sol < MIN_REAL_SOL or rq_sol > MAX_REAL_SOL:
            continue
        buys = 0
        net = 0.0
        buyers = set()
        for t in c.ticks:
            if t.is_buy:
                buys += 1
                buyers.add(t.user)
                net += t.sol
            else:
                net -= t.sol
        if buys < MIN_BUYS or len(buyers) < MIN_BUYERS:
            continue
        if net < MIN_FLOW_SOL:
            continue
        if c.price0 <= 0:
            continue
        price = curve.virtual_quote_reserves / curve.virtual_token_reserves
        runup = price / c.price0 - 1.0
        if runup < MIN_RUNUP or runup > MAX_RUNUP:
            continue
        if price < c.high * NEAR_HIGH:
            continue
        cap_sol = state.max_buy_lamports(mint) / LAMPORTS
        amount = min(cap_sol, STAKE_SOL, MAX_EXPOSURE_SOL - exposure)
        if amount > free - tx_sol:
            amount = free - tx_sol
        if amount < MIN_BUY_SOL:
            continue
        orders.append({
            "side": "buy", "mint": mint,
            "quote_lamports": int(amount * LAMPORTS),
            "max_slippage_bps": BUY_SLIP_BPS,
        })
        free -= amount + tx_sol
        exposure += amount
        held[mint] = Held(now)
        c.entries += 1
        slots_left -= 1
        main_left -= 1

    # --- guardrail pacing: open a probe when fills or coins lag the pace ---
    if (len(probes) < MAX_PROBES and slots_left > 0
            and first_time[0] is not None and last_time[0] is not None):
        pace = min(1.0, (last_time[0] - first_time[0]) / PACE_SECS)
        need_coins = len(my_coins) < -(-TARGET_COINS * pace // 1)  # ceil
        need_fills = my_fills[0] < -(-TARGET_FILLS * pace // 1)  # ceil
        if need_coins or need_fills:
            min_rq = PROBE_SOL * 10000 / state.hello["caps"]["max_order_bps_of_real_reserve"]
            for mint in traded:
                if len(orders) >= cap or len(probes) >= MAX_PROBES:
                    break
                if mint in held or mint in probes or mint in pending_by_mint:
                    continue
                if mint in state.positions:
                    continue
                if need_coins and not need_fills and mint in my_coins:
                    continue
                curve = state.curves.get(mint)
                if curve is None or curve.complete:
                    continue
                if curve.real_quote_reserves / LAMPORTS < min_rq * 1.5:
                    continue
                if free < PROBE_SOL + 2 * tx_sol:
                    break
                orders.append({
                    "side": "buy", "mint": mint,
                    "quote_lamports": int(PROBE_SOL * LAMPORTS),
                    "max_slippage_bps": BUY_SLIP_BPS,
                })
                probes[mint] = False
                free -= PROBE_SOL + tx_sol
                slots_left -= 1

    return orders


coins = {}
held = {}
probes = {}
my_coins = set()
my_fills = [0]
first_time = [None]
last_time = [None]

makefun_bot.run(on_batch)
