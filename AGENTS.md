# AGENTS.md: context for AI coding assistants

You are helping a workshop participant build an arbitrage bot for the **Base Arbitrage Arena**: a one-hour live competition on **Base Mainnet** (chain id `8453`, 200 ms blocks) with arena-only tokens on the real, unmodified Uniswap V2, Aerodrome and Uniswap V3 contracts. Read this file completely before writing code. The participant is usually a beginner: prefer small, working steps and explain what you change.

## Files in this repo

| File | Purpose |
| :--- | :--- |
| `arena-config.json` | **Single source of truth**: chain id, registry, tokens (address, decimals, anchor price), routers, factories, the 7 pools, and all ABIs under `abis`. Published by the organizer after deployment. Never hardcode arena addresses. |
| `abis.json` | The same ABIs as `arena-config.json["abis"]`. |
| `arena.py` | Helper library (web3.py v7): `Arena.connect()`, `quote()`, `swap_fn()`, `send()`, `pool_price()`, `balance()`, `missing_approvals()`, `approve_all()`, `explain_error()`, `gas_cost_ausdc()`. Reuse it. |
| `bot.py` | Deliberately naive starter bot (pool 1 vs. pool 2, 2 s HTTP polling, fixed 20 aUSDC). |
| `check_setup.py` | Setup check; `--approve` sets the router approvals. |
| `contracts/ArenaBot.sol` | Base contract for the participant's own on-chain bot. It claims the contract in the registry. |
| `.env` | `BOT_PRIVATE_KEY`, `BOT_ADDRESS`, `PARTICIPANT_ID`, `ARENA_REGISTRY`, `CHAIN_ID`, `ALCHEMY_WSS_URL` (and optional `ALCHEMY_HTTP_URL`). **Never print, log, or commit the private key.** |

Run Python with `uv run <file>.py`. Dependencies live in `pyproject.toml` (`web3` v7, `python-dotenv`). web3.py v7 uses snake_case: `build_transaction`, `raw_transaction`, `get_transaction_count`, `wait_for_transaction_receipt`.

## Rules (breaking them costs score or is blocked on-chain)

Enforced **on-chain** by `ArenaRegistry`, which every arena token calls on every transfer:
- Only registered participant wallets may trade (checked via `tx.origin`). Every transaction must be signed by the participant's own bot wallet.
- Tokens may only move between: your wallet, contracts **you** claimed (via `ArenaBot`), and shared DEX infrastructure (the 7 pools, Aerodrome `PoolFees`, the routers, `QuoterV2`, `Permit2`). Sending tokens to another participant, an unclaimed contract or `Multicall3` reverts.
- While the arena is paused (`registry.arenaActive() == false`), every participant swap reverts. Approvals still work.

Enforced by the **leaderboard** (per-transaction balance audit; violations are subtracted and flagged):
- Allowed: swaps on the 7 arena pools, Uniswap V2 / Aerodrome flash swaps, Uniswap V3 `flash()`, your own bot contracts that inherit `ArenaBot`.
- Forbidden: providing liquidity (`addLiquidity`, `mint` on the V3 position manager, JIT), `skim()`, `sweepToken()` or pulling other people's tokens out of routers, donating tokens to a pool (with or without `sync()`), leaving tokens on a router between transactions, deploying new pools or tokens.

## Scoring

```
net score = (aUSDC in wallet + aUSDC in your claimed contracts - 1,000 - invalid excess)
            - (ETH spent on gas x 300,000)
```
- Only **aUSDC** counts. aWETH, aWBTC, aDEGEN are worth 0 at the end: always finish a trade back in aUSDC.
- 1 ETH of gas = 300,000 aUSDC, i.e. 1 cent of real gas = 1 aUSDC. Start budget: 0.0004 ETH = 120 aUSDC. Reverted transactions still burn gas. Setup transactions (approvals, contract deployment) count too.
- ETH spent = start ETH + organizer top-ups + ETH from anywhere else - current ETH. Extra ETH does not help.
- A trade is only worth sending if `expected profit > gas cost`. Estimate gas cost as `gas_units x w3.eth.gas_price / 1e18 x 300_000` aUSDC. On Base, typical values are a Uniswap V2 swap ~130k gas, a Uniswap V3 swap ~145k, and an Aerodrome swap ~230k (arena tokens add ~17k gas for the first transfer check).

