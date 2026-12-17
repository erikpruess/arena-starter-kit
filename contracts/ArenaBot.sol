// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

interface IArenaRegistry {
    function claim() external;
}

interface IERC20 {
    function balanceOf(address account) external view returns (uint256);
    function transfer(address to, uint256 amount) external returns (bool);
    function approve(address spender, uint256 amount) external returns (bool);
}

/// @title ArenaBot
/// @notice Base contract for your own atomic arbitrage / flash-swap bot. Inherit from it:
///
///     contract MyBot is ArenaBot {
///         constructor(address registry) ArenaBot(registry) {}
///         function arb(...) external onlyOwner { ... }
///     }
///
/// Arena tokens may only move between your wallet, contracts YOU claimed and the shared DEX
/// infrastructure (pools, routers). The constructor claims this contract for you, so it can
/// hold and swap tokens. aUSDC left in this contract counts for your score.
///
/// Rules that still apply: every transaction must be sent from your own wallet (tx.origin),
/// no LP, no skim/sweep, no donations, no deploying pools or tokens.
abstract contract ArenaBot {
    error NotOwner();
    error TransferFailed();

    /// @notice Your participant wallet. The registry binds this contract to the participant of tx.origin,
    ///         so the owner is tx.origin as well: deploy it directly from your bot wallet.
    address public immutable owner;

    constructor(address registry) {
        owner = tx.origin;
        // Must happen in the constructor: claim() binds msg.sender (this contract) to your participant id.
        IArenaRegistry(registry).claim();
    }

    modifier onlyOwner() {
        if (msg.sender != owner) revert NotOwner();
        _;
    }

    /// @notice Move tokens from this contract back to your wallet (amount = type(uint256).max for everything).
    function withdraw(address token, uint256 amount) external onlyOwner {
        if (amount == type(uint256).max) amount = IERC20(token).balanceOf(address(this));
        _transfer(token, owner, amount);
    }

    /// @notice One-time approvals, e.g. approveToken(aUSDC, uniswapV2Router02, type(uint256).max).
    function approveToken(address token, address spender, uint256 amount) external onlyOwner {
        if (!IERC20(token).approve(spender, amount)) revert TransferFailed();
    }

    function _transfer(address token, address to, uint256 amount) internal {
        if (!IERC20(token).transfer(to, amount)) revert TransferFailed();
    }
}
