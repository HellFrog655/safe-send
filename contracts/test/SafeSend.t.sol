// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {RiskOracle} from "../src/RiskOracle.sol";
import {SafeSend} from "../src/SafeSend.sol";

interface Vm {
    function prank(address) external;
    function deal(address, uint256) external;
    function expectRevert(bytes calldata) external;
}

contract SafeSendTest {
    Vm constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));
    RiskOracle oracle;
    SafeSend safe;
    address updater = address(0xA11CE);
    address treasury = address(0x7EA5);
    address bad = address(0xBAD);
    address good = address(0x600D);
    address fresh = address(0xF4E5);

    function setUp() public {
        oracle = new RiskOracle(updater);
        safe = new SafeSend(oracle, treasury);
        address[] memory a = new address[](2);
        uint16[] memory s = new uint16[](2);
        a[0] = bad; s[0] = 6600;
        a[1] = good; s[1] = 2800;
        vm.prank(updater);
        oracle.setScores(a, s);
    }

    function testRiskOf() public view {
        (uint16 s,, bool known) = oracle.riskOf(bad);
        require(known && s == 6600, "bad score");
        require(oracle.isHighRisk(bad) && !oracle.isHighRisk(good) && !oracle.isHighRisk(fresh), "flags");
        require(oracle.tracked() == 2, "tracked");
    }

    function testOnlyUpdater() public {
        address[] memory a = new address[](1);
        uint16[] memory s = new uint16[](1);
        a[0] = good; s[0] = 0;
        vm.prank(address(0xE71));
        vm.expectRevert(abi.encodeWithSelector(RiskOracle.NotAllowed.selector));
        oracle.setScores(a, s);
    }

    function testBlocksHighRisk() public {
        vm.expectRevert(abi.encodeWithSelector(SafeSend.HighRisk.selector, bad, uint16(6600)));
        safe.send{value: 1 ether}(bad);
    }

    function testSendsWithFee() public {
        safe.send{value: 1 ether}(good);
        require(good.balance == 0.997 ether, "amount");
        require(treasury.balance == 0.003 ether, "fee");
        safe.send{value: 1 ether}(fresh);           // ยังไม่มีคะแนน = ไม่บล็อก
        require(fresh.balance == 0.997 ether && safe.transfers() == 2, "fresh");
    }

    receive() external payable {}
}