## Always set `from` when simulating

`ArenaRegistry` lets **every** transfer pass when `tx.origin == 0x0`. This is what an `eth_call` without `from` uses, so quotes keep working for read-only tools. Consequence: a simulation without `from` "succeeds" even when the arena is paused or the recipient is forbidden, and the real transaction then reverts on-chain and costs gas.

- Python: `contract.functions.x(...).call({"from": arena.me})`. `arena.quote()` already does this.
- `build_transaction({"from": ...})` estimates gas with `from` and raises `ContractLogicError` before sending if the call would revert (free).

## Reverts you will see

| Error | Meaning |
| :--- | :--- |
| `ArenaPaused()` (`0xcf8b1865`) | Trading is paused. Wait for the organizer. |
| `NotParticipant()` (`0xe438f8ce`) | `tx.origin` is not a registered wallet (wrong key in `.env`, or simulating with a foreign `from`). |
| `UnauthorizedOrUnclaimedAddress()` (`0x07521cd5`) | A token would go to/from an address that is not yours and not shared infra. |
| `AlreadyBound()` (`0x682a9065`) | `claim()` on an already claimed address. |
| `TF` / `STF` / `TransferHelper: ...` | Uniswap's TransferHelper hides the arena error above. Usually paused or a forbidden recipient. |
| `UniswapV2Router: INSUFFICIENT_OUTPUT_AMOUNT`, `Too little received` (V3), `InsufficientOutputAmount()` (`0x42301c23`, Aerodrome) | Your `amountOutMin` was not met: someone was faster. |

`arena.explain_error(exc)` decodes these.

## Chain facts

- Base Mainnet, chain id 8453, a block every 200 ms. Inside a block, transactions are ordered by **priority fee** (`maxPriorityFeePerGas`). The first profitable arb takes the spread and later ones revert or earn less.
- From Europe via Alchemy WebSocket, a reaction realistically lands **2–5 blocks** after the price move.
- Gas: base fee is around 0.005–0.01 gwei. Base also charges a small L1 data fee per transaction (receipt field `l1Fee`).

## Tokens

| Symbol | Decimals | Anchor price |
| :--- | :--- | :--- |
| `aUSDC` | 6 | 1 (score unit) |
| `aWETH` | 18 | 3,000 aUSDC |
| `aWBTC` | 8 | 95,000 aUSDC |
| `aDEGEN` | 18 | 0.02 aUSDC |

Always convert with the token's own decimals (`arena.to_raw(symbol, amount)` / `arena.from_raw(symbol, raw)`).

## Pools

All V2/Aerodrome pools start with about 50,000 aUSDC of value per side. Pool 7 is concentrated liquidity (one position, about ±25 % around the anchor price) and is effectively about 8× deeper than a V2 pool. A random noise trader (organizer) pushes one pool at a time: random pool, direction, size and timing. Pools are unlocked round by round.

| ID | DEX | Pair | Fee | Round | Typical route |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | Uniswap V2 | aUSDC / aWETH | 0.30 % | 1 | pool 1 vs. pool 2 |
| 2 | Aerodrome volatile | aUSDC / aWETH | 0.30 % | 1 | pool 1 vs. pool 2 |
| 3 | Uniswap V2 | aUSDC / aDEGEN | 0.30 % | 2 | triangle aUSDC→aWETH→aDEGEN→aUSDC (pools 1/2, 4, 3) |
| 4 | Aerodrome volatile | aWETH / aDEGEN | 0.30 % | 2 | triangle |
| 5 | Uniswap V2 | aUSDC / aWBTC | 0.30 % | 2 | triangle aUSDC→aWETH→aWBTC→aUSDC (pools 1/2, 6, 5) |
| 6 | Aerodrome volatile | aWETH / aWBTC | 0.30 % | 2 | triangle |
| 7 | Uniswap V3 | aUSDC / aWETH | 0.05 % | 3 | vs. pool 1 or 2: break-even spread 0.35 % instead of 0.60 % |

