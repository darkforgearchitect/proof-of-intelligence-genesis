// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {Token} from "../src/Token.sol";
import {Check} from "./Check.sol";

contract TokenTest is Check {
    uint256 private constant SUPPLY = 1_000_000 ether;
    address private constant ALICE = address(0xA11CE);
    address private constant BOB = address(0xB0B);
    Token private token;

    function setUp() public {
        token = new Token("Example", "EX", SUPPLY, ALICE);
    }

    function test_the_holder_gets_everything_once() public view {
        same(token.totalSupply(), SUPPLY);
        same(token.balanceOf(ALICE), SUPPLY);
        same(token.name(), "Example");
        same(token.symbol(), "EX");
    }

    function test_wrong_settings_are_refused() public {
        vm.expectRevert(abi.encodeWithSelector(Token.ZeroAddress.selector));
        new Token("x", "X", 1, address(0));
        vm.expectRevert(abi.encodeWithSelector(Token.ZeroSupply.selector));
        new Token("x", "X", 0, ALICE);
    }

    function testFuzz_a_transfer_moves_exactly_the_amount(address to, uint256 value) public {
        vm.assume(to != address(0));
        value %= SUPPLY + 1;
        vm.prank(ALICE);
        require(token.transfer(to, value));
        same(token.balanceOf(ALICE), to == ALICE ? SUPPLY : SUPPLY - value);
        same(token.balanceOf(to), to == ALICE ? SUPPLY : value);
    }

    function testFuzz_nobody_sends_more_than_they_have(uint256 value) public {
        value = SUPPLY + 1 + value % (type(uint256).max - SUPPLY);
        vm.expectRevert(abi.encodeWithSelector(Token.InsufficientBalance.selector, SUPPLY, value));
        vm.prank(ALICE);
        token.transfer(BOB, value);
    }

    function testFuzz_an_allowance_is_used_up(uint256 allowed, uint256 value) public {
        allowed %= SUPPLY + 1;
        value %= allowed + 1;
        vm.prank(ALICE);
        token.approve(BOB, allowed);
        vm.prank(BOB);
        token.transferFrom(ALICE, BOB, value);
        same(token.allowance(ALICE, BOB), allowed - value);
        vm.expectRevert(abi.encodeWithSelector(Token.InsufficientAllowance.selector, allowed - value, allowed - value + 1));
        vm.prank(BOB);
        token.transferFrom(ALICE, BOB, allowed - value + 1);
    }

    function test_an_unlimited_allowance_stays() public {
        vm.prank(ALICE);
        token.approve(BOB, type(uint256).max);
        vm.prank(BOB);
        token.transferFrom(ALICE, BOB, 5);
        same(token.allowance(ALICE, BOB), type(uint256).max);
    }

    function test_nothing_goes_to_the_zero_address() public {
        vm.expectRevert(abi.encodeWithSelector(Token.ZeroAddress.selector));
        vm.prank(ALICE);
        token.transfer(address(0), 1);
    }
}
