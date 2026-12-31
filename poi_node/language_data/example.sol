// SPDX-License-Identifier: MIT
pragma solidity >=0.8.20 <0.10.0;

contract Vault {
    mapping(address => uint256) public balances;

    error InsufficientBalance(uint256 available);
    error TransferFailed();

    function deposit() external payable {
        balances[msg.sender] += msg.value;
    }

    function withdraw(uint256 amount) external {
        uint256 available = balances[msg.sender];
        if (amount > available) revert InsufficientBalance(available);
        balances[msg.sender] = available - amount; // before the call, so re-entry finds the lower balance
        (bool sent, ) = msg.sender.call{value: amount}("");
        if (!sent) revert TransferFailed();
    }
}
