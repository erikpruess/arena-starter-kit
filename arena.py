"""Shared helpers for the Arena starter kit (web3.py v7).

Everything here reads `arena-config.json` (addresses + ABIs) and your `.env`
(wallet + RPC). Import it from your own scripts:

    from arena import Arena
    arena = Arena.connect()
    out = arena.quote(1, "aUSDC", arena.to_raw("aUSDC", 20))
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from eth_account import Account
from eth_account.signers.local import LocalAccount
from web3 import Web3
from web3.contract import Contract
from web3.contract.contract import ContractFunction
from web3.types import TxReceipt

KIT_DIR = Path(__file__).resolve().parent
MAX_UINT256 = 2**256 - 1

# Scoring: gas you burn is subtracted at 1 ETH = 300,000 aUSDC (1 cent of real gas = 1 aUSDC).
AUSDC_PER_ETH = 300_000

PLACEHOLDER_MARKERS = ("DEIN_EIGENER_KEY", "YOUR_KEY", "YOUR_API_KEY")

# Custom errors of ArenaRegistry. They bubble up through ArenaToken transfers.
ARENA_ERRORS = {
    "ArenaPaused()": "The arena is paused: the organizer has not started (or has paused) trading.",
    "NotParticipant()": "tx.origin is not a registered participant wallet.",
    "UnauthorizedOrUnclaimedAddress()": (
        "A token would move to/from an address that is neither shared DEX infra nor yours "
        "(another participant, an unclaimed contract, Multicall3, ...)."
    ),
    "AlreadyBound()": "This address is already claimed or is shared infrastructure.",
}
ERROR_SELECTORS = {Web3.to_hex(Web3.keccak(text=sig)[:4]): (sig, text) for sig, text in ARENA_ERRORS.items()}

# Uniswap's TransferHelper swallows the token's revert data and reverts with its own short string.
MASKED_TRANSFER_ERRORS = ("reverted: TF", "reverted: STF", "TransferHelper", "TRANSFER_FAILED", "TRANSFER_FROM_FAILED")


def explain_error(exc: BaseException) -> str:
    """Turn a web3 revert into a readable one-liner (decodes ArenaRegistry errors)."""
    data = getattr(exc, "data", None)
    raw = data if isinstance(data, str) else ""
    haystack = f"{raw} {exc}"
    for selector, (sig, text) in ERROR_SELECTORS.items():
        if selector[2:] in haystack.lower():
            return f"{sig}: {text}"
    if any(marker in haystack for marker in MASKED_TRANSFER_ERRORS):
        return (
            "token transfer blocked (Uniswap hides the reason): usually ArenaPaused, or a recipient "
            f"that is neither you, your claimed contract nor shared DEX infra. Raw: {exc}"
        )
    return str(exc)


class TxReverted(RuntimeError):
    """Mined but reverted (status 0): you paid the gas. Typical cause: another bot was faster."""

    def __init__(self, tx_hash: str, receipt: TxReceipt):
        super().__init__(f"transaction mined but reverted (gas paid): {tx_hash}")
        self.tx_hash = tx_hash
        self.receipt = receipt


def is_placeholder(url: str | None) -> bool:
    return not url or any(marker in url for marker in PLACEHOLDER_MARKERS)


def http_url_from_env() -> str:
    """ALCHEMY_HTTP_URL if set, otherwise derived from ALCHEMY_WSS_URL (same key)."""
    http = os.getenv("ALCHEMY_HTTP_URL", "").strip()
    if http and not is_placeholder(http):
        return http
    wss = os.getenv("ALCHEMY_WSS_URL", "").strip()
    if wss.startswith("wss://"):
        return "https://" + wss[len("wss://") :]
    if wss.startswith("ws://"):
        return "http://" + wss[len("ws://") :]
    return http or wss


def load_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    cfg_path = Path(path or os.getenv("ARENA_CONFIG") or KIT_DIR / "arena-config.json")
    if not cfg_path.exists():
        raise FileNotFoundError(
            f"{cfg_path} not found. It is published by the organizer after deployment: run `git pull`."
        )
    return json.loads(cfg_path.read_text())


@dataclass(frozen=True)
class Token:
    symbol: str
    address: str
    decimals: int
    anchor_price_usdc: float
    contract: Contract


@dataclass(frozen=True)
class Pool:
    id: int
    name: str
    dex: str  # "uniswap-v2" | "aerodrome-volatile" | "uniswap-v3"
    address: str
    token0: str  # symbol
    token1: str  # symbol
    fee_bps: int
    v3_fee: int  # Uniswap V3 fee in pips (500 = 0.05 %), 0 for V2/Aerodrome
    stable: bool
    round_unlocked: int
    contract: Contract

    def other(self, symbol: str) -> str:
        if symbol == self.token0:
            return self.token1
        if symbol == self.token1:
            return self.token0
        raise ValueError(f"{symbol} is not in pool {self.id} ({self.name})")


class Arena:
    """Connected view of the arena: web3, your account, tokens, pools, routers."""

    def __init__(self, w3: Web3, account: LocalAccount, cfg: dict[str, Any]):
        self.w3 = w3
        self.account = account
        self.me: str = account.address
        self.cfg = cfg
        abis = cfg["abis"]
        self.abis = abis

        self.registry = w3.eth.contract(address=Web3.to_checksum_address(cfg["registry"]), abi=abis["ArenaRegistry"])

        self.tokens: dict[str, Token] = {}
        self._symbol_by_address: dict[str, str] = {}
        for symbol, t in cfg["tokens"].items():
            addr = Web3.to_checksum_address(t["address"])
            self.tokens[symbol] = Token(
                symbol=symbol,
                address=addr,
                decimals=int(t["decimals"]),
                anchor_price_usdc=float(t["anchorPriceUsdc"]),
                contract=w3.eth.contract(address=addr, abi=abis["ArenaToken"]),
            )
            self._symbol_by_address[addr.lower()] = symbol

        routers = {k: Web3.to_checksum_address(v) for k, v in cfg["routers"].items()}
        self.routers = routers
        self.aerodrome_factory = Web3.to_checksum_address(cfg["factories"]["aerodromePoolFactory"])
        self.v2_router = w3.eth.contract(address=routers["uniswapV2Router02"], abi=abis["UniswapV2Router02"])
        self.aero_router = w3.eth.contract(address=routers["aerodromeRouter"], abi=abis["AerodromeRouter"])
        self.v3_router = w3.eth.contract(address=routers["swapRouter02"], abi=abis["SwapRouter02"])
        self.quoter = w3.eth.contract(address=routers["quoterV2"], abi=abis["QuoterV2"])

        pool_abi = {"uniswap-v2": "UniswapV2Pair", "aerodrome-volatile": "AerodromePool", "uniswap-v3": "UniswapV3Pool"}
        self.pools: dict[int, Pool] = {}
        for p in cfg["pools"]:
            addr = Web3.to_checksum_address(p["address"])
            self.pools[int(p["id"])] = Pool(
                id=int(p["id"]),
                name=p["name"],
                dex=p["dex"],
                address=addr,
                token0=self.symbol_of(p["token0"]),
                token1=self.symbol_of(p["token1"]),
                fee_bps=int(p["feeBps"]),
                v3_fee=int(p.get("v3Fee", 0)),
                stable=bool(p.get("stable", False)),
                round_unlocked=int(p["roundUnlocked"]),
                contract=w3.eth.contract(address=addr, abi=abis[pool_abi[p["dex"]]]),
            )

    # ------------------------------------------------------------------ setup

    @classmethod
    def connect(cls, config_path: str | None = None) -> "Arena":
        load_dotenv(KIT_DIR / ".env")
        key = os.getenv("BOT_PRIVATE_KEY", "").strip()
        if not key:
            raise RuntimeError("BOT_PRIVATE_KEY missing: copy the .env you got from the organizer into this folder.")
        url = http_url_from_env()
        if is_placeholder(url):
            raise RuntimeError("Put your own Alchemy Base Mainnet URL into ALCHEMY_WSS_URL in .env.")
        w3 = Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": 20}))
        return cls(w3, Account.from_key(key), load_config(config_path))

    # ------------------------------------------------------------- utilities

    def symbol_of(self, address: str) -> str:
        return self._symbol_by_address[address.lower()]

    def to_raw(self, symbol: str, amount: float) -> int:
        return int(round(amount * 10 ** self.tokens[symbol].decimals))

    def from_raw(self, symbol: str, raw: int) -> float:
        return raw / 10 ** self.tokens[symbol].decimals

    def balance(self, symbol: str, who: str | None = None) -> int:
        return self.tokens[symbol].contract.functions.balanceOf(who or self.me).call()

    def eth_balance(self, who: str | None = None) -> int:
        return self.w3.eth.get_balance(who or self.me)

    def arena_active(self) -> bool:
        return self.registry.functions.arenaActive().call()

    def router_for(self, pool: Pool) -> str:
        return {
            "uniswap-v2": self.routers["uniswapV2Router02"],
            "aerodrome-volatile": self.routers["aerodromeRouter"],
            "uniswap-v3": self.routers["swapRouter02"],
        }[pool.dex]

    # ---------------------------------------------------------------- quotes

    def quote(self, pool_id: int, token_in: str, amount_in: int) -> int:
        """Exact output of swapping `amount_in` (raw units) of `token_in` on one pool.

        Each call is one eth_call (~26 CU on Alchemy). Always simulated with
        `from = your wallet`; see AGENTS.md ("Always set from").
        """
        pool = self.pools[pool_id]
        t_in = self.tokens[token_in].address
        t_out = self.tokens[pool.other(token_in)].address
        tx = {"from": self.me}
        if pool.dex == "uniswap-v2":
            return self.v2_router.functions.getAmountsOut(amount_in, [t_in, t_out]).call(tx)[-1]
        if pool.dex == "aerodrome-volatile":
            route = [(t_in, t_out, pool.stable, self.aerodrome_factory)]
            return self.aero_router.functions.getAmountsOut(amount_in, route).call(tx)[-1]
        if pool.dex == "uniswap-v3":
            params = (t_in, t_out, amount_in, pool.v3_fee, 0)
            return self.quoter.functions.quoteExactInputSingle(params).call(tx)[0]
        raise ValueError(pool.dex)

    def pool_price(self, pool_id: int) -> tuple[str, str, float]:
        """(base, quote, price): 1 `base` = price `quote`, from on-chain reserves / slot0."""
        pool = self.pools[pool_id]
        d0 = self.tokens[pool.token0].decimals
        d1 = self.tokens[pool.token1].decimals
        if pool.dex == "uniswap-v3":
            sqrt_price_x96 = pool.contract.functions.slot0().call()[0]
            p1_in_0 = 1 / ((sqrt_price_x96 / 2**96) ** 2 * 10 ** (d0 - d1))  # token0 per token1
        else:
            r0, r1, _ = pool.contract.functions.getReserves().call()
            p1_in_0 = (r0 / 10**d0) / (r1 / 10**d1)
        # aUSDC is the quote currency when the pool has it; otherwise quote in the cheaper token.
        anchor = {s: t.anchor_price_usdc for s, t in self.tokens.items()}
        if pool.token0 == "aUSDC" or (pool.token1 != "aUSDC" and anchor[pool.token0] < anchor[pool.token1]):
            return pool.token1, pool.token0, p1_in_0
        return pool.token0, pool.token1, 1 / p1_in_0

    # ----------------------------------------------------------------- swaps

    def swap_fn(self, pool_id: int, token_in: str, amount_in: int, min_out: int) -> ContractFunction:
        """Router call that swaps on exactly one pool and sends the output to your wallet."""
        pool = self.pools[pool_id]
        t_in = self.tokens[token_in].address
        t_out = self.tokens[pool.other(token_in)].address
        deadline = MAX_UINT256
        if pool.dex == "uniswap-v2":
            return self.v2_router.functions.swapExactTokensForTokens(amount_in, min_out, [t_in, t_out], self.me, deadline)
        if pool.dex == "aerodrome-volatile":
            route = [(t_in, t_out, pool.stable, self.aerodrome_factory)]
            return self.aero_router.functions.swapExactTokensForTokens(amount_in, min_out, route, self.me, deadline)
        if pool.dex == "uniswap-v3":
            # Base SwapRouter02: ExactInputSingleParams has NO deadline field (7 fields).
            params = (t_in, t_out, pool.v3_fee, self.me, amount_in, min_out, 0)
            return self.v3_router.functions.exactInputSingle(params)
        raise ValueError(pool.dex)

    def send(self, fn: ContractFunction, wait: bool = True, **tx: Any) -> TxReceipt | str:
        """Sign and send a contract call from your wallet.

        `build_transaction` simulates first (gas estimation) and raises
        ContractLogicError if the call would revert, so you pay nothing for it.
        Pass e.g. `maxPriorityFeePerGas=...` to bid for an earlier position in the block.
        Returns the receipt (wait=True) or the tx hash.
        """
        params: dict[str, Any] = {"from": self.me, "nonce": self.w3.eth.get_transaction_count(self.me, "pending")}
        params.update(tx)
        built = fn.build_transaction(params)
        signed = self.account.sign_transaction(built)
        tx_hash = self.w3.eth.send_raw_transaction(signed.raw_transaction)
        if not wait:
            return Web3.to_hex(tx_hash)
        receipt = self.w3.eth.wait_for_transaction_receipt(tx_hash, timeout=60)
        if receipt["status"] != 1:
            raise TxReverted(Web3.to_hex(tx_hash), receipt)
        return receipt

    def gas_cost_ausdc(self, receipt: TxReceipt) -> float:
        """What this transaction cost your score: L2 execution gas + Base's L1 data fee."""
        l1_fee = receipt.get("l1Fee") or 0
        wei = receipt["gasUsed"] * receipt["effectiveGasPrice"] + (int(l1_fee, 16) if isinstance(l1_fee, str) else int(l1_fee))
        return wei / 1e18 * AUSDC_PER_ETH

    def missing_approvals(self, symbols: list[str] | None = None, routers: list[str] | None = None) -> list[tuple[str, str]]:
        """(symbol, router) pairs whose allowance from your wallet is not yet unlimited."""
        symbols = symbols or list(self.tokens)
        routers = routers or [self.routers["uniswapV2Router02"], self.routers["aerodromeRouter"], self.routers["swapRouter02"]]
        missing = []
        for s in symbols:
            for r in routers:
                if self.tokens[s].contract.functions.allowance(self.me, r).call() < MAX_UINT256 // 2:
                    missing.append((s, r))
        return missing

    def approve_all(self, pairs: list[tuple[str, str]]) -> None:
        """One-time max approvals. Approving moves no tokens, so it also works while the arena is paused."""
        for symbol, router in pairs:
            self.send(self.tokens[symbol].contract.functions.approve(router, MAX_UINT256))
            print(f"  approved {symbol} -> {router}")
