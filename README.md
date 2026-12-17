# Base Arbitrage Arena: Starter Kit

Build a trading bot (with Cursor, Claude Code, or by hand) that finds price differences between DEX pools and closes them faster than the other participants. We trade **fun tokens with real gas** on **Base Mainnet**, on the real Uniswap V2, Aerodrome and Uniswap V3 contracts. A noise trader on the organizer's laptop keeps pushing prices around at random, and every push is an opportunity.



## What you get

- A personal env file (**`bot-NN.env`**) from the organizer, delivered privately: your bot wallet (address + private key), already registered in the arena and funded with **1,000 aUSDC** and **0.0004 ETH** for gas (= 120 aUSDC of gas budget). Save it as **`.env`** in this repo.
- This public repo: a setup check, a deliberately slow starter bot, a helper library, a base contract for your own on-chain bot, and `AGENTS.md`, the full context for your AI assistant. It contains **no private keys and no participant data**.

Your private key controls the wallet. Don't share it, don't commit `.env` (it is in `.gitignore`), and don't show it on screen. The organizer never puts keys into this repo: see [`KEY_DISTRIBUTION.md`](KEY_DISTRIBUTION.md) for how wallets are generated and handed out.

## Setup

1. **Install** [git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/) (Python package manager; it installs Python for you):
   - macOS / Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
   - Windows: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
