// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {Collection, IERC721Receiver} from "../src/Collection.sol";
import {Check} from "./Check.sol";

/// @dev Tries to buy again while it is being asked whether it takes the token.
contract Greedy is IERC721Receiver {
    Collection private immutable collection;
    bool private again = true;

    constructor(Collection collection_) payable {
        collection = collection_;
    }

    function buy(uint256 count) external {
        collection.mint{value: count * collection.price()}(count);
    }

    function onERC721Received(address, address, uint256, bytes calldata) external returns (bytes4) {
        if (again) {
            again = false;
            this.buy(1);
        }
        return IERC721Receiver.onERC721Received.selector;
    }
}

contract Plain {
    function buy(Collection collection) external payable {
        collection.mint{value: msg.value}(1);
    }
}

contract CollectionTest is Check {
    uint256 private constant PRICE = 0.05 ether;
    address private constant ALICE = address(0xA11CE);
    address private constant BOB = address(0xB0B);
    address payable private constant TREASURY = payable(address(0x7EA5));
    Collection private collection;

    function setUp() public {
        collection = new Collection("Example", "EX", "ipfs://CID/", 5, PRICE, 3, TREASURY, 500);
        vm.deal(ALICE, 10 ether);
        vm.deal(BOB, 10 ether);
    }

    function buy(address who, uint256 count) private {
        vm.prank(who);
        collection.mint{value: count * PRICE}(count);
    }

    function test_buying_gives_tokens_with_metadata() public {
        buy(ALICE, 3);
        same(collection.balanceOf(ALICE), 3);
        same(collection.ownerOf(3), ALICE);
        same(collection.tokenURI(3), "ipfs://CID/3");
        vm.expectRevert(abi.encodeWithSelector(Collection.NoSuchToken.selector));
        collection.ownerOf(4);
    }

    function test_cap_and_limit_hold() public {
        buy(ALICE, 3);
        vm.expectRevert(abi.encodeWithSelector(Collection.OverLimit.selector));
        buy(ALICE, 1);
        vm.expectRevert(abi.encodeWithSelector(Collection.SoldOut.selector));
        buy(BOB, 3);
        buy(BOB, 2);
        same(collection.totalSupply(), 5);
    }

    function testFuzz_only_the_exact_price_is_taken(uint256 paid) public {
        paid %= 1 ether;
        vm.assume(paid != PRICE);
        vm.expectRevert(abi.encodeWithSelector(Collection.WrongPayment.selector, PRICE));
        vm.prank(ALICE);
        collection.mint{value: paid}(1);
    }

    function testFuzz_a_huge_number_cannot_overflow(uint256 count) public {
        vm.assume(count > 3 || count == 0);
        vm.expectRevert(abi.encodeWithSelector(Collection.OverLimit.selector));
        vm.prank(ALICE);
        collection.mint(count);
    }

    function test_buying_again_from_inside_stays_within_the_limit() public {
        Greedy greedy = new Greedy{value: 1 ether}(collection);
        vm.expectRevert(abi.encodeWithSelector(Collection.UnsafeReceiver.selector));
        greedy.buy(3);
        greedy.buy(2);
        same(collection.balanceOf(address(greedy)), 3);
        same(collection.totalSupply(), 3);
        same(address(collection).balance, 3 * PRICE);
    }

    function test_a_contract_that_cannot_take_tokens_gets_none() public {
        Plain plain = new Plain();
        vm.expectRevert(abi.encodeWithSelector(Collection.UnsafeReceiver.selector));
        plain.buy{value: PRICE}(collection);
    }

    function testFuzz_money_goes_only_to_the_treasury(address caller) public {
        buy(ALICE, 2);
        vm.prank(caller);
        collection.withdraw();
        same(TREASURY.balance, 2 * PRICE);
        same(address(collection).balance, 0);
    }

    function testFuzz_a_stranger_moves_nothing(address stranger) public {
        vm.assume(stranger != ALICE && stranger != address(0));
        buy(ALICE, 1);
        vm.expectRevert(abi.encodeWithSelector(Collection.NotAllowed.selector));
        vm.prank(stranger);
        collection.transferFrom(ALICE, stranger, 1);
        vm.expectRevert(abi.encodeWithSelector(Collection.NotAllowed.selector));
        vm.prank(stranger);
        collection.approve(stranger, 1);
    }

    function test_an_approval_ends_with_the_transfer() public {
        buy(ALICE, 1);
        vm.prank(ALICE);
        collection.approve(BOB, 1);
        vm.prank(BOB);
        collection.transferFrom(ALICE, TREASURY, 1);
        same(collection.getApproved(1), address(0));
        vm.expectRevert(abi.encodeWithSelector(Collection.NotAllowed.selector));
        vm.prank(BOB);
        collection.transferFrom(TREASURY, BOB, 1);
    }

    function test_an_operator_may_move_all() public {
        buy(ALICE, 2);
        vm.prank(ALICE);
        collection.setApprovalForAll(BOB, true);
        vm.prank(BOB);
        collection.safeTransferFrom(ALICE, BOB, 2);
        same(collection.ownerOf(2), BOB);
        same(collection.balanceOf(ALICE), 1);
    }

    function test_royalty_and_interfaces() public view {
        (address receiver, uint256 amount) = collection.royaltyInfo(1, 1 ether);
        same(receiver, TREASURY);
        same(amount, 0.05 ether);
        require(collection.supportsInterface(0x80ac58cd) && !collection.supportsInterface(0xffffffff));
    }
}
