# pragma version >=0.4.0

balances: public(HashMap[address, uint256])
deposits: uint256

@external
@payable
def deposit():
    self.balances[msg.sender] += msg.value
    self.deposits += 1

@external
def withdraw(amount: uint256):
    assert amount <= self.balances[msg.sender], "insufficient balance"
    self.balances[msg.sender] -= amount
    send(msg.sender, amount)

@external
@view
def number_of_deposits() -> uint256:
    return self.deposits
