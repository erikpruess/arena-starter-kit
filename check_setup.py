"""Pre-workshop check: run it at home and again before round 1.

    uv run check_setup.py             # read-only checks
    uv run check_setup.py --approve   # also sets the one-time router approvals (costs a little gas)

Exit code 0 = ready, 1 = something needs fixing.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

from dotenv import load_dotenv
from eth_account import Account
from web3 import AsyncWeb3, Web3, WebSocketProvider
from web3.exceptions import ContractLogicError

from arena import AUSDC_PER_ETH, KIT_DIR, Arena, explain_error, http_url_from_env, is_placeholder, load_config

failures = 0


def ok(msg: str) -> None:
    print(f"  [ OK ] {msg}")


def warn(msg: str) -> None:
    print(f"  [WARN] {msg}")


def fail(msg: str) -> None:
    global failures
    failures += 1
    print(f"  [FAIL] {msg}")


async def check_websocket(url: str, expected_chain_id: int) -> None:
    """Connect over WebSocket and wait for one new block header."""
    async with AsyncWeb3(WebSocketProvider(url)) as w3:
        chain_id = await w3.eth.chain_id
        if chain_id != expected_chain_id:
            fail(f"WebSocket is on chain {chain_id}, expected {expected_chain_id} (Base Mainnet)")
            return
        await w3.eth.subscribe("newHeads")
        async for msg in w3.socket.process_subscriptions():
            ok(f"WebSocket works, new block {int(msg['result']['number'])}")
            return


def main() -> int:
    parser = argparse.ArgumentParser(description="Check your Arena setup")
    parser.add_argument("--approve", action="store_true", help="set missing max approvals for all 4 tokens on the 3 swap routers")
    args = parser.parse_args()

    print("1) .env")
    load_dotenv(KIT_DIR / ".env")
    key = os.getenv("BOT_PRIVATE_KEY", "").strip()
    if not key:
        fail("BOT_PRIVATE_KEY missing. Save the .env you got from the organizer as `.env` in this folder.")
        return 1
    try:
        me = Account.from_key(key).address
    except Exception:
        fail("BOT_PRIVATE_KEY is not a valid private key")
        return 1
    if os.getenv("BOT_ADDRESS") and Web3.to_checksum_address(os.environ["BOT_ADDRESS"]) != me:
        fail(f"BOT_ADDRESS {os.environ['BOT_ADDRESS']} does not belong to BOT_PRIVATE_KEY ({me})")
    else:
        ok(f"wallet {me} ({os.getenv('BOT_LABEL', 'bot')})")
    wss = os.getenv("ALCHEMY_WSS_URL", "").strip()
    if is_placeholder(wss):
        fail("ALCHEMY_WSS_URL still has the placeholder. Create a free Alchemy app for Base Mainnet and paste its wss:// URL.")
        return 1
    ok("ALCHEMY_WSS_URL set")

    print("2) arena-config.json")
    try:
        cfg = load_config()
    except FileNotFoundError as exc:
        fail(str(exc))
        return 1
    env_registry = os.getenv("ARENA_REGISTRY")
    if env_registry and env_registry.lower() != cfg["registry"].lower():
        fail(f".env ARENA_REGISTRY {env_registry} != arena-config.json {cfg['registry']}: `git pull` or ask the organizer")
    else:
        ok(f"registry {cfg['registry']}, {len(cfg['pools'])} pools")

    print("3) HTTP RPC")
    arena = Arena.connect()
    try:
        chain_id = arena.w3.eth.chain_id
    except Exception as exc:
        fail(f"cannot reach {http_url_from_env()}: {exc}")
        return 1
    if chain_id != int(cfg["chainId"]):
        fail(f"RPC is on chain {chain_id}, expected {cfg['chainId']} (Base Mainnet)")
        return 1
    ok(f"chain {chain_id}, block {arena.w3.eth.block_number}")

    print("4) WebSocket RPC")
    try:
        asyncio.run(asyncio.wait_for(check_websocket(wss, chain_id), timeout=15))
    except Exception as exc:
        fail(f"WebSocket failed: {type(exc).__name__}: {exc}")

    print("5) Registration & balances")
    pid = arena.registry.functions.participantId(me).call()
    if pid == 0:
        fail("this wallet is not registered in the arena. Wrong .env?")
    else:
        ok(f"registered as participant #{pid}")
    active = arena.arena_active()
    ok("arena is ACTIVE: trading is open") if active else warn("arena is PAUSED: trading starts when the organizer opens round 1")
    eth = arena.eth_balance()
    if eth == 0:
        fail("0 ETH: you cannot pay gas. Tell the organizer.")
    else:
        ok(f"{eth / 1e18:.6f} ETH for gas (= {eth / 1e18 * AUSDC_PER_ETH:.1f} aUSDC of score if you burn it all)")
    for symbol in arena.tokens:
        bal = arena.balance(symbol)
        if symbol == "aUSDC" or bal:
            ok(f"{arena.from_raw(symbol, bal):,.6f} {symbol}")
    for claimed in arena.registry.functions.getClaimedContracts(pid).call() if pid else []:
        ok(f"claimed contract {claimed}: {arena.from_raw('aUSDC', arena.balance('aUSDC', claimed)):,.2f} aUSDC")

    print("6) Pools")
    for pool in arena.pools.values():
        try:
            base, quote, price = arena.pool_price(pool.id)
            ok(f"pool {pool.id} {pool.name:<26} 1 {base} = {price:,.6g} {quote}  (fee {pool.fee_bps / 100:.2f} %, round {pool.round_unlocked})")
        except Exception as exc:
            fail(f"pool {pool.id} {pool.name}: {exc}")

    print("7) Simulation with `from` (QuoterV2 on pool 7)")
    amount = arena.to_raw("aUSDC", 1)
    try:
        out = arena.quote(7, "aUSDC", amount)
        ok(f"1 aUSDC -> {arena.from_raw('aWETH', out):.8f} aWETH (simulated as your wallet)")
    except ContractLogicError as exc:
        msg = explain_error(exc)
        if not active:
            # While paused every real swap reverts. Through Uniswap V3 the reason shows up as "TF".
            ok("simulation as your wallet reverts while the arena is paused, as expected")
            t = arena.tokens
            no_from = arena.quoter.functions.quoteExactInputSingle((t["aUSDC"].address, t["aWETH"].address, amount, arena.pools[7].v3_fee, 0)).call()[0]
            warn(f"the same quote WITHOUT `from` 'succeeds' ({arena.from_raw('aWETH', no_from):.8f} aWETH): always simulate with from = your wallet")
        else:
            fail(f"quote failed: {msg}")

    print("8) Router approvals")
    missing = arena.missing_approvals()
    if not missing:
        ok("all 4 tokens approved for UniswapV2Router02, Aerodrome Router and SwapRouter02")
    elif args.approve:
        print(f"  sending {len(missing)} approval transactions ...")
        try:
            arena.approve_all(missing)
            ok("approvals set")
        except Exception as exc:
            fail(f"approve failed: {explain_error(exc)}")
    else:
        warn(f"{len(missing)} token/router approvals missing. Run `uv run check_setup.py --approve` once (bot.py also sets the ones it needs).")

    print()
    if failures:
        print(f"{failures} problem(s) found. Fix them and run the check again.")
        return 1
    print("Ready. Start the starter bot with: uv run bot.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
