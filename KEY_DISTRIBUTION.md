# Private key distribution

This repository is public. It contains **no private keys, no `.env` files and no participant list**. Every participant gets their own bot wallet and one matching `.env` file from the organizer through a private 1:1 channel.

## What each participant receives

One file named `bot-NN.env` (for example `bot-07.env`), containing:

```dotenv
PARTICIPANT_ID=7
BOT_LABEL=Bot-07
BOT_ADDRESS=0x...
BOT_PRIVATE_KEY=0x...
ARENA_REGISTRY=0x...
CHAIN_ID=8453

# Filled in by the participant with their own free Alchemy key:
ALCHEMY_WSS_URL=wss://base-mainnet.g.alchemy.com/v2/YOUR_KEY
ALCHEMY_HTTP_URL=
```

`BOT_PRIVATE_KEY` is the only secret. It is valid only for this workshop wallet and must never appear in this repo, in chat messages, screenshots or screen shares.

Participant steps:

1. Save the received file as `.env` in the root of this repository (exact name, not `bot-07.env`).
2. Add your own Alchemy Base Mainnet WebSocket URL as `ALCHEMY_WSS_URL`.
3. Run `uv run check_setup.py`. The check confirms that `BOT_ADDRESS` is registered under `PARTICIPANT_ID`.
4. Keep `.env` out of git: it is listed in `.gitignore`.

If you did not receive a file, or your key was exposed, contact the organizer. Do not use someone else's key or fund the wallet yourself.

## Organizer workflow

Wallet generation and funding live in the **separate organizer workspace**, not in this repository. Never commit the organizer `.env`, `wallets/`, or `participants.json` anywhere.

### 1. Generate and fund wallets

In the organizer workspace (with `.env` containing the admin key and the deployed `deployments/base-mainnet.json`):

```bash
cd organizer
npm install
npm run provision -- --count 25 --eth 0.0004 --usdc 1000
```

`provision-wallets.ts` generates fresh random keys locally, registers every wallet in `ArenaRegistry`, funds each with `1,000 aUSDC` and `0.0004 ETH`, verifies all balances via one `Multicall3` call, and writes:

- `organizer/wallets/participants.json` — full list including private keys, mode `0600`
- `organizer/wallets/env/bot-01.env` … `bot-NN.env` — ready-to-send per-participant configs, mode `0600`

Both paths are gitignored. Never commit them, never copy `participants.json` into the public starter-kit repo.

Before distributing, confirm nothing staged contains a secret:

```bash
git status --short
git ls-files organizer/wallets
```

The second command must print nothing. Keys are generated with viem's `generatePrivateKey()` on the organizer machine; no key is ever sent to a third-party service.

### 2. Hand each file to exactly one participant

1. Match the participant name to `PARTICIPANT_ID` / `BOT_LABEL` in `bot-NN.env` (or `participants.json`).
2. Send **only that participant's file** over a private 1:1 channel: encrypted email, a 1Password/age-protected share, or a direct Signal message with disappearing messages.
3. Do not put keys in the public repo, a public gist, a shared drive with open access, a group chat, or the workshop slide deck.
4. Ask the participant to confirm `BOT_ADDRESS` and `PARTICIPANT_ID`, then delete the copy from chat history after they saved it locally.
5. Keep the organizer's `organizer/wallets/` directory local and backed up securely until the workshop ends.

For a larger group, encrypt each `bot-NN.env` to the participant's own public key (for example with `age -r <recipient-public-key> -o bot-07.env.age bot-07.env`) and send only the encrypted file. Only the participant with the matching private key can decrypt it; the organizer can still verify the recipient by the public key.

### 3. If a key leaks or is lost

Use the organizer admin CLI to rotate that participant's wallet on-chain:

```bash
cd organizer
npm run admin -- rotate-key --bot 7
```

This revokes the old wallet in `ArenaRegistry`, creates a new one, moves `aUSDC`, registers the new address and funds start gas. Distribute the newly written `wallets/env/bot-07.env` privately again. The old `.env` becomes useless.

## Public repo hygiene

Before pushing changes to this public repository:

```bash
# .env must be ignored, never tracked
git ls-files | grep -E '(^|/)\.env($|\.)'   # only .env.example and *.env.example may appear
git check-ignore -v .env                     # should match .gitignore

# no real key assignments in tracked files (skip the zero placeholder in .env.example)
git grep -nE '^[A-Z_]*PRIVATE_KEY=0x[0-9a-fA-F]{64}' -- ':!.env.example'
```

The last command must return no matches. `arena-config.json` (addresses, pools, ABIs) is public and safe to commit; it must never contain private keys.
