"""Starter bot: deliberately naive two-pool arbitrage (pool 1 Uniswap V2 vs. pool 2 Aerodrome).

    uv run bot.py

What it does, and why it loses races (each point is an upgrade for you):
  - Polls over HTTP every 2 s (~10 blocks late on Base).      -> Upgrade 1: listen to Sync/Swap logs via WebSocket.
  - Always trades a fixed 20 aUSDC.                          -> Upgrade 2: compute the optimal size from x*y=k.
  - Only knows pools 1 and 2.                                 -> Upgrade 3: triangles via aDEGEN / aWBTC (pools 3-6).
  - Ignores Uniswap V3 (pool 7, 0.05 % fee).                  -> Upgrade 4: add pool 7 (QuoterV2 or local V3 math).
  - Two separate transactions, buy then sell, default priority
    fee. If the sell leg reverts it holds aWETH and sells later. -> Upgrade 5: one atomic contract (ArenaBot.sol) + fee bidding.
"""

from __future__ import annotations

import time

from web3.exceptions import ContractLogicError, TimeExhausted

from arena import AUSDC_PER_ETH, Arena, TxReverted, explain_error

TRADE_SIZE_AUSDC = 20.0  # fixed input per arbitrage
POLL_SECONDS = 2.0
SLIPPAGE = 0.005  # accept 0.5 % less than quoted, otherwise the swap reverts
GAS_PER_ARB = 360_000  # Uniswap V2 swap ~130k + Aerodrome swap ~230k gas
BUY_POOL, SELL_POOL = 1, 2  # both aUSDC/aWETH


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def sell_leftover_weth(arena: Arena) -> None:
    """If a previous sell leg failed we hold aWETH; only aUSDC counts for the score, so sell it."""
    weth = arena.balance("aWETH")
    if weth < arena.to_raw("aWETH", 0.000001):
        return
    best_pool = max((BUY_POOL, SELL_POOL), key=lambda p: arena.quote(p, "aWETH", weth))
    out = arena.quote(best_pool, "aWETH", weth)
    log(f"selling leftover {arena.from_raw('aWETH', weth):.6f} aWETH on pool {best_pool}")
    arena.send(arena.swap_fn(best_pool, "aWETH", weth, int(out * (1 - SLIPPAGE))))


def find_opportunity(arena: Arena, size: int) -> tuple[int, int, int, int]:
    """Best of: buy aWETH on pool A, sell it on pool B. Returns (buy, sell, weth_out, usdc_back)."""
    best = None
    for buy, sell in ((BUY_POOL, SELL_POOL), (SELL_POOL, BUY_POOL)):
        weth_out = arena.quote(buy, "aUSDC", size)
        usdc_back = arena.quote(sell, "aWETH", weth_out)
        if best is None or usdc_back > best[3]:
            best = (buy, sell, weth_out, usdc_back)
    return best


def trade(arena: Arena, size: int, buy: int, sell: int, weth_quote: int) -> None:
    usdc_before = arena.balance("aUSDC")
    weth_before = arena.balance("aWETH")

    r1 = arena.send(arena.swap_fn(buy, "aUSDC", size, int(weth_quote * (1 - SLIPPAGE))))
    weth_got = arena.balance("aWETH") - weth_before

    usdc_quote = arena.quote(sell, "aWETH", weth_got)
    r2 = arena.send(arena.swap_fn(sell, "aWETH", weth_got, int(usdc_quote * (1 - SLIPPAGE))))

    gross = arena.from_raw("aUSDC", arena.balance("aUSDC") - usdc_before)
    gas = arena.gas_cost_ausdc(r1) + arena.gas_cost_ausdc(r2)
    log(f"done: gross {gross:+.4f} aUSDC, gas {gas:.4f} aUSDC, net {gross - gas:+.4f} (blocks {r1['blockNumber']}->{r2['blockNumber']})")


def main() -> None:
    arena = Arena.connect()
    pid = arena.registry.functions.participantId(arena.me).call()
    if pid == 0:
        raise SystemExit("This wallet is not registered. Run `uv run check_setup.py` first.")
    log(f"bot for participant #{pid} {arena.me}")

    routers = [arena.router_for(arena.pools[BUY_POOL]), arena.router_for(arena.pools[SELL_POOL])]
    needed = arena.missing_approvals(["aUSDC", "aWETH"], routers)
    if needed:
        log(f"setting {len(needed)} one-time approvals")
        arena.approve_all(needed)

    size = arena.to_raw("aUSDC", TRADE_SIZE_AUSDC)
    was_paused = None
    last_skip_log = 0.0
    while True:
        try:
            if not arena.arena_active():
                if was_paused is not True:
                    log("arena paused, waiting for the organizer to start ...")
                was_paused = True
                time.sleep(POLL_SECONDS)
                continue
            if was_paused:
                log("arena is open")
            was_paused = False

            sell_leftover_weth(arena)
            buy, sell, weth_out, usdc_back = find_opportunity(arena, size)
            gross = arena.from_raw("aUSDC", usdc_back - size)
            gas = arena.w3.eth.gas_price * GAS_PER_ARB / 1e18 * AUSDC_PER_ETH
            if gross > gas:
                log(f"buy aWETH on pool {buy}, sell on pool {sell}: quoted gross {gross:+.4f}, est. gas {gas:.4f} aUSDC")
                trade(arena, size, buy, sell, weth_out)
            elif gross > 0 and time.time() - last_skip_log > 10:
                log(f"skip: spread worth {gross:+.4f} aUSDC < est. gas {gas:.4f} aUSDC")
                last_skip_log = time.time()
        except (ContractLogicError, TxReverted) as exc:
            log(f"reverted: {explain_error(exc)}")
        except TimeExhausted:
            log("transaction not mined within 60 s")
        except Exception as exc:  # keep running through RPC hiccups
            log(f"error: {type(exc).__name__}: {exc}")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