Pool addresses, `token0`/`token1` (sorted by address, so **not** always aUSDC first), `dex`, `feeBps`, `v3Fee`, `roundUnlocked` are in `arena-config.json["pools"]`.

## Routers (Base Mainnet)

| Contract | Address | Notes |
| :--- | :--- | :--- |
| UniswapV2Router02 | `0x4752ba5DBc23f44D87826276BF6Fd6b1C372aD24` | `swapExactTokensForTokens(amountIn, amountOutMin, path, to, deadline)`, `getAmountsOut(amountIn, path)` |
| Aerodrome Router | `0xcF77a3Ba9A5CA399B7c97c74d54e5b1Beb874E43` | Same function names, but `path` is `Route[]` with `Route = (address from, address to, bool stable, address factory)`. Use `stable = false` and `factory = arena-config.json["factories"]["aerodromePoolFactory"]` (`0x420DD381b31aEf6683db6B902084cB0FFECe40Da`). |
| SwapRouter02 (Uniswap V3) | `0x2626664c2603336E57B271c5C0b26F421741e481` | `exactInputSingle((tokenIn, tokenOut, fee, recipient, amountIn, amountOutMinimum, sqrtPriceLimitX96))`: **7 fields, no `deadline`** (differs from the old V3 router). `fee = 500`. |
| QuoterV2 | `0x3d4e44Eb1374240CE5F1B871ab261CD16335B76a` | `quoteExactInputSingle((tokenIn, tokenOut, amountIn, fee, sqrtPriceLimitX96))`. Call it with `from`. It simulates a swap, which is expensive in CU. |
| Multicall3 | `0xcA11bde05977b3631167028862bE2a173976CA11` | Read-only batching (`aggregate3`). It is not shared infra, so tokens can never pass through it. |

Approve each router once with `2**256 - 1` (`check_setup.py --approve` does this for all 4 tokens × 3 routers). Never approve per trade: every approval is a transaction that costs gas.

## RPC budget: Alchemy free tier

Every participant has their own free Alchemy key: **300 compute units per second**. An `eth_call` costs about 26 CU, so you get roughly **11 calls per second**. Polling QuoterV2 for every pool in every block (5 blocks/s) exceeds that, gets rate-limited (HTTP 429), and makes the bot slow.

Do this instead:
1. Subscribe to pool events over WebSocket (`eth_subscribe` `logs`). The events carry the new state, so there are 0 extra calls:
   - Uniswap V2 `Sync(uint112 reserve0, uint112 reserve1)`, topic0 `0x1c411e9a96e071241c2f21f7726b17ae89e3cab4c78be50e062b03a9fffbbad1`
   - Aerodrome `Sync(uint256 reserve0, uint256 reserve1)`, topic0 `0xcf2aa50876cdfbb541206f89af0ee78d44a2abf8d328e37fa4917f982149848a` (**different** topic than V2)
   - Uniswap V3 `Swap(address indexed sender, address indexed recipient, int256 amount0, int256 amount1, uint160 sqrtPriceX96, uint128 liquidity, int24 tick)`, topic0 `0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67`
   - For reference: V2 `Swap(address,uint256,uint256,uint256,uint256,address)` `0xd78ad95f…`; Aerodrome `Swap(address indexed sender, address indexed to, uint256 amount0In, uint256 amount1In, uint256 amount0Out, uint256 amount1Out)` `0xb3e27736…`, a different parameter order than V2.
2. Read the initial state once at startup (`getReserves()`, `slot0()`, `liquidity()`), then keep it updated from events.
3. Compute quotes locally (math below) and use on-chain quotes only to double-check.

