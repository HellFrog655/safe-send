"""
จัดฉากธุรกรรมบน Ethereum testnet ในเครื่อง (Anvil) แล้วส่งออกเป็นกราฟ address
---------------------------------------------------------------------------
ก่อนรัน:   anvil                         (อีก terminal หนึ่ง เปิดทิ้งไว้)
รัน:        python3 eth_scenario.py --seed 1
ได้ไฟล์:    eth_run1_txs.csv        (hash, block, from, to, value_eth)
            eth_run1_addresses.csv  (address, role, label)   label: 1 = เครือข่ายคนร้าย
            eth_run1_meta.json      (address โจร + tx ที่เหยื่อแจ้ง)

Ethereum ใช้ระบบบัญชี (account model) ไม่ใช่ UTXO
-> กราฟจึงเป็น address -> address (โหนด = กระเป๋าเงิน, เส้น = การโอน)
"""
import argparse
import csv
import json
import random

from web3 import Web3

ap = argparse.ArgumentParser()
ap.add_argument("--seed", type=int, default=1)
ap.add_argument("--rpc", default="http://127.0.0.1:8545")
args = ap.parse_args()
random.seed(args.seed)
PREFIX = f"eth_run{args.seed}"

w3 = Web3(Web3.HTTPProvider(args.rpc))
assert w3.is_connected(), "ต่อ Anvil ไม่ได้: เปิด `anvil` ไว้อีก terminal ก่อน"
CHAIN = w3.eth.chain_id

# บัญชีตั้งต้นของ Anvil (ใช้ได้เฉพาะ testnet ในเครื่อง ห้ามใช้บนเครือข่ายจริง)
FUNDER_KEY = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"

keys, roles, nonces = {}, {}, {}


def new_wallet(role):
    acct = w3.eth.account.create(extra_entropy=f"{args.seed}-{len(keys)}-{random.random()}")
    keys[acct.address] = acct.key
    roles[acct.address] = role
    return acct.address


funder = w3.eth.account.from_key(FUNDER_KEY).address
keys[funder] = FUNDER_KEY
roles[funder] = "funder"


def wei(eth):
    return int(round(eth * 1_000_000)) * 10**12   # ปัด 6 ตำแหน่ง


def send(src, dst, eth):
    if src not in nonces:
        nonces[src] = w3.eth.get_transaction_count(src)
    tx = {"to": dst, "value": wei(eth), "gas": 21000, "gasPrice": w3.eth.gas_price,
          "nonce": nonces[src], "chainId": CHAIN}
    signed = w3.eth.account.sign_transaction(tx, keys[src])
    h = w3.eth.send_raw_transaction(signed.raw_transaction)
    nonces[src] += 1
    w3.eth.wait_for_transaction_receipt(h)       # Anvil ขุดบล็อกทันที
    return h.hex()


def balance(a):
    return w3.eth.get_balance(a) / 1e18


def amt(lo, hi):
    return round(random.uniform(lo, hi), random.choice([2, 4, 6]))


start = w3.eth.block_number + 1

# ---------- 0. สร้างกระเป๋าและแจกเงิน ----------
users = [new_wallet("user") for _ in range(10)]
victim = new_wallet("victim")
thief = new_wallet("thief")
mules = [new_wallet("mule") for _ in range(random.randint(2, 5))]
mixer = new_wallet("mixer")
exchange = new_wallet("exchange")
for u in users:
    send(funder, u, 200 if u == users[0] else 20)
send(funder, victim, 60)


def normal_traffic(n):
    """ธุรกรรมปกติ ปนพฤติกรรมปกติที่ดูน่าสงสัย"""
    for _ in range(n):
        a, b = random.sample(users, 2)
        r = random.random()
        if r < 0.08:    # จ่ายเงินเดือนยอดเท่ากัน
            for u in random.sample(users[1:], 4):
                send(users[0], u, 0.5)
        elif r < 0.18:  # ฝากเงินเข้า exchange
            x = amt(0.2, 2)
            if balance(a) > x + 0.01:
                send(a, exchange, x)
        elif r < 0.25:  # โอนก้อนใหญ่ปกติ
            send(users[0], b, amt(3, 6))
        else:
            x = amt(0.05, 1.5)
            if balance(a) > x + 0.01:   # ข้ามถ้าเงินไม่พอ (เช่น กระเป๋าใหม่จาก mixer)
                send(a, b, x)


# ---------- 1. ปกติ ----------
normal_traffic(random.randint(25, 40))

# ---------- 2. ขโมย ----------
theft_tx = send(victim, thief, 50)

# ---------- 3. Peeling ----------
for _ in range(random.randint(4, 12)):
    send(thief, random.choice(mules), amt(1.0, 3.5))
    if random.random() < 0.3:     # โจรโอนเล็ก ๆ ให้คนทั่วไป (คนรับบริสุทธิ์)
        send(thief, random.choice(users), amt(0.05, 0.5))
normal_traffic(random.randint(5, 10))

# ---------- 4. Mixer ----------
for m in mules:
    if balance(m) > 0.5:
        send(m, mixer, round(balance(m) - 0.01, 6))
normal_mixers = random.sample(users, random.randint(1, 3))
for u in normal_mixers:              # คนปกติใช้ mixer เพื่อความเป็นส่วนตัว
    send(u, mixer, 1.0)
unit = 1.0
for u in normal_mixers:              # คนปกติได้เงินคืนเข้ากระเป๋าใหม่ ยอดเท่ากัน
    fresh = new_wallet("mixer_out_normal")
    send(mixer, fresh, unit)
    users.append(fresh)
cashouts = []
while balance(mixer) > unit + 0.05:  # ที่เหลือคือเงินโจร ออกไปกระเป๋าใหม่ยอดเท่ากัน
    c = new_wallet("cashout")
    send(mixer, c, unit)
    cashouts.append(c)

# ---------- 5. นำเงินออกผ่าน exchange ----------
for c in cashouts:
    send(c, exchange, round(balance(c) - 0.01, 6))
normal_traffic(random.randint(10, 20))

# ---------- 6. ดึงธุรกรรมออกจาก chain ----------
ILLICIT = {"thief", "mule", "mixer", "cashout"}
rows = []
for b in range(start, w3.eth.block_number + 1):
    blk = w3.eth.get_block(b, full_transactions=True)
    for tx in blk.transactions:
        if tx["to"] is None:
            continue
        rows.append([tx["hash"].hex(), b, tx["from"], tx["to"], tx["value"] / 1e18])

with open(f"{PREFIX}_txs.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["hash", "block", "from", "to", "value_eth"])
    w.writerows(rows)
seen = {r[2] for r in rows} | {r[3] for r in rows}
with open(f"{PREFIX}_addresses.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["address", "role", "label"])
    for a in seen:
        role = roles.get(a, "unknown")
        w.writerow([a, role, int(role in ILLICIT)])
json.dump({"reported_address": thief, "theft_tx": theft_tx, "seed": args.seed},
          open(f"{PREFIX}_meta.json", "w"), indent=2)

n_ill = sum(roles.get(a, "") in ILLICIT for a in seen)
print(f"[{PREFIX}] address {len(seen)} (เครือข่ายคนร้าย {n_ill}), ธุรกรรม {len(rows)}")
print(f"[{PREFIX}] เหยื่อแจ้งว่าเงินถูกโอนไปที่: {thief}")
print(f"[{PREFIX}] ตัวอย่าง address ปลายทางของโจร (ลองส่งใน MetaMask): {cashouts[0] if cashouts else '-'}")
