// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/// @title RiskOracle: คะแนนความเสี่ยงจาก AI ตรวจจับเงินผิดกฎหมาย เก็บบน chain ให้ใครก็อ่านได้
/// @notice คะแนนเป็น basis points 0–10000 (0.66 = 6600) อัปเดตโดย updater ที่รันโมเดล Random Forest นอก chain
contract RiskOracle {
    struct Risk {
        uint16 score;
        uint64 updatedAt;
    }

    uint16 public constant HIGH = 5000;      // ตั้งแต่ 0.50 ขึ้นไป = เสี่ยงสูง
    uint16 public constant MAX = 10000;

    address public owner;
    address public updater;
    uint256 public tracked;                  // จำนวนกระเป๋าที่เคยมีคะแนน
    mapping(address => Risk) private _risk;

    event ScoreUpdated(address indexed account, uint16 score);
    event UpdaterChanged(address indexed updater);
    event OwnerChanged(address indexed owner);

    error NotAllowed();
    error LengthMismatch();
    error ScoreTooHigh(uint16 score);

    constructor(address updater_) {
        owner = msg.sender;
        updater = updater_;
        emit OwnerChanged(msg.sender);
        emit UpdaterChanged(updater_);
    }

    modifier onlyOwner() {
        if (msg.sender != owner) revert NotAllowed();
        _;
    }

    function setUpdater(address updater_) external onlyOwner {
        updater = updater_;
        emit UpdaterChanged(updater_);
    }

    function transferOwnership(address owner_) external onlyOwner {
        owner = owner_;
        emit OwnerChanged(owner_);
    }

    /// @notice อัปเดตคะแนนหลายกระเป๋าในธุรกรรมเดียว
    function setScores(address[] calldata accounts, uint16[] calldata scores) external {
        if (msg.sender != updater && msg.sender != owner) revert NotAllowed();
        if (accounts.length != scores.length) revert LengthMismatch();
        uint64 t = uint64(block.timestamp);
        for (uint256 i = 0; i < accounts.length; i++) {
            uint16 s = scores[i];
            if (s > MAX) revert ScoreTooHigh(s);
            if (_risk[accounts[i]].updatedAt == 0) tracked++;
            _risk[accounts[i]] = Risk(s, t);
            emit ScoreUpdated(accounts[i], s);
        }
    }

    /// @return score basis points, updatedAt เวลาที่อัปเดตล่าสุด, known มีคะแนนแล้วหรือยัง
    function riskOf(address account) external view returns (uint16 score, uint64 updatedAt, bool known) {
        Risk memory r = _risk[account];
        return (r.score, r.updatedAt, r.updatedAt != 0);
    }

    function isHighRisk(address account) public view returns (bool) {
        Risk memory r = _risk[account];
        return r.updatedAt != 0 && r.score >= HIGH;
    }
}