Tested snippet (web3.py v7):

```python
import asyncio, os
from eth_abi import decode
from web3 import AsyncWeb3, WebSocketProvider
from arena import Arena

SYNC_V2 = "0x1c411e9a96e071241c2f21f7726b17ae89e3cab4c78be50e062b03a9fffbbad1"
SYNC_AERO = "0xcf2aa50876cdfbb541206f89af0ee78d44a2abf8d328e37fa4917f982149848a"
SWAP_V3 = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"

async def main():
    arena = Arena.connect()  # loads .env, used for addresses + sending
    by_addr = {p.address.lower(): p for p in arena.pools.values()}
    async with AsyncWeb3(WebSocketProvider(os.environ["ALCHEMY_WSS_URL"])) as w3:
        await w3.eth.subscribe("logs", {"address": [p.address for p in arena.pools.values()],
                                        "topics": [[SYNC_V2, SYNC_AERO, SWAP_V3]]})
        async for msg in w3.socket.process_subscriptions():
            log = msg["result"]
            pool = by_addr[log["address"].lower()]
            if pool.dex == "uniswap-v3":
                _, _, sqrt_price_x96, liquidity, tick = decode(
                    ["int256", "int256", "uint160", "uint128", "int24"], bytes(log["data"]))
            else:
                reserve0, reserve1 = decode(["uint256", "uint256"], bytes(log["data"]))
            # update local state, look for an arb, send ...

asyncio.run(main())
```

The `arena.send()` helper is synchronous. Inside an async loop, call it via `await asyncio.to_thread(arena.send, fn)`, or use `AsyncWeb3` for sending as well.

## Math

**Uniswap V2 (fee 0.30 %)**, exact integer formula of the pair:
```
amountInWithFee = amountIn * 997
amountOut = amountInWithFee * reserveOut // (reserveIn * 1000 + amountInWithFee)
```
**Aerodrome volatile (fee 30 bps)**: `amountIn -= amountIn * 30 // 10000`, then `amountOut = amountIn * reserveOut // (reserveIn + amountIn)`. The exact on-chain value comes from `pool.getAmountOut(amountIn, tokenIn)`.

**Optimal size for two x·y=k pools** (buy on A, sell on B; the fee factor is `g = 0.997`): with `A` reserves `(a_usdc, a_weth)` and `B` reserves `(b_weth, b_usdc)`, the profit-maximizing aUSDC input is
```
x* = (sqrt(g*g * a_usdc * a_weth * b_weth * b_usdc) - a_usdc * b_weth) / (g * b_weth + g*g * a_weth)
```
Only trade if `x* > 0` and `profit(x*) > gas cost`. Rule of thumb from the setup: for a spread `d` between two 50k pools, profit ≈ `50,000 * (d - 0.006)^2 / 8` aUSDC (2 % → ~1.2, 5 % → ~12, 8 % → ~34). Below 0.6 % (2 × 0.30 % fees) there is nothing.

**Uniswap V3 pool 7**: only one liquidity position exists, so inside its range `liquidity` is constant and the pool behaves like an x·y=k pool with virtual reserves
```
P = (sqrtPriceX96 / 2**96) ** 2              # token1 per token0 in raw units
virtual_reserve0 = L / sqrt(P)
virtual_reserve1 = L * sqrt(P)
```
with fee 0.05 % (`g = 0.9995`). This stays exact as long as the price stays in the range (the organizer keeps prices within about ±20 %).

**Triangles**: chain the single-pool formulas, e.g. aUSDC→aWETH (pool 1 or 2) → aDEGEN (pool 4) → aUSDC (pool 3). The route goes through 3 fees (~0.9 %).

## Two transactions vs. one atomic contract

`bot.py` buys in one transaction and sells in a second one. Between the two, other bots can move the price, so the second leg may fail or lose money. An own contract does all legs in one transaction and can revert if the result is not profitable. Then you only pay gas.

### Own contract with `ArenaBot.sol`

