"""Seed-and-Ladder Harvester for the pump.fun 6h paper replay.

The economics of this replay are tail-driven: most curves die, a few run
10x+ into completion. So sizing is inverted versus a normal momentum bot:

1. SEED small, early, and only into broad demand (many distinct buyers,
   net-positive recent flow, no creator dump, no single-wallet dominance).
   A seed that goes nowhere costs a few hundredths of a SOL.
2. LADDER up only on proof: every time a held curve's real reserves climb
   to a new milestone while price is above our entry, add another tranche
   sized by the (now larger) order cap. Winners therefore end up with far
   more capital than losers ever see.
3. HARVEST in slices as price multiplies (sell a fraction at 1.6x, 2.6x,
   4.2x, 7x of entry price), so a round-trip that later collapses has
   already banked its stake.
4. EXIT the remainder on a wide trailing stop from peak price, a reserve
   collapse, a hard stop on the seed, or a long time box. No tight stops:
   they amputate exactly the tail that pays for everything.

A guardrail sleeve seeds small probes if the distinct-coin pace falls
behind the 20-coin round-trip bar.

Deterministic: no clock, no randomness; candidates sort by (-score, mint).
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# --- seed gates -------------------------------------------------------------
SEED_MIN_REAL_SOL = 6.0
SEED_MAX_REAL_SOL = 32.0
SEED_MAX_AGE_SLOTS = 650
SEED_MIN_BUYERS = 24
SEED_MIN_RECENT_BUYERS = 12
SEED_MIN_RECENT_NET_SOL = 2.5
SEED_MAX_SELL_RATIO = 0.38
SEED_MAX_CONCENTRATION = 0.30
SEED_MIN_BUYER_SHARE = 0.58
SEED_MAX_CREATOR_SELL_SOL = 0.2
SEED_MIN_PEAK_KEEP = 0.75
RECENT_SLOTS = 600
SEED_MAX_SOL = 0.09           # the seed itself is deliberately small

# --- ladder / harvest / exit ------------------------------------------------
ADD_MILESTONE = 1.9          # real reserves must grow by this factor per add
ADD_MIN_PRICE_RATIO = 1.18    # only add while above entry price
ADD_MAX_SOL = 0.35
MAX_POSITION_SHARE = 0.18     # of equity, per coin
HARVEST_LEVELS = ((1.35, 0.35), (1.9, 0.35), (2.8, 0.40), (4.5, 0.45))
STOP_PRICE_RATIO = 0.90       # seed hard stop vs entry price
TRAIL_ARM_RATIO = 1.45
TRAIL_KEEP = 0.72             # exit remainder below peak price * this
RESERVE_COLLAPSE = 0.55       # real reserves vs peak while held
TIME_BOX_SLOTS = 1300
TIME_BOX_RATIO = 1.05
HARD_HOLD_SLOTS = 4500
BUY_SLIPPAGE_BPS = 1800
SELL_SLIPPAGE_BPS = 2500

# --- guardrail sleeve -------------------------------------------------------
GUARDRAIL_COINS = 22
PACE_SLOTS_PER_COIN = 2200
PROBE_STAKE_SOL = 0.03


class Coin:
    __slots__ = (
        "mint", "creator", "created_slot", "buyers", "sellers",
        "buy_vol", "sell_vol", "creator_sell", "peak_real", "recent",
    )

    def __init__(self, mint, creator, created_slot):
        self.mint = mint
        self.creator = creator
        self.created_slot = created_slot
        self.buyers = {}
        self.sellers = set()
        self.buy_vol = 0
        self.sell_vol = 0
        self.creator_sell = 0
        self.peak_real = 0
        self.recent = deque()


class Position:
    __slots__ = (
        "entry_slot", "entry_price", "peak_price", "last_add_real",
        "harvest_idx", "probe", "seed_real",
    )

    def __init__(self, entry_slot, entry_price, real, probe=False):
        self.entry_slot = entry_slot
        self.entry_price = entry_price
        self.peak_price = entry_price
        self.last_add_real = real
        self.harvest_idx = 0
        self.probe = probe
        self.seed_real = real


coins = {}
positions = {}
entered = set()
exited = set()
first_slot = None


def price_of(curve):
    if curve is None or curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def recent_flow(coin, slot):
    cutoff = slot - RECENT_SLOTS
    recent = coin.recent
    while recent and recent[0][0] < cutoff:
        recent.popleft()
    net = buy = sell = 0
    buyers = set()
    for _, signed, user in recent:
        net += signed
        if signed > 0:
            buy += signed
            buyers.add(user)
        else:
            sell -= signed
    return net, buy, sell, len(buyers)


def seed_score(state, coin, slot, loose=False):
    curve = state.curves.get(coin.mint)
    if curve is None or curve.complete:
        return None
    real_sol = curve.real_quote_reserves / SOL
    age = slot - coin.created_slot if coin.created_slot is not None else 10 ** 9
    if loose:
        if not (1.2 <= real_sol <= 30.0) or age > 3000:
            return None
        if len(coin.buyers) < 5:
            return None
    else:
        if not (SEED_MIN_REAL_SOL <= real_sol <= SEED_MAX_REAL_SOL):
            return None
        if age > SEED_MAX_AGE_SLOTS:
            return None
        if len(coin.buyers) < SEED_MIN_BUYERS:
            return None
        share = len(coin.buyers) / max(1, len(coin.buyers) + len(coin.sellers))
        if share < SEED_MIN_BUYER_SHARE:
            return None
        if coin.creator_sell > SEED_MAX_CREATOR_SELL_SOL * SOL:
            return None
        if coin.buy_vol > 0 and max(coin.buyers.values()) > SEED_MAX_CONCENTRATION * coin.buy_vol:
            return None
        if coin.peak_real > 0 and curve.real_quote_reserves < SEED_MIN_PEAK_KEEP * coin.peak_real:
            return None
    net, buy, sell, recent_buyers = recent_flow(coin, slot)
    if loose:
        if net < 0.3 * SOL or recent_buyers < 3:
            return None
    else:
        if net < SEED_MIN_RECENT_NET_SOL * SOL or recent_buyers < SEED_MIN_RECENT_BUYERS:
            return None
        if buy <= 0 or sell > SEED_MAX_SELL_RATIO * buy:
            return None
    # Breadth and flow intensity rank the seeds; reserve size alone does not.
    return (net / SOL) / max(1.0, real_sol) * 8.0 + recent_buyers * 0.15 + len(coin.buyers) * 0.03


def ingest(batch):
    touched = []
    for e in batch["events"]:
        mint = e["mint"]
        kind = e["event"]
        if kind == "CreateEvent":
            if mint not in coins:
                coins[mint] = Coin(mint, e.get("creator"), e["slot"])
            continue
        coin = coins.get(mint)
        if coin is None:
            coin = Coin(mint, e.get("creator"), None)
            coins[mint] = coin
        if kind != "TradeEvent":
            continue
        amount = int(e["sol_amount"])
        user = e["user"]
        real = int(e["real_quote_reserves"])
        if real > coin.peak_real:
            coin.peak_real = real
        if e["is_buy"]:
            coin.buyers[user] = coin.buyers.get(user, 0) + amount
            coin.buy_vol += amount
            coin.recent.append((e["slot"], amount, user))
        else:
            coin.sellers.add(user)
            coin.sell_vol += amount
            coin.recent.append((e["slot"], -amount, user))
            if user == coin.creator:
                coin.creator_sell += amount
        touched.append(mint)
    return touched


def pending_mints(state, side):
    return {p.order["mint"] for p in state.pending.values() if p.order["side"] == side}


def equity_lamports(state):
    total = state.cash
    for mint, holding in state.positions.items():
        total += int(holding.token_amount * price_of(state.curves.get(mint)))
    return max(total, 1)


def manage_orders(state, slot, budget):
    """Exits, harvest slices and ladder adds for held coins."""
    orders = []
    selling = pending_mints(state, "sell")
    buying = pending_mints(state, "buy")
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    equity = equity_lamports(state)
    for mint in sorted(positions):
        if len(orders) >= budget:
            break
        pos = positions[mint]
        holding = state.positions.get(mint)
        curve = state.curves.get(mint)
        if holding is None or curve is None or pos.entry_price <= 0:
            continue
        price = price_of(curve)
        if price > pos.peak_price:
            pos.peak_price = price
        ratio = price / pos.entry_price
        peak_ratio = pos.peak_price / pos.entry_price
        held = slot - pos.entry_slot
        coin = coins.get(mint)
        # Full exits first.
        reason = None
        if curve.complete:
            reason = "complete"
        elif ratio <= STOP_PRICE_RATIO and pos.harvest_idx == 0:
            reason = "seed-stop"
        elif peak_ratio >= TRAIL_ARM_RATIO and price <= pos.peak_price * TRAIL_KEEP:
            reason = "wide-trail"
        elif (coin is not None and coin.peak_real > 0
              and curve.real_quote_reserves < RESERVE_COLLAPSE * coin.peak_real
              and ratio < 1.4):
            reason = "reserve-collapse"
        elif held >= HARD_HOLD_SLOTS:
            reason = "hard-time"
        elif held >= TIME_BOX_SLOTS and ratio < TIME_BOX_RATIO and pos.harvest_idx == 0:
            reason = "time-box"
        elif pos.probe and held >= 900:
            reason = "probe-done"
        if reason and mint not in selling:
            orders.append({
                "side": "sell", "mint": mint,
                "token_amount": holding.token_amount,
                "max_slippage_bps": SELL_SLIPPAGE_BPS,
            })
            exited.add(mint)
            continue
        if mint in selling or mint in buying:
            continue
        # Harvest a slice at each price multiple.
        if pos.harvest_idx < len(HARVEST_LEVELS):
            level, frac = HARVEST_LEVELS[pos.harvest_idx]
            if ratio >= level:
                amount = int(holding.token_amount * frac)
                if amount > 0:
                    orders.append({
                        "side": "sell", "mint": mint, "token_amount": amount,
                        "max_slippage_bps": SELL_SLIPPAGE_BPS,
                    })
                    pos.harvest_idx += 1
                    continue
        # Ladder add on a reserve milestone while winning.
        if pos.probe:
            continue
        real = curve.real_quote_reserves
        if (ratio >= ADD_MIN_PRICE_RATIO
                and real >= pos.last_add_real * ADD_MILESTONE
                and holding.cost_lamports < MAX_POSITION_SHARE * equity):
            cap = state.max_buy_lamports(mint)
            amount = min(cap, int(ADD_MAX_SOL * SOL),
                         int(MAX_POSITION_SHARE * equity) - holding.cost_lamports)
            if amount >= int(0.02 * SOL) and free >= amount + tx:
                orders.append({
                    "side": "buy", "mint": mint, "quote_lamports": amount,
                    "max_slippage_bps": BUY_SLIPPAGE_BPS,
                })
                pos.last_add_real = real
                free -= amount + tx
    return orders


def seed_orders(state, slot, touched, budget, slots_open):
    orders = []
    if budget <= 0 or slots_open <= 0:
        return orders
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    elapsed = slot - first_slot if first_slot is not None else 0
    behind = (len(entered) < GUARDRAIL_COINS
              and len(entered) < elapsed // PACE_SLOTS_PER_COIN)
    candidates = []
    seen = set()
    pool = list(touched)
    if behind:
        pool.extend(sorted(coins))
    for mint in pool:
        if mint in seen or mint in entered or mint in exited or mint in positions:
            continue
        seen.add(mint)
        coin = coins.get(mint)
        if coin is None:
            continue
        score = seed_score(state, coin, slot, loose=False)
        probe = False
        if score is None and behind:
            score = seed_score(state, coin, slot, loose=True)
            probe = score is not None
        if score is not None:
            candidates.append((-score, mint, probe))
    candidates.sort()
    for _, mint, probe in candidates:
        if len(orders) >= budget or slots_open <= 0:
            break
        cap = state.max_buy_lamports(mint)
        limit = PROBE_STAKE_SOL if probe else SEED_MAX_SOL
        amount = min(cap, int(limit * SOL))
        if amount < int(0.011 * SOL) or free < amount + tx:
            continue
        curve = state.curves[mint]
        orders.append({
            "side": "buy", "mint": mint, "quote_lamports": amount,
            "max_slippage_bps": BUY_SLIPPAGE_BPS,
        })
        positions[mint] = Position(slot, price_of(curve),
                                   curve.real_quote_reserves, probe=probe)
        entered.add(mint)
        free -= amount + tx
        slots_open -= 1
    return orders


def on_batch(state, batch):
    global first_slot
    slot = batch["slot"]
    if first_slot is None:
        first_slot = slot
    touched = ingest(batch)
    inflight = {p.order["mint"] for p in state.pending.values()}
    for mint in list(positions):
        if mint not in state.positions and mint not in inflight:
            if slot - positions[mint].entry_slot > 30:
                del positions[mint]
    caps = state.hello["caps"]
    budget = caps["max_orders_per_batch"]
    orders = manage_orders(state, slot, budget)
    budget -= len(orders)
    slots_open = caps["max_open_positions"] - state.committed_position_count()
    orders.extend(seed_orders(state, slot, touched, budget, slots_open))
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
