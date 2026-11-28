"""Deploy RiskOracle + SafeSend ขึ้น Sepolia (รันครั้งเดียวบนเครื่องที่มี sepolia_wallets.env)

    source .venv/bin/activate
    set -a; source sepolia_wallets.env; source .rpc_sepolia; set +a
    python3 deploy_oracle.py

- เจ้าของ contract และกระเป๋ารับค่าธรรมเนียม (treasury) = กระเป๋าแจกเงิน (FUNDER)
- สร้างกระเป๋า updater ใหม่ให้ GitHub Actions ใช้เขียนคะแนนขึ้น chain แล้วเติม ETH ทดสอบให้เล็กน้อย
- บันทึก address ไว้ที่ oracle.json (เปิดเผยได้) และ key ของ updater ไว้ที่ oracle_updater.key (ห้ามเผยแพร่)
"""
import json
import os
import sys

from eth_account import Account
from web3 import Web3

HERE = os.path.dirname(os.path.abspath(__file__))
RPC = os.environ.get("RPC") or sys.exit("ต้องตั้ง RPC (source .rpc_sepolia)")
KEY = os.environ.get("FUNDER_KEY") or sys.exit("ต้องตั้ง FUNDER_KEY (source sepolia_wallets.env)")
w3 = Web3(Web3.HTTPProvider(RPC, request_kwargs={"timeout": 60}))
assert w3.eth.chain_id == 11155111, "RPC ไม่ใช่ Sepolia"
me = Account.from_key(KEY)
C = json.load(open(os.path.join(HERE, "contracts.json")))
OUT = os.path.join(HERE, "oracle.json")
if os.path.exists(OUT):
    sys.exit(f"มี {OUT} อยู่แล้ว (deploy ไปแล้ว) ถ้าจะ deploy ใหม่ให้ลบไฟล์นี้ก่อน")


def fees():
    base = w3.eth.get_block("latest")["baseFeePerGas"]
    tip = min(w3.eth.max_priority_fee, 1_500_000_000)
    return {"maxFeePerGas": 2 * base + tip, "maxPriorityFeePerGas": tip}


def send(tx):
    tx = {"from": me.address, "chainId": 11155111, "type": 2, **fees(), **tx,
          "nonce": w3.eth.get_transaction_count(me.address, "pending")}
    tx["gas"] = int(w3.eth.estimate_gas(tx) * 1.25)
    h = w3.eth.send_raw_transaction(me.sign_transaction(tx).raw_transaction)
    r = w3.eth.wait_for_transaction_receipt(h, timeout=600)
    if r.status != 1:
        sys.exit(f"ธุรกรรม fail: https://sepolia.etherscan.io/tx/{h.hex()}")
    return r


print(f"เจ้าของ/treasury: {me.address}  มี {w3.eth.get_balance(me.address) / 1e18:.6f} ETH")
upd = Account.create()
with open(os.path.join(HERE, "oracle_updater.key"), "w") as f:
    f.write("0x" + upd.key.hex().removeprefix("0x") + "\n")
os.chmod(os.path.join(HERE, "oracle_updater.key"), 0o600)

O = w3.eth.contract(abi=C["RiskOracle"]["abi"], bytecode=C["RiskOracle"]["bytecode"])
r = send({"data": O.constructor(upd.address).data_in_transaction})
oracle = r.contractAddress
print(f"RiskOracle  {oracle}  https://sepolia.etherscan.io/address/{oracle}")

S = w3.eth.contract(abi=C["SafeSend"]["abi"], bytecode=C["SafeSend"]["bytecode"])
r2 = send({"data": S.constructor(oracle, me.address).data_in_transaction})
safe = r2.contractAddress
print(f"SafeSend    {safe}  https://sepolia.etherscan.io/address/{safe}")

send({"to": upd.address, "value": w3.to_wei(0.003, "ether")})
print(f"updater     {upd.address}  (เติม 0.003 ETH ไว้จ่าย gas)")

json.dump({"chain_id": 11155111, "oracle": oracle, "safesend": safe, "owner": me.address,
           "treasury": me.address, "updater": upd.address, "deployed_block": r.blockNumber},
          open(OUT, "w"), indent=2)
print(f"""
เสร็จแล้ว บันทึก address ไว้ที่ oracle.json
ขั้นต่อไป: เปิด https://github.com/HellFrog655/safe-send/settings/secrets/actions/new
  Name:   ORACLE_KEY
  Secret: วางทั้งบรรทัดจากคำสั่ง  cat oracle_updater.key
(key นี้เป็นของ updater ที่มี ETH ทดสอบแค่ 0.003 ใช้เขียนคะแนนได้อย่างเดียว ไม่ใช่กระเป๋าหลัก)""")