2. **Get a free Alchemy key** (email or GitHub login, no credit card): on [alchemy.com](https://www.alchemy.com/) create an app for **Base Mainnet** and copy its **WebSocket URL** (`wss://base-mainnet.g.alchemy.com/v2/...`). Everyone needs their own key: the free tier allows ~11 calls per second, and a buggy loop should only slow down you.
3. **Clone this repo** and save the `bot-NN.env` file you received privately from the organizer in the repo folder as **`.env`** (exact name `.env`, not `bot-NN.env`). Paste your WebSocket URL into `ALCHEMY_WSS_URL`.
4. **Run the setup check:**
   ```bash
   uv run check_setup.py
   ```
   It checks your `.env`, HTTP + WebSocket connection, registration, ETH and aUSDC balances, all 7 pools, and a test quote. Before the start, "arena is PAUSED" is expected.
5. **Set the one-time token approvals** (lets the swap routers move your tokens; costs a little gas, works while paused):
   ```bash
   uv run check_setup.py --approve
   ```
6. *(Optional, for your own contract)* Install [Foundry](https://getfoundry.sh/introduction/installation/): `curl -L https://foundry.paradigm.xyz | bash && foundryup`.

Before round 1, run `git pull` to get the final `arena-config.json` (all addresses), then run the check again.

## Run the starter bot

```bash
uv run bot.py
```

It compares pool 1 (Uniswap V2) with pool 2 (Aerodrome), and when the price difference pays more than the gas, it buys aWETH on the cheaper pool and sells it on the other. It works, but it is **deliberately bad**: it looks every 2 seconds (~10 blocks late), always trades 20 aUSDC, needs two transactions, and only knows two pools. On a typical price push it finds a spread but skips it because 20 aUSDC does not earn the gas back. Each upgrade below beats it:

1. **WebSockets:** react to `Sync`/`Swap` events instead of polling.
2. **Optimal size:** compute the best trade size from the reserves (x·y=k) instead of a fixed 20 aUSDC.
3. **Triangles:** routes through aDEGEN and aWBTC (pools 3–6, round 2).
4. **Uniswap V3:** pool 7 has only 0.05 % fee, so smaller spreads become profitable (round 3).
5. **Own contract + priority fee:** all legs in one atomic transaction (inherit `contracts/ArenaBot.sol`), and bid priority fees for an earlier spot in the block.

Open the folder in Cursor or Claude Code and ask for one upgrade at a time. `AGENTS.md` (read automatically by Cursor/Codex, and by Claude Code via `CLAUDE.md`) gives the AI all addresses, ABIs, formulas and rules.

## Rounds

The organizer unlocks the pools live:

| Round | New pools | Idea |
| :--- | :--- | :--- |
| 1 | 1 Uniswap V2 aUSDC/aWETH, 2 Aerodrome aUSDC/aWETH | buy cheap on one, sell expensive on the other |
| 2 | 3 aUSDC/aDEGEN, 4 aWETH/aDEGEN, 5 aUSDC/aWBTC, 6 aWETH/aWBTC | triangle routes |
| 3 | 7 Uniswap V3 aUSDC/aWETH (0.05 % fee) | profitable from a 0.35 % spread instead of 0.6 % |

The noise trader picks the pool, direction, size and timing at random. Between rounds the arena may be paused: then every swap reverts.

## Pools

| # | Pool | DEX | Address |
| :--- | :--- | :--- | :--- |
| 1 | aUSDC/aWETH | Uniswap V2 | `0x38AC1DB56f3329DAba6Cf4143f9B229a3d60AE2E` |
| 2 | aUSDC/aWETH | Aerodrome | `0xA7d5E1CD52C65E847c5D62dcB1C55828555EFf34` |
| 3 | aUSDC/aDEGEN | Uniswap V2 | `0xaC7E9bfb7b76Ed9509b925C836E3958C5a8089D2` |
| 4 | aWETH/aDEGEN | Aerodrome | `0x12Df94466143841574aA31F4412477Be75d055C9` |
| 5 | aUSDC/aWBTC | Uniswap V2 | `0x1843BdB3Bb382a809C512BD0e2F3dF16fBcbd97F` |
| 6 | aWETH/aWBTC | Aerodrome | `0x51Dd80b9770098f46C972dC98938faC5a5D70D5a` |
| 7 | aUSDC/aWETH 0.05 % | Uniswap V3 | `0x68B51aDd2c3ad918121cc930e567b931873D9412` |

`arena-config.json` is the source of truth (includes tokens, factories, routers and ABIs); `git pull` before round 1 in case it changed.

## Scoring

```
Net score = (aUSDC at the end − 1,000) − (ETH spent on gas × 300,000)
```

- Only **aUSDC** counts: in your wallet plus in your own claimed contracts. aWETH, aWBTC, aDEGEN are worth **0** at the end, so always trade back to aUSDC.
- Gas is real: 1 ETH = 300,000 aUSDC, i.e. 1 cent of real gas costs 1 aUSDC of score. Reverted transactions, approvals and contract deployments count too. Topping up ETH yourself does not help: all ETH that comes in is counted.
- Rule violations (see below) are subtracted from your score and flagged on the leaderboard.

## Rules

Allowed:
- Swaps on the 7 arena pools (via the routers or directly on the pools).
- Flash swaps (Uniswap V2 / Aerodrome) and Uniswap V3 `flash()`.
- Your own bot contracts that inherit `contracts/ArenaBot.sol`.
- Any language, any tool, any AI.

Forbidden:
- Providing liquidity (LP, JIT), `skim()`, `sweepToken()`, or taking tokens out of routers that aren't yours.
- Sending tokens to a pool without swapping in the same transaction (donations, `sync()` tricks).
- Leaving tokens on a router between transactions.
- Deploying new pools or tokens.
- Using another participant's wallet or key.

Blocked on-chain anyway: trading from unregistered wallets, sending tokens to other participants or to contracts you did not claim, and trading while the arena is paused.

## Files

| File | What it is |
| :--- | :--- |
| `check_setup.py` | Setup check (`--approve` for approvals) |
| `bot.py` | Naive starter bot |
| `arena.py` | Helpers: connect, quote, swap, send, balances, error decoding |
| `arena-config.json` | All addresses, decimals, pools and ABIs (published by the organizer) |
| `abis.json` | ABIs only |
| `contracts/ArenaBot.sol` | Base contract for your own on-chain bot |
| `AGENTS.md` | Full technical context for AI assistants (and for you) |
| `KEY_DISTRIBUTION.md` | How the organizer generates wallets and hands out private keys privately |
| `.env.example` | Template of the `.env` you receive |

## Troubleshooting

| Symptom | Fix |
| :--- | :--- |
| `BOT_PRIVATE_KEY missing` | The file must be named `.env` and sit in the repo folder. |
| `ALCHEMY_WSS_URL still has the placeholder` | Paste your own Alchemy Base Mainnet WebSocket URL. |
| `arena-config.json not found` / registry mismatch | `git pull`. |
| `arena is PAUSED` / `ArenaPaused` / `TF` | Trading has not started or is paused between rounds. Wait. |
| `UnauthorizedOrUnclaimedAddress` | You tried to send tokens to an address that isn't yours or a pool/router. |
| HTTP 429 / slow responses | You exceed the Alchemy free tier: poll less, use WebSocket events. |
| Out of ETH | Tell the organizer. Top-ups are possible but count against your score. |
