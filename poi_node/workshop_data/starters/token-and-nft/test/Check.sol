// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

interface Vm {
    function prank(address sender) external;
    function deal(address account, uint256 amount) external;
    function expectRevert(bytes calldata data) external;
    function assume(bool condition) external pure;
}

/// @dev The few helpers the tests need, so that nothing has to be downloaded.
abstract contract Check {
    Vm internal constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));

    function same(uint256 got, uint256 wanted) internal pure {
        require(got == wanted, "numbers differ");
    }

    function same(address got, address wanted) internal pure {
        require(got == wanted, "addresses differ");
    }

    function same(string memory got, string memory wanted) internal pure {
        require(keccak256(bytes(got)) == keccak256(bytes(wanted)), "texts differ");
    }
}
