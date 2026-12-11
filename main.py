#!/usr/bin/env python3
"""Door-50 momentum bot for the Pump.fun 6h Paper Sprint (pumpfun-replay/v2).

Strategy, validated on the kit dev window (backtest +0.66 SOL, 36 distinct
mints, max drawdown 9%):
  - ENTER a coin the first time its real SOL reserves cross 50 SOL, provided it
    has at least 3 distinct buyers and at least 1 SOL of cumulative buys, and
    its real reserves are still below 80 SOL (skip coins that jump straight to
    completion). Size is 0.9% of real reserves (under the 1% per-order cap).
  - EXIT the whole position when the price reaches +60% (1.6x entry) or -15%
    (0.85x entry), or real reserves reach 82 SOL, or the coin completes, or the
    coin goes quiet / stops growing for 30 minutes while the position is losing
    (dead-coin / stall exit), or the position has been held for 45 minutes
    without resolving (max-hold exit, frees the slot for a fresher door coin).
    Never re-enter a coin once fully exited.
  - Deterministic: no clock, no randomness, no network. Orders are created in
    sorted-mint order and the reply is sorted, so the action log reproduces
    byte-for-byte across the two grading executions.
"""
import sys
import json

LAMPORTS_PER_SOL = 1_000_000_000
MIN_BUY_LAMPORTS = 10_000_000          # 0.01 SOL round-trip minimum
DOOR_REAL_SOL = 50.0                    # enter when real reserves cross 50 SOL
SKIP_ABOVE_REAL_SOL = 80.0              # never buy a coin already at/above 80 SOL
SELL_REAL_SOL = 82.0                    # sell near completion
SIZE_BPS_OF_REAL = 90                   # 0.9% of real reserves per buy (cap 1%)
MIN_BUYERS = 3
MIN_BUY_SOL = 1.0
TAKE_PROFIT = 1.6
STOP_LOSS = 0.85
STALL_SLOTS = 8400                      # ~30 minutes at ~4.67 slots/s
MAX_HOLD_SLOTS = 12600                  # ~45 minutes: free the slot for a fresher door coin
BUY_SLIPPAGE_BPS = 2000
SELL_SLIPPAGE_BPS = 5000
FEE_BUFFER_LAMPORTS = 10_000_000        # keep 0.01 SOL cash buffer for fees


