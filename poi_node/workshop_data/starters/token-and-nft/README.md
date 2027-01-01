# Token and NFT contracts

Two contracts without an owner or administrator: `Token.sol`, an ERC-20 token with a fixed supply, and `Collection.sol`, an ERC-721 collection with a cap, a fixed price and a fixed treasury. They need [Foundry](https://github.com/foundry-rs/foundry/releases), which fetches the Solidity compiler when it is first used.

```powershell
forge test
anvil
```

`anvil` is a private chain on your computer with play money. Put a contract on it from a second window:

```powershell
forge create src/Token.sol:Token --rpc-url http://127.0.0.1:8545 --unlocked --from ADDRESS --broadcast --constructor-args "Example" EX 1000000000000000000000000 ADDRESS
```

`ADDRESS` is one of the accounts that `anvil` prints.

## Before a live chain

**These contracts have tests but no outside audit.** The settings are final: a wrong treasury or metadata address cannot be changed later. Have somebody else review them, use a test network for some weeks, and have a lawyer and a tax adviser answer the questions in `package:token-launch`. Keep the key in a hardware wallet, never in a file or a command. Only you deploy; no agent does.

Having a token does not create demand. Most new tokens stop trading.
