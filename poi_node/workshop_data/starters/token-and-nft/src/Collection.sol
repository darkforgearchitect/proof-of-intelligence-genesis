// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

interface IERC721Receiver {
    function onERC721Received(address operator, address from, uint256 id, bytes calldata data) external returns (bytes4);
}

/// @title ERC-721 collection with a hard cap and a fixed price
/// @notice Cap, price, limit, treasury and metadata address are set once. There is no owner: nobody can change them or stop transfers.
/// @dev The limit for each address slows down a single buyer; it cannot stop one who uses many addresses.
contract Collection {
    string public name;
    string public symbol;
    string private base;
    uint256 public immutable cap;
    uint256 public immutable price;
    uint256 public immutable limit;
    address payable public immutable treasury;
    uint256 public immutable royaltyPoints;

    uint256 public totalSupply;
    mapping(address buyer => uint256) public bought;
    mapping(address holder => uint256) private balances;
    mapping(uint256 id => address) private owners;
    mapping(uint256 id => address) private approved;
    mapping(address holder => mapping(address operator => bool)) public isApprovedForAll;

    event Transfer(address indexed from, address indexed to, uint256 indexed id);
    event Approval(address indexed owner, address indexed spender, uint256 indexed id);
    event ApprovalForAll(address indexed owner, address indexed operator, bool allowed);
    event Withdrawal(uint256 amount);

    error BadSettings();
    error SoldOut();
    error OverLimit();
    error WrongPayment(uint256 needed);
    error NoSuchToken();
    error NotAllowed();
    error WrongOwner();
    error ZeroAddress();
    error UnsafeReceiver();
    error TransferFailed();

    /// @param base_ address of the metadata folder with a slash at the end, such as ipfs://CID/
    /// @param royaltyPoints_ share of later sales in hundredths of a percent, at most 1000. Marketplaces may ignore it.
    constructor(string memory name_, string memory symbol_, string memory base_, uint256 cap_, uint256 price_, uint256 limit_, address payable treasury_, uint256 royaltyPoints_) {
        if (treasury_ == address(0)) revert ZeroAddress();
        if (cap_ == 0 || limit_ == 0 || royaltyPoints_ > 1000) revert BadSettings();
        (name, symbol, base) = (name_, symbol_, base_);
        (cap, price, limit, treasury, royaltyPoints) = (cap_, price_, limit_, treasury_, royaltyPoints_);
    }

    // Buying

    /// @notice Buy `count` tokens for exactly `count * price`.
    function mint(uint256 count) external payable {
        uint256 first = totalSupply + 1;
        if (count == 0 || count > limit || bought[msg.sender] + count > limit) revert OverLimit();
        if (totalSupply + count > cap) revert SoldOut();
        if (msg.value != count * price) revert WrongPayment(count * price);
        // Everything is settled before the buyer's contract is called, so calling back in gains nothing.
        bought[msg.sender] += count;
        balances[msg.sender] += count;
        totalSupply += count;
        for (uint256 id = first; id < first + count; ++id) {
            owners[id] = msg.sender;
            emit Transfer(address(0), msg.sender, id);
        }
        for (uint256 id = first; id < first + count; ++id) {
            _ask(address(0), msg.sender, id, "");
        }
    }

    /// @notice Anybody may start this; the money can only go to the treasury.
    function withdraw() external {
        uint256 amount = address(this).balance;
        emit Withdrawal(amount);
        (bool sent,) = treasury.call{value: amount}("");
        if (!sent) revert TransferFailed();
    }

    // ERC-721

    function balanceOf(address holder) external view returns (uint256) {
        if (holder == address(0)) revert ZeroAddress();
        return balances[holder];
    }

    function ownerOf(uint256 id) public view returns (address holder) {
        holder = owners[id];
        if (holder == address(0)) revert NoSuchToken();
    }

    function getApproved(uint256 id) external view returns (address) {
        ownerOf(id);
        return approved[id];
    }

    function approve(address spender, uint256 id) external {
        address holder = ownerOf(id);
        if (msg.sender != holder && !isApprovedForAll[holder][msg.sender]) revert NotAllowed();
        approved[id] = spender;
        emit Approval(holder, spender, id);
    }

    function setApprovalForAll(address operator, bool allowed) external {
        isApprovedForAll[msg.sender][operator] = allowed;
        emit ApprovalForAll(msg.sender, operator, allowed);
    }

    function transferFrom(address from, address to, uint256 id) public {
        address holder = ownerOf(id);
        if (holder != from) revert WrongOwner();
        if (to == address(0)) revert ZeroAddress();
        if (msg.sender != holder && approved[id] != msg.sender && !isApprovedForAll[holder][msg.sender]) revert NotAllowed();
        delete approved[id];
        unchecked {
            // The holder owns this token, and there are at most `cap` of them.
            balances[from] -= 1;
            balances[to] += 1;
        }
        owners[id] = to;
        emit Transfer(from, to, id);
    }

    function safeTransferFrom(address from, address to, uint256 id) external {
        safeTransferFrom(from, to, id, "");
    }

    function safeTransferFrom(address from, address to, uint256 id, bytes memory data) public {
        transferFrom(from, to, id);
        _ask(from, to, id, data);
    }

    function tokenURI(uint256 id) external view returns (string memory) {
        ownerOf(id);
        return string.concat(base, _text(id));
    }

    // ERC-2981 and ERC-165

    function royaltyInfo(uint256, uint256 salePrice) external view returns (address, uint256) {
        return (treasury, salePrice * royaltyPoints / 10_000);
    }

    function supportsInterface(bytes4 id) external pure returns (bool) {
        // ERC-165, ERC-721, its metadata, and ERC-2981
        return id == 0x01ffc9a7 || id == 0x80ac58cd || id == 0x5b5e139f || id == 0x2a55205a;
    }

    /// @dev A contract that cannot handle tokens would lock them in for ever.
    function _ask(address from, address to, uint256 id, bytes memory data) private {
        if (to.code.length == 0) return;
        try IERC721Receiver(to).onERC721Received(msg.sender, from, id, data) returns (bytes4 answer) {
            if (answer != IERC721Receiver.onERC721Received.selector) revert UnsafeReceiver();
        } catch {
            revert UnsafeReceiver();
        }
    }

    function _text(uint256 number) private pure returns (string memory) {
        uint256 length = 1;
        for (uint256 rest = number / 10; rest != 0; rest /= 10) ++length;
        bytes memory digits = new bytes(length);
        for (uint256 rest = number; length != 0; rest /= 10) digits[--length] = bytes1(uint8(48 + rest % 10));
        return string(digits);
    }
}