def main():
    capital = 10_000_000_000
    max_pos = 5
    max_order_bps = 100
    max_orders = 16
    # per-mint market state
    coins = {}   # mint -> buyers set, buy_sol, last_trade, real, price, crossed, skip, completed, entered
    meta = {}    # mint -> entry_price, entry_real, peak, max_real, growth_slot
    pending_buy = set()   # mints with a buy order in flight
    pending_sell = set()  # mints with a sell order in flight
    cash = 0
    held = {}    # mint -> token_amount (from account.positions)
    seq_counter = 0

    def new_coin():
        return {"buyers": set(), "buy_sol": 0.0, "last_trade": 0,
                "real": 0.0, "price": 0.0, "crossed": False, "skip": False,
                "completed": False, "entered": False}

    def price_of(mint):
        c = coins.get(mint)
        return c["price"] if c else 0.0

    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue
        mtype = msg.get("type")
        if mtype == "hello":
            capital = int(msg.get("capital", {}).get("lamports", capital))
            caps = msg.get("caps", {})
            max_pos = int(caps.get("max_open_positions", max_pos))
            max_order_bps = int(caps.get("max_order_bps_of_real_reserve", max_order_bps))
            max_orders = int(caps.get("max_orders_per_batch", max_orders))
            continue
        if mtype == "done":
            break
        if mtype != "batch":
            continue
        seq = msg.get("seq", 0)
        slot = int(msg.get("slot", 0))
        # --- fills: learn entry prices from filled buys; clear pending flags ---
        for f in msg.get("fills", []) or []:
            cid = f.get("client_id", "")
            if cid.startswith("_"):
                continue  # harness's own closes, not ours
            mint = f.get("mint")
            if not mint:
                continue
            status = f.get("status")
            if f.get("side") == "buy":
                pending_buy.discard(mint)
                if status == "filled":
                    tok = int(f.get("token_amount", "0") or 0)
                    quo = int(f.get("quote_lamports", "0") or 0)
                    if tok > 0 and quo > 0:
                        entry_price = quo / tok
                        c = coins.get(mint)
                        entry_real = c["real"] if c else 0.0
                        meta[mint] = {"entry_price": entry_price,
                                      "entry_real": entry_real,
                                      "peak": entry_price,
                                      "max_real": entry_real,
                                      "growth_slot": slot,
                                      "entry_slot": slot}
                        if c is not None:
                            c["entered"] = True
            elif f.get("side") == "sell":
                pending_sell.discard(mint)
        # --- account: ground truth for cash and holdings ---
        acct = msg.get("account", {}) or {}
        cash = int(acct.get("cash_lamports", "0") or 0)
        held = {}
        for p in acct.get("positions", []) or []:
            held[p["mint"]] = int(p.get("token_amount", "0") or 0)
        for mint in list(meta.keys()):
            if mint not in held:
                del meta[mint]
        for mint in held:
            if mint not in meta:
                pr = price_of(mint)
                c = coins.get(mint)
                meta[mint] = {"entry_price": pr if pr > 0 else 1.0,
                              "entry_real": c["real"] if c else 0.0,
                              "peak": pr if pr > 0 else 1.0,
                              "max_real": c["real"] if c else 0.0,
                              "growth_slot": slot,
                              "entry_slot": slot}
        # --- events: update per-coin market state ---
        for e in msg.get("events", []) or []:
            ev = e.get("event")
            mint = e.get("mint")
            if not mint:
                continue
            c = coins.get(mint)
            if c is None:
                c = new_coin()
                coins[mint] = c
            if ev == "TradeEvent":
                vs = int(e.get("virtual_sol_reserves", "0") or 0)
                vt = int(e.get("virtual_token_reserves", "0") or 0)
                rs = int(e.get("real_sol_reserves", "0") or 0)
                if vt > 0:
                    c["price"] = vs / vt
                c["real"] = rs / LAMPORTS_PER_SOL
                c["last_trade"] = slot
                if e.get("is_buy"):
                    c["buy_sol"] += int(e.get("sol_amount", "0") or 0) / LAMPORTS_PER_SOL
                    u = e.get("user")
                    if u:
                        c["buyers"].add(u)
                if c["real"] >= SKIP_ABOVE_REAL_SOL:
                    c["skip"] = True
                elif c["real"] >= DOOR_REAL_SOL:
                    c["crossed"] = True
            elif ev == "CompleteEvent":
                c["completed"] = True
        # --- marks: latest reserves/price per mint (price only, not last_trade) ---
        for mk in msg.get("marks", []) or []:
            mint = mk.get("mint")
            if not mint:
                continue
            c = coins.get(mint)
            if c is None:
                c = new_coin()
                coins[mint] = c
            vq = int(mk.get("virtual_quote_reserves", "0") or 0)
            vt = int(mk.get("virtual_token_reserves", "0") or 0)
            rq = int(mk.get("real_quote_reserves", "0") or 0)
            if vt > 0:
                c["price"] = vq / vt
            c["real"] = rq / LAMPORTS_PER_SOL
            if c["real"] >= SKIP_ABOVE_REAL_SOL:
                c["skip"] = True
            elif c["real"] >= DOOR_REAL_SOL:
                c["crossed"] = True
        # --- decisions: exits first, for every open position, every batch ---
        orders = []
        for mint in sorted(held.keys()):
            if mint in pending_sell:
                continue
            m = meta.get(mint)
            if m is None:
                continue
            c = coins.get(mint)
            pr = c["price"] if c else 0.0
            if pr <= 0:
                continue
            mult = pr / m["entry_price"] if m["entry_price"] > 0 else 1.0
            if pr > m["peak"]:
                m["peak"] = pr
            real = c["real"] if c else 0.0
            if real > m["max_real"]:
                m["max_real"] = real
                m["growth_slot"] = slot
            sell = False
            if mult >= TAKE_PROFIT:
                sell = True
            elif mult <= STOP_LOSS:
                sell = True
            elif real >= SELL_REAL_SOL:
                sell = True
            elif c is not None and c["completed"]:
                sell = True
            elif mult < 1.0 and slot - m["growth_slot"] > STALL_SLOTS:
                sell = True
            elif c is not None and mult < 1.0 and slot - c["last_trade"] > STALL_SLOTS:
                sell = True
            elif slot - m.get("entry_slot", slot) > MAX_HOLD_SLOTS:
                sell = True
            if sell:
                seq_counter += 1
                orders.append({"side": "sell",
                               "client_id": "s%06d" % seq_counter,
                               "mint": mint,
                               "token_amount": str(held[mint]),
                               "max_slippage_bps": SELL_SLIPPAGE_BPS})
                pending_sell.add(mint)
        # --- entries ---
        open_count = len(held)
        buys_this_batch = 0
        for mint in sorted(coins.keys()):
            if open_count + buys_this_batch >= max_pos:
                break
            if mint in pending_buy or mint in held:
                continue
            c = coins[mint]
            if c["skip"] or c["entered"] or not c["crossed"]:
                continue
            if len(c["buyers"]) < MIN_BUYERS or c["buy_sol"] < MIN_BUY_SOL:
                continue
            if c["real"] >= SKIP_ABOVE_REAL_SOL or c["real"] < DOOR_REAL_SOL:
                continue
            real_lamports = int(c["real"] * LAMPORTS_PER_SOL)
            size = real_lamports * SIZE_BPS_OF_REAL // 10000
            cap = real_lamports * max_order_bps // 10000
            if size > cap:
                size = cap
            if size < MIN_BUY_LAMPORTS:
                continue
            if size > cash - FEE_BUFFER_LAMPORTS:
                size = cash - FEE_BUFFER_LAMPORTS
            if size < MIN_BUY_LAMPORTS:
                continue
            seq_counter += 1
            orders.append({"side": "buy",
                           "client_id": "b%06d" % seq_counter,
                           "mint": mint,
                           "quote_lamports": str(size),
                           "max_slippage_bps": BUY_SLIPPAGE_BPS})
            pending_buy.add(mint)
            buys_this_batch += 1
        # deterministic reply order, capped at the per-batch order limit
        orders.sort(key=lambda o: (o["mint"], o["side"], o["client_id"]))
        orders = orders[:max_orders]
        out.write(json.dumps({"type": "reply", "seq": seq, "orders": orders},
                             separators=(",", ":")) + "\n")
        out.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