```solidity
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;
import {ArenaBot, IERC20} from "./ArenaBot.sol";

contract MyBot is ArenaBot {
    constructor(address registry) ArenaBot(registry) {}

    function arb(/* route, amountIn, minProfit */) external onlyOwner {
        // 1. swap(s) via routers or pools, recipient = address(this)
        // 2. require(IERC20(aUSDC).balanceOf(address(this)) >= before + minProfit, "no profit");
    }
}
```

- The constructor calls `registry.claim()`. Only then may arena tokens touch the contract. Deploy it **directly from the bot wallet** (not through a factory).
- Deploy with Foundry (`foundry.toml` is in the repo root). `--constructor-args` must come **last**. Deployment costs gas (score).
  ```bash
  set -a; source .env; set +a
  forge create contracts/MyBot.sol:MyBot --rpc-url "${ALCHEMY_WSS_URL/wss:/https:}" \
    --private-key "$BOT_PRIVATE_KEY" --broadcast --constructor-args "$ARENA_REGISTRY"
  ```
- Fund it: transfer aUSDC from the wallet to the contract (allowed: both are yours), or pull it with `transferFrom` after an approval. aUSDC on the contract counts for the score. `withdraw(token, type(uint256).max)` sends it back.
- The contract must approve routers itself (`approveToken(token, router, type(uint256).max)` once).
- Only the owner wallet may call it (`onlyOwner`). Every call must still come from the bot wallet (`tx.origin`).
- Flash swaps (no own capital needed):
  - Uniswap V2: `pair.swap(amount0Out, amount1Out, address(this), data)` with non-empty `data` calls `uniswapV2Call(address sender, uint amount0, uint amount1, bytes data)`. Pay back `amountIn` incl. 0.3 % fee before returning.
  - Aerodrome: `pool.swap(amount0Out, amount1Out, address(this), data)` with non-empty `data` calls `hook(address sender, uint amount0, uint amount1, bytes data)`.
  - Uniswap V3: `pool.swap(recipient, zeroForOne, amountSpecified, sqrtPriceLimitX96, data)` calls `uniswapV3SwapCallback(int256 amount0Delta, int256 amount1Delta, bytes data)`. Pay the positive delta to the pool. `sqrtPriceLimitX96` must be `MIN_SQRT_RATIO + 1` (zeroForOne) or `MAX_SQRT_RATIO - 1`. `flash()` → `uniswapV3FlashCallback(uint256 fee0, uint256 fee1, bytes data)`.
  - In every callback, `require(msg.sender == <known arena pool>)` and `sender == address(this)`. Otherwise anyone can call it.
- Direct `pair.swap` without the router: send the input to the pair first and call `swap` **in the same transaction**. Tokens sent to a pool without a swap in the same transaction count as a forbidden donation.

## Priority fee bidding

`arena.send(fn, maxPriorityFeePerGas=tip_wei, maxFeePerGas=base_fee * 2 + tip_wei)` overrides web3's default tip. A higher tip puts you earlier in the block, but the tip × gas used is subtracted from your score. Bid only a fraction of the expected profit. Reverted transactions pay the full tip.

## Upgrade path (suggested order)

1. WebSocket events instead of 2 s HTTP polling (biggest win).
2. Optimal trade size from the reserves instead of a fixed 20 aUSDC.
3. Triangle routes via aDEGEN / aWBTC (round 2).
4. Uniswap V3 pool 7 (round 3; 0.05 % fee).
5. Own atomic contract (`ArenaBot`) + priority fee bidding.

## Coding guidelines for the assistant

- Read addresses, decimals and ABIs from `arena-config.json`; reuse `arena.py`.
- Every swap needs `amountOutMin` / `amountOutMinimum` from your own quote minus a small slippage. Never use 0 in production code.
- Keep the bot loop alive on errors (log them, continue). Don't spam transactions: one in flight at a time unless you manage nonces.
- Before sending, check `profit > gas cost`. Log gross, gas and net per trade.
- Never print the private key. Never commit `.env`.
