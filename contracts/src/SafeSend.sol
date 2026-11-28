// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {RiskOracle} from "./RiskOracle.sol";

/// @title SafeSend: โอน ETH ผ่าน contract ที่เช็กคะแนนความเสี่ยงของปลายทางกับ RiskOracle ก่อน
/// @notice ปลายทางเสี่ยงสูง → ธุรกรรม revert บน chain; ผ่าน → หักค่าธรรมเนียม 0.3% เข้า treasury แล้วส่งที่เหลือ
contract SafeSend {
    RiskOracle public immutable oracle;
    address public immutable treasury;
    uint16 public constant FEE_BPS = 30;     // 0.30%

    uint256 public totalSent;
    uint256 public totalFees;
    uint256 public transfers;

    event Sent(address indexed from, address indexed to, uint256 amount, uint256 fee, uint16 score, bool known);

    error HighRisk(address to, uint16 score);
    error ZeroValue();
    error TransferFailed();

    constructor(RiskOracle oracle_, address treasury_) {
        oracle = oracle_;
        treasury = treasury_;
    }

    function quote(uint256 value) public pure returns (uint256 amount, uint256 fee) {
        fee = (value * FEE_BPS) / 10000;
        amount = value - fee;
    }

    function send(address to) external payable {
        if (msg.value == 0) revert ZeroValue();
        (uint16 score,, bool known) = oracle.riskOf(to);
        if (known && score >= oracle.HIGH()) revert HighRisk(to, score);
        (uint256 amount, uint256 fee) = quote(msg.value);
        totalSent += amount;
        totalFees += fee;
        transfers++;
        if (fee > 0) {
            (bool okFee,) = treasury.call{value: fee}("");
            if (!okFee) revert TransferFailed();
        }
        (bool ok,) = to.call{value: amount}("");
        if (!ok) revert TransferFailed();
        emit Sent(msg.sender, to, amount, fee, score, known);
    }
}
