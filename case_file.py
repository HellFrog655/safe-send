#!/usr/bin/env python3
"""
case_file.py : คดีจำลอง "ปล้นกระเป๋า MetaMask"
------------------------------------------------
เดินเรื่องทีละฉาก กด Enter เพื่อไปฉากต่อไป ทุกธุรกรรมลง chain จริง

ในเครื่อง (Anvil)                       ออนไลน์ (Sepolia)
  terminal 1: anvil                       FUNDER_KEY=<private key กระเป๋าแจกเงิน> \\
  terminal 2: python3 risk_api.py         python3 case_file.py --live --rpc <Alchemy URL> \\
  terminal 3: python3 case_file.py            --api https://<ชื่อ>.onrender.com --victim <address MetaMask>

  --fast       ไม่หยุดรอ Enter และให้สคริปต์ส่งเงินแทนในจังหวะที่ต้องลงมือ (ถ้ามี key ของเหยื่อ)
  --live       ใช้กับ testnet สาธารณะ: ตัวละครทุกตัวเป็นกระเป๋าใหม่ที่ FUNDER_KEY แจกเงินให้
               ไม่เลื่อนเวลา และย่อยอดเงินด้วย --scale (API หารกลับให้โมเดลเห็นขนาดเดิม)
  --victim     address MetaMask ของผู้นำเสนอ (เล่นเป็นเหยื่อเอง) ถ้าไม่ใส่จะใช้ VICTIM_KEY หรือสร้างกระเป๋าใหม่
  --budget     แสดงจำนวน ETH ที่ต้องใช้แล้วออก
"""
import argparse
import datetime as dt
import json
import os
import random
import select
import sys
import time
import urllib.request

from eth_account import Account
from web3 import Web3

TZ = dt.timezone(dt.timedelta(hours=7))
R, G, Y, B, M, DIM, BOLD, X = ("\033[91m", "\033[92m", "\033[93m", "\033[94m",
                               "\033[95m", "\033[2m", "\033[1m", "\033[0m")

ap = argparse.ArgumentParser()
ap.add_argument("--fast", action="store_true", help="ไม่หยุดรอ Enter")
ap.add_argument("--seed", type=int, default=7)
ap.add_argument("--stolen", type=float, default=None, help="ยอดที่เหยื่อถูกหลอกโอนในฉาก 2 (หน่วยในเรื่อง)")
ap.add_argument("--rpc", default=os.environ.get("RPC", "http://127.0.0.1:8545"))
ap.add_argument("--api", default=os.environ.get("API", "http://127.0.0.1:5000"))
ap.add_argument("--live", action="store_true", help="รันบน testnet สาธารณะ เช่น Sepolia")
ap.add_argument("--auto", type=float, default=0, help="เดินเรื่องเองไม่ต้องกด Enter หยุดอ่านฉากละกี่วินาที")
ap.add_argument("--scale", type=float, default=None, help="ETH จริงต่อ 1 หน่วยในเรื่อง (live ค่าเริ่มต้น 0.001)")
ap.add_argument("--victim", default=None, help="address MetaMask ของผู้นำเสนอ")
ap.add_argument("--budget", action="store_true")
args = ap.parse_args()
random.seed(args.seed)
LIVE = args.live
SCALE = args.scale if args.scale is not None else (0.001 if LIVE else 1.0)
if args.stolen is None:
    args.stolen = 10.0 if LIVE else 15.0
API = args.api.rstrip("/")
GAS = 21000        # ใช้แค่ประมาณงบ ส่วน gas จริงของแต่ละธุรกรรมให้ node ประเมิน (gas_for)

w3 = Web3(Web3.HTTPProvider(args.rpc, request_kwargs={"timeout": 60}))
if not w3.is_connected():
    sys.exit(f"{R}ต่อ node ที่ {args.rpc} ไม่ได้{' เปิด `anvil` ไว้ใน terminal อีกหน้าต่างก่อน' if not LIVE else ''}{X}")
CHAIN = w3.eth.chain_id
EXPLORER = {11155111: "https://sepolia.etherscan.io", 17000: "https://holesky.etherscan.io"}.get(CHAIN, "")
CHAIN_NAME = {11155111: "Sepolia", 17000: "Holesky", 31337: "Anvil"}.get(CHAIN, f"chain {CHAIN}")
_t0 = dt.datetime.fromtimestamp(w3.eth.get_block("latest")["timestamp"], TZ)
MONDAY = (_t0 + dt.timedelta(days=7 - _t0.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)


# ---------------------------------------------------------------- เครื่องมือ
def pause(msg="กด Enter ไปฉากต่อไป"):
    if args.fast:
        return
    if args.auto:
        print(f"\n{DIM}── ไปต่อเองใน {args.auto:g} วินาที ──{X}")
        time.sleep(args.auto)
        return
    input(f"\n{DIM}── {msg} ──{X}")


def say(text, color=""):
    print(f"{color}{text}{X}")
    if not args.fast:
        time.sleep(0.25)


def now():
    ts = w3.eth.get_block("latest")["timestamp"]
    return dt.datetime.fromtimestamp(ts, TZ).strftime("%a %d %b %H:%M")


def advance(hours):
    """ให้เวลาในเรื่องเดินไปข้างหน้า (ทำได้เฉพาะ Anvil)"""
    if LIVE:
        return
    w3.provider.make_request("evm_increaseTime", [int(hours * 3600)])
    w3.provider.make_request("evm_mine", [])


def goto(day, hour):
    """ข้ามเวลาไปวันที่ day ของเรื่อง (0 = จันทร์) เวลา hour:00 ถ้ายังไม่ถึง (ทำได้เฉพาะ Anvil)"""
    if LIVE:
        return
    t = int((MONDAY + dt.timedelta(days=day, hours=hour)).timestamp())
    if t > w3.eth.get_block("latest")["timestamp"]:
        w3.provider.make_request("evm_setNextBlockTimestamp", [t])
        w3.provider.make_request("evm_mine", [])


def fmt(units):
    """ยอดเงินที่แสดง: บน Anvil คือ ETH ตรง ๆ บน testnet คือ ETH จริงหลังย่อส่วน"""
    return f"{units:g} ETH" if not LIVE else f"{units * SCALE:.6f} ETH"


def short(a):
    return a[:6] + "…" + a[-4:]


def addr(x):
    return x if isinstance(x, str) else x.address


KEYFILE = "case_live_keys.json"   # เก็บ key ตัวละครทันทีที่สร้าง ถ้าสคริปต์พังจะดึงเงินคืนได้


def retry(fn, what="RPC"):
    """เน็ตสะดุด หรือ node ของ RPC ยังตามบล็อกล่าสุดไม่ทัน → รอแล้วลองใหม่"""
    for i in range(10):
        try:
            return fn()
        except Exception as e:
            msg = str(e).lower()
            lag = any(k in msg for k in ("insufficient funds", "nonce too low", "already known",
                                         "replacement transaction"))
            net = any(k in type(e).__name__.lower() for k in ("connection", "timeout")) or \
                  any(k in msg for k in ("connection", "timed out", "reset by peer", "429", "502", "503"))
            if i == 9 or not (lag or net):
                raise
            print(f"  \033[2m({what} สะดุด: {str(e)[:70]} … ลองใหม่ใน 4 วินาที){chr(27)}[0m")
            time.sleep(4)


NAMES = {}
ACCT = {}          # key ของกระเป๋าที่สคริปต์สร้างเอง ใช้เซ็นธุรกรรมแทนตัวละคร


def name(a):
    return NAMES.get(addr(a), short(addr(a)))


def link(kind, v):
    return f"{EXPLORER}/{kind}/{v}" if EXPLORER else ""


def log_tx(h, frm, to, units, color=""):
    r = retry(lambda: w3.eth.wait_for_transaction_receipt(h, timeout=600), "รอบล็อก")
    if r.status != 1:
        sys.exit(f"\n{R}ธุรกรรม {name(frm)} → {name(to)} ลง chain แต่ fail (gas ใช้ {r.gasUsed}) "
                 f"ดูที่ {link('tx', h.hex() if isinstance(h, bytes) else h)}{X}")
    hx = h.hex() if isinstance(h, bytes) else str(h)
    hx = hx if hx.startswith("0x") else "0x" + hx
    shown = f"{units:>8.4f} ETH" if not LIVE else f"{units * SCALE:>10.6f} ETH"
    say(f"  {DIM}[{now()}] blk {r.blockNumber:>4}{X}  {color}{name(frm):<18} → {name(to):<18} "
        f"{shown}{X}  {DIM}tx {hx[:12]}…{X}")
    if LIVE and EXPLORER:
        print(f"  {DIM}{link('tx', hx)}{X}")
    return hx


def fee_params():
    """ค่าธรรมเนียมแบบ EIP-1559: จ่ายจริง = base fee + tip เล็ก ๆ ไม่ไล่ราคาขึ้นเองเหมือน gasPrice"""
    base = w3.eth.get_block("latest").get("baseFeePerGas") or w3.eth.gas_price
    try:
        tip = min(w3.eth.max_priority_fee, 1_500_000_000)
    except Exception:
        tip = 1_000_000_000
    return {"maxFeePerGas": 2 * base + tip, "maxPriorityFeePerGas": tip}


def gas_for(frm, to):
    """ให้ node ประเมิน gas เอง: Sepolia ตอนนี้คิดค่าโอนเข้ากระเป๋าใหม่แพงกว่า 21000 ถ้าตั้งตายตัว ธุรกรรมจะ fail"""
    try:
        g = retry(lambda: w3.eth.estimate_gas({"to": to, "value": 1}), "ประเมิน gas")
    except Exception:
        g = 100_000
    return max(GAS, int(g * 1.25))


def gas_price():
    """ราคาสูงสุดต่อหน่วย gas ที่ต้องกันเงินไว้"""
    return fee_params()["maxFeePerGas"]


def send_wei(frm, to, value, units, color="", gas=None):
    to = addr(to)
    if isinstance(frm, str):                     # บัญชีของ Anvil ที่ปลดล็อกไว้
        h = w3.eth.send_transaction({"from": frm, "to": to, "value": value})
        return log_tx(h, frm, to, units, color)
    def go():
        tx = {"to": to, "value": value, "gas": gas or gas_for(frm.address, to), **fee_params(), "type": 2,
              "nonce": w3.eth.get_transaction_count(frm.address, "pending"), "chainId": CHAIN}
        return w3.eth.send_raw_transaction(frm.sign_transaction(tx).raw_transaction)
    h = retry(go, "ส่งธุรกรรม")
    return log_tx(h, frm.address, to, units, color)


def send(frm, to, units, color=""):
    """units = ยอดในเรื่อง บน testnet จะคูณ SCALE ก่อนส่ง"""
    units = round(units, 6)
    return send_wei(frm, to, int(round(units * SCALE * 10**18)), units, color)


def bal(a):
    """ยอดคงเหลือในหน่วยของเรื่อง"""
    return w3.eth.get_balance(addr(a)) / 10**18 / SCALE


def fee_units():
    return GAS * gas_price() / 10**18 / SCALE


def sweep(acct, to, color=""):
    """ส่งเงินทั้งหมดที่มี หักค่า gas"""
    gp = gas_price()                       # ต้องกันเงินไว้เท่า maxFee x gas ส่วนที่จ่ายจริงต่ำกว่านั้น
    gl = gas_for(acct.address, addr(to))
    value = w3.eth.get_balance(acct.address) - gl * gp - (gl * gp) // 5
    return send_wei(acct, to, value, value / 10**18 / SCALE, color, gas=gl)


def new_wallet(label):
    a = Account.create()
    NAMES[a.address] = label
    ACCT[a.address] = a
    if LIVE:
        try:
            old = json.load(open(KEYFILE))
        except Exception:
            old = {}
        old[a.address] = "0x" + a.key.hex().removeprefix("0x")
        with open(KEYFILE, "w") as f:
            json.dump(old, f)
        os.chmod(KEYFILE, 0o600)
    return a


def risk(a):
    try:
        with urllib.request.urlopen(f"{API}/risk/{addr(a)}", timeout=90) as r:
            return json.load(r)
    except Exception:
        return None


def wait_api(timeout=600):
    """รอให้ risk_api อ่านบล็อกล่าสุดครบก่อนถามคะแนน"""
    target, t0 = w3.eth.block_number, time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(f"{API}/api/info", timeout=30) as r:
                if json.load(r).get("next_block", 0) > target:
                    return True
        except Exception:
            pass
        time.sleep(2)
    return False


_scan = {"next": None}


def find_tx(frm, to, since):
    """หาธุรกรรมจริงจาก frm ไป to ที่ลง chain ตั้งแต่บล็อก since"""
    start = max(since, _scan["next"] or since)
    head = w3.eth.block_number
    for b in range(start, head + 1):
        for tx in w3.eth.get_block(b, full_transactions=True).transactions:
            if tx["from"] == frm and tx["to"] == to and tx["value"] > 0:
                return tx
    _scan["next"] = head + 1
    return None


def victim_send(to, units):
    if isinstance(VICTIM_ACCT, str) and not LIVE:
        h = w3.eth.send_transaction({"from": VICTIM, "to": addr(to), "value": int(round(units * SCALE * 10**18))})
        w3.eth.wait_for_transaction_receipt(h)
    elif VICTIM_ACCT is not None and not isinstance(VICTIM_ACCT, str):
        def go():
            tx = {"to": addr(to), "value": int(round(units * SCALE * 10**18)), "gas": gas_for(VICTIM, addr(to)), **fee_params(),
                  "type": 2, "nonce": w3.eth.get_transaction_count(VICTIM, "pending"), "chainId": CHAIN}
            return w3.eth.send_raw_transaction(VICTIM_ACCT.sign_transaction(tx).raw_transaction)
        h = retry(go, "ส่งธุรกรรม")
        retry(lambda: w3.eth.wait_for_transaction_receipt(h, timeout=600), "รอบล็อก")
    else:
        return False
    return True


def your_turn(to, units, how, steps):
    """หยุดเรื่องไว้ ให้คุณส่งเงินจริงจาก MetaMask แล้วอ่านธุรกรรมนั้นจาก chain"""
    to = addr(to)
    since = w3.eth.block_number + 1
    _scan["next"] = None
    can_auto = not (LIVE and isinstance(VICTIM_ACCT, str))
    print(f"\n{BOLD}{Y}┌─ ตาคุณลงมือ {'─' * 52}{X}")
    say(f"{Y}│{X}  ส่ง {BOLD}{fmt(units)}{X} ด้วย {BOLD}{how}{X}")
    say(f"{Y}│{X}  ปลายทาง: {BOLD}{to}{X}")
    for st in steps:
        say(f"{Y}│{X}  {st}")
    if can_auto:
        say(f"{Y}│{X}  {DIM}สคริปต์จะเฝ้า chain รอธุรกรรมของคุณ (พิมพ์ s แล้ว Enter ถ้าจะให้สคริปต์ส่งแทน){X}")
    else:
        say(f"{Y}│{X}  {DIM}สคริปต์จะเฝ้า chain รอธุรกรรมของคุณ บน {CHAIN_NAME} อาจใช้เวลา 10–30 วินาที{X}")
    print(f"{BOLD}{Y}└{'─' * 64}{X}")
    if can_auto and (args.fast or (LIVE and not isinstance(VICTIM_ACCT, str))):
        victim_send(to, units)            # เหยื่อเป็นกระเป๋าที่สคริปต์ถือ key: ส่งให้เลย
    while True:
        tx = find_tx(VICTIM, to, since)
        if tx is not None:
            got = tx["value"] / 10**18 / SCALE
            hx = log_tx(tx["hash"], VICTIM, to, got, Y)
            say(f"  {G}เจอธุรกรรมของคุณบน chain แล้ว เดินเรื่องต่อ{X}")
            return hx, got
        ready, _, _ = select.select([sys.stdin], [], [], 3)
        if ready and sys.stdin.readline().strip().lower() == "s" and can_auto:
            victim_send(to, units)


def scene(n, title, story):
    when = "" if LIVE else f"   {DIM}{now()}{X}"
    print(f"\n{BOLD}{M}{'═' * 70}\n ฉากที่ {n} · {title}{when}\n{BOLD}{M}{'═' * 70}{X}")
    for line in story:
        say(line)
    pause("กด Enter ให้เหตุการณ์เกิดขึ้น")


# ---------------------------------------------------------------- ตัวละคร
USER_NAMES = ["Ploy", "Ton", "Mint", "Bank", "Fah"]
FUNDER = None
if not LIVE:
    acc = w3.eth.accounts
    VICTIM_ACCT = acc[0]                     # บัญชีที่ import ไว้ใน MetaMask
    USERS = acc[1:6]
    COMPANY = acc[6]
    EXCHANGE = acc[9]
else:
    key = os.environ.get("FUNDER_KEY")
    if not key and not args.budget:
        sys.exit(f"{R}ต้องตั้ง FUNDER_KEY เป็น private key ของกระเป๋าแจกเงินบน {CHAIN_NAME} (ห้ามใช้กระเป๋าที่มีเงินจริง){X}")
    FUNDER = Account.from_key(key) if key else None
    if FUNDER and os.path.exists(KEYFILE):
        print(f"\n{BOLD}เจอกระเป๋าตัวละครจากรอบที่แล้ว ดึงเงินที่เหลือกลับกระเป๋าแจกเงินก่อน{X}")
        got = 0
        keys = list(json.load(open(KEYFILE)).values())
        if os.environ.get("VICTIM_KEY") and not args.victim:
            keys.append(os.environ["VICTIM_KEY"])          # เหยื่อของรอบที่แล้วก็คืนด้วย เดี๋ยวแจกใหม่
        for k in keys:
            a = Account.from_key(k)
            b = retry(lambda: w3.eth.get_balance(a.address))
            if b == 0:
                continue
            gp = gas_price()
            gl = gas_for(a.address, FUNDER.address)
            v = b - gl * gp - (gl * gp) // 5
            if v > 0:
                send_wei(a, FUNDER.address, v, v / 10**18 / SCALE, gas=gl)
                got += v
        os.remove(KEYFILE)
        print(f"  ได้คืน {got / 1e18:.6f} ETH · กระเป๋าแจกเงินตอนนี้มี {w3.eth.get_balance(FUNDER.address) / 1e18:.6f} ETH")
    if args.victim:
        VICTIM_ACCT = Web3.to_checksum_address(args.victim)      # MetaMask ของผู้นำเสนอ
    elif os.environ.get("VICTIM_KEY"):
        VICTIM_ACCT = Account.from_key(os.environ["VICTIM_KEY"])
    else:
        VICTIM_ACCT = new_wallet("คุณ (เหยื่อ)")
    USERS = [new_wallet(n).address for n in USER_NAMES]
    COMPANY = new_wallet("บริษัท Siam Dev").address
    EXCHANGE = new_wallet("Exchange ThaiBit").address
VICTIM = addr(VICTIM_ACCT)
NAMES.update({VICTIM: "คุณ (MetaMask)", COMPANY: "บริษัท Siam Dev", EXCHANGE: "Exchange ThaiBit"})
for i, u in enumerate(USERS):
    NAMES[u] = USER_NAMES[i]
if FUNDER:
    NAMES[FUNDER.address] = "บัญชีแจกเงิน"

thief = new_wallet("โจร")
mules = [new_wallet(f"ม้า {i + 1}") for i in range(3)]
mixer = new_wallet("Mixer")
truth = {VICTIM: "victim", COMPANY: "normal", EXCHANGE: "exchange",
         thief.address: "thief", mixer.address: "mixer"}
truth.update({u: "normal" for u in USERS})
truth.update({m.address: "mule" for m in mules})

# ---------------------------------------------------------------- งบประมาณ (live)
FUND = {u: 4.0 for u in USERS}
if USERS:
    FUND[USERS[4]] = 5.0
FUND[COMPANY] = 3.0
script_victim = LIVE and not isinstance(VICTIM_ACCT, str)
if script_victim:
    FUND[VICTIM] = args.stolen + 2.5
N_TX = 90
need_units = sum(FUND.values()) if LIVE else 0
need_gas = N_TX * GAS * gas_price() / 10**18
if args.budget or LIVE:
    print(f"\n{BOLD}งบประมาณบน {CHAIN_NAME}{X}  (1 หน่วยในเรื่อง = {SCALE} ETH จริง, gas ตอนนี้ "
          f"{w3.eth.gas_price / 1e9:.3f} gwei, กันไว้สูงสุด {gas_price() / 1e9:.3f} gwei)")
    print(f"  แจกเงินให้ตัวละคร   {need_units * SCALE:.5f} ETH")
    print(f"  ค่า gas ประมาณ      {need_gas:.5f} ETH  (~{N_TX} ธุรกรรม)")
    if not script_victim and LIVE:
        print(f"  กระเป๋า MetaMask ของคุณต้องมีอย่างน้อย {(args.stolen + 1.2) * SCALE + 0.002:.5f} ETH")
    print(f"  {BOLD}รวมที่กระเป๋าแจกเงินต้องมี ≈ {need_units * SCALE + need_gas:.5f} ETH{X}")
    if fee_units() > 0.1:
        print(f"  {Y}ค่า gas ต่อธุรกรรม = {fee_units():.3f} หน่วย ใหญ่เมื่อเทียบกับก้อนละ 1 หน่วย "
              f"รูปแบบ 'ส่งต่อเกือบหมด' จะเพี้ยน ควรเพิ่ม --scale{X}")
    if args.budget:
        sys.exit(0)

if not LIVE and bal(VICTIM) < args.stolen + 5:
    sys.exit(f"{R}กระเป๋าเหยื่อมีเงินไม่พอ ({bal(VICTIM):.2f} ETH) ปิดแล้วเปิด anvil ใหม่ หรือใช้ --stolen ให้น้อยลง{X}")

START_BLOCK = w3.eth.block_number + 1
SEEDS = ",".join([FUNDER.address, VICTIM]) if FUNDER else ""

print(f"""{BOLD}
   ┌──────────────────────────────────────────────────────────────┐
   │   แฟ้มคดี  ETH-2026-1128  :  ปล้นกระเป๋า MetaMask
   │   {CHAIN_NAME} (chain {CHAIN})  ·  ทุกธุรกรรมในเรื่องนี้ลง chain จริง
   └──────────────────────────────────────────────────────────────┘{X}
 ตัวละคร
   คุณ (MetaMask)    {VICTIM}   ยอดเงิน {bal(VICTIM) * SCALE:,.6f} ETH
   Exchange ThaiBit  {EXCHANGE}
   คนทั่วไป          Ploy, Ton, Mint, Bank, Fah และบริษัท Siam Dev
   ฝ่ายร้าย           ยังไม่มีใครรู้ว่าเป็นใคร
 {DIM}เปิด MetaMask ไว้ข้าง ๆ ด้วย จะเห็นเงินของคุณเปลี่ยนไปตามเรื่อง{X}""")
if LIVE:
    print(f"""
 {BOLD}ค่าที่ risk_api ออนไลน์ต้องใช้ (ตั้งใน Render → Environment ก่อนเริ่มเรื่อง){X}
   SEEDS={SEEDS}
   START_BLOCK={START_BLOCK}
   SCALE={SCALE}
 {DIM}ถ้าตั้งไว้แล้วด้วยกระเป๋าแจกเงินกับเหยื่อชุดเดิม และ START_BLOCK เก่ากว่านี้ ไม่ต้องแก้{X}
 {DIM}API ที่ใช้: {API}{X}""")
pause("กด Enter เพื่อเริ่มเรื่อง")

# ---------------------------------------------------------------- ฉาก 0 (live): แจกเงินตั้งต้น
if LIVE:
    print(f"\n{BOLD}{M}{'═' * 70}\n ก่อนเริ่มเรื่อง · แจกเงินตั้งต้นให้ตัวละคร\n{BOLD}{M}{'═' * 70}{X}")
    if bal(FUNDER.address) * SCALE < need_units * SCALE + need_gas:
        sys.exit(f"{R}กระเป๋าแจกเงินมี {bal(FUNDER.address) * SCALE:.5f} ETH ไม่พอ ขอเพิ่มจาก faucet ก่อน{X}")
    for a, u in FUND.items():
        send(FUNDER, a, u)


def signer(a):
    """บัญชี Anvil ที่ปลดล็อก (Anvil) หรือ key ของกระเป๋าที่สคริปต์สร้าง (live)"""
    return ACCT.get(a, a)


# ---------------------------------------------------------------- ฉาก 1
goto(0, 9)
scene(1, "วันจันทร์ปกติ", [
    "เช้าวันจันทร์ บริษัท Siam Dev จ่ายเงินเดือนพนักงานเป็น ETH คนละเท่ากัน",
    "คนทั่วไปโอนหากันตามปกติ และมีคนฝากเงินเข้า exchange",
    f"{DIM}(ฉากนี้สำคัญ: ของจริงมีธุรกรรมปกติปนอยู่เยอะมาก และบางอย่าง เช่นจ่ายยอดเท่ากันหลายคน ก็หน้าตาคล้ายของโจร){X}",
])
for u in USERS[:4]:
    send(signer(COMPANY), u, 0.5)
for _ in range(6):
    advance(random.uniform(0.5, 3))
    a, b = random.sample(USERS, 2)
    x = round(random.uniform(0.05, 1.2), 4)
    reserve = 3.0 + 4 * fee_units() if a == USERS[4] else 0      # Fah ต้องเหลือเงินฝาก exchange
    if bal(a) > x + 0.3 + reserve:
        send(signer(a), b, x)
advance(2)
send(signer(USERS[4]), EXCHANGE, 3.0)

# ---------------------------------------------------------------- ฉาก 2
goto(0, 22)
scene(2, "ลิงก์ airdrop ปลอม", [
    "คืนวันจันทร์ คุณได้ข้อความใน Discord: \"รับ airdrop ฟรี 500 USDT ยืนยันกระเป๋าที่ลิงก์นี้\"",
    "หน้าเว็บหน้าตาเหมือน MetaMask ทุกอย่าง ขอให้กรอก recovery phrase เพื่อ \"ยืนยันตัวตน\"",
    "หน้าเว็บบอกว่า \"ต้องโอนค่ายืนยันกระเป๋าก่อน แล้วระบบจะคืนให้พร้อม airdrop ภายใน 5 นาที\"",
    f"{R}address ที่เว็บให้มาคือกระเป๋าโจร แต่คุณยังไม่รู้{X}",
])
before = bal(VICTIM)
theft_tx, stolen = your_turn(thief, args.stolen, "ปุ่ม Send ของ MetaMask (ไม่ผ่าน Safe Send)", [
    "1. เปิด MetaMask → Send → วาง address ข้างบน → ใส่จำนวน → Confirm",
    "2. ตอนนี้คุณยังไม่มีระบบเตือน จึงไม่ใช้หน้า Safe Send",
])
say(f"\n  {R}{BOLD}ยอดเงินคุณ: {before * SCALE:,.6f} → {bal(VICTIM) * SCALE:,.6f} ETH{X}")
if LIVE and EXPLORER:
    say(f"  {DIM}ดูกระเป๋าโจรบน Etherscan: {link('address', thief.address)}{X}")
say(f"  {R}5 นาทีผ่านไป ไม่มี airdrop คืน เว็บปลอมหายไปแล้ว{X}")
pause("ดูยอดในแท็บ Home ของ MetaMask แล้วกด Enter")

# ---------------------------------------------------------------- ฉาก 3
goto(1, 8)
scene(3, "แจ้งความ", [
    "เช้าวันอังคาร คุณรู้ตัวว่าโดนขโมย สิ่งเดียวที่คุณมีคือ address ที่เงินถูกโอนไป และเลข tx",
    "บนบล็อกเชนไม่มีชื่อเจ้าของ address แต่ทุกการโอนเปิดให้ทุกคนเห็นตลอดไป",
])
report = {"case": "ETH-2026-1128", "victim": VICTIM, "reported_address": thief.address,
          "theft_tx": theft_tx, "amount_eth": round(stolen * SCALE, 6), "reported_at": now()}
say(f"  {B}ใบแจ้งความ{X}")
for k, v in report.items():
    say(f"    {k:<17} {v}")
say(f"\n  {DIM}ตำรวจรู้ address นี้แค่ address เดียว ต่อจากนี้โจรจะพยายามทำให้เงินหลุดออกจาก address นี้{X}")

# ---------------------------------------------------------------- ฉาก 4
goto(1, 10)
scene(4, "ซอยเงิน (peeling chain)", [
    "โจรรู้ว่า address ของมันถูกแจ้งแล้ว ถ้าโอนก้อนใหญ่ออกทีเดียว จะตามง่าย",
    "มันจึงทยอยซอยเป็นก้อนเล็ก ส่งให้ 'บัญชีม้า' ที่เปิดใหม่ เว้นช่วงหลายชั่วโมง",
    "บางครั้งแทรกโอนเล็ก ๆ ให้คนทั่วไปที่ไม่รู้เรื่อง เพื่อพาคนบริสุทธิ์มาปน",
])
n_peel = random.randint(7, 10)
left = bal(thief.address)
for i in range(n_peel):
    advance(random.uniform(1.5, 4))
    if random.random() < 0.25:
        send(thief, random.choice(USERS), 0.05, Y)
        left -= 0.05
        continue
    amt = round(min(left - 0.5, random.uniform(1.0, 2.5)), 4) if i < n_peel - 1 else None
    m = mules[i % len(mules)]
    if amt is None or amt <= 0:
        sweep(thief, m.address, R)
        break
    send(thief, m.address, amt, R)
    left -= amt
else:
    advance(3)
    sweep(thief, mules[0].address, R)

# ---------------------------------------------------------------- ฉาก 5
goto(2, 9)
scene(5, "ฟอกผ่าน mixer", [
    "ม้าทุกตัวส่งเงินเข้า mixer บริการที่รับเงินจากหลายคนมารวมกองแล้วจ่ายออกใหม่",
    "ในกองเดียวกันมีคนธรรมดาที่แค่อยากเป็นส่วนตัวฝากอยู่ด้วย",
    f"mixer จ่ายออกเป็นก้อนละ {fmt(1)} เท่ากันหมด ไปยังกระเป๋าใหม่ที่ไม่เคยมีประวัติ",
])
privacy = USERS[1:3]
for u in privacy:
    advance(random.uniform(1, 4))
    send(signer(u), mixer.address, 1.2)
for m in mules:
    advance(random.uniform(1, 5))
    sweep(m, mixer.address, R)

say(f"\n  {Y}คุณเพิ่งโดนขโมย เลยอยากย้ายเงินที่เหลือแบบไม่ให้ใครตามได้ เพื่อนแนะนำ mixer ตัวนี้{X}")
say(f"  {DIM}ตอนนี้ใน mixer มีเงินจากม้าของโจรปนอยู่แล้ว ลองให้ Safe Send ตรวจก่อนส่ง{X}")
my_mix_tx, my_mix = your_turn(mixer, 1.2, f"หน้า Safe Send ({API})", [
    "1. วาง address ข้างบนในช่องปลายทาง ใส่จำนวน แล้วกด ตรวจความเสี่ยง",
    "2. ดูว่าระบบให้คะแนน mixer เท่าไร ถ้าโดนล็อก ให้ยืนยันว่าเข้าใจความเสี่ยงแล้วส่งต่อ",
    "3. กด ส่งผ่าน MetaMask → Confirm",
])

advance(6)
for u in privacy:                                     # คืนเงินคนธรรมดาเข้ากระเป๋าใหม่ของเขาเอง
    fresh = new_wallet(f"กระเป๋าใหม่ {NAMES[u]}")
    truth[fresh.address] = "normal"
    send(mixer, fresh.address, 1.0)
send(mixer, VICTIM, round(my_mix * 0.95, 4), Y)       # mixer คืนเงินคุณ หักค่าบริการ 5%
say(f"  {Y}mixer คืนเงินคุณ {fmt(round(my_mix * 0.95, 4))} (หักค่าบริการ 5%) เงินคุณกับเงินโจรเคยอยู่กองเดียวกัน{X}")
cashouts = []
while bal(mixer.address) > 1.0 + 3 * fee_units() + 0.01:   # ที่เหลือคือเงินโจร: จ่ายออกก้อนละ 1 หน่วย
    advance(random.uniform(0.2, 1.5))
    c = new_wallet(f"cashout {len(cashouts) + 1}")
    truth[c.address] = "cashout"
    cashouts.append(c)
    send(mixer, c.address, 1.0, R)
say(f"\n  {Y}เงิน {fmt(round(stolen, 4))} ตอนนี้กระจายอยู่ใน {len(cashouts)} กระเป๋าที่ไม่เคยมีประวัติ "
    f"ไม่มีกระเป๋าไหนรับเงินจาก address ที่ถูกแจ้งโดยตรงเลย{X}")

# ---------------------------------------------------------------- ฉาก 6
held = cashouts[-2:]            # 2 กระเป๋าสุดท้ายเก็บไว้ใช้ฉาก 8
going = cashouts[:-2]
goto(3, 16)
scene(6, "ถอนที่ exchange", [
    "โจรต้องเปลี่ยน ETH เป็นเงินบาท ทางเดียวคือฝากเข้า exchange แล้วขาย",
    "การฝากเกิดบน chain ห้ามไม่ได้ แต่ exchange เลือกได้ว่าจะยอมให้เงินก้อนนั้นถอนออกหรือไม่",
    "ฝ่าย compliance ของ ThaiBit ส่งทุกกระเป๋าที่ฝากเข้ามาไปถามระบบ AI ของเรา (risk_api.py)",
])
deposits = []
for c in going:
    advance(random.uniform(0.2, 0.8))
    sweep(c, EXCHANGE, R)
    deposits.append(c.address)
    if random.random() < 0.3:                       # มีคนธรรมดาฝากปนเข้ามาด้วย
        u = random.choice(USERS)
        x = round(random.uniform(0.3, 2), 3)
        if bal(u) > x + 0.3:
            send(signer(u), EXCHANGE, x)
            deposits.append(u)

print(f"\n  {B}{BOLD}ThaiBit compliance: ตรวจผู้ฝาก {len(set(deposits))} กระเป๋า{X}")
say(f"  {DIM}รอให้ระบบ AI อ่านบล็อกล่าสุดครบ…{X}")
wait_api()
api_ok = risk(EXCHANGE) is not None
if not api_ok:
    say(f"  {R}ต่อ risk_api ไม่ได้ ({API}){X}")
frozen = 0
for a in dict.fromkeys(deposits):
    r = risk(a) if api_ok else None
    if r is None or r.get("score") is None:
        say(f"  {name(a):<18} {DIM}ไม่มีคะแนน{X}")
        continue
    hit = r["score"] >= 0.5
    frozen += hit and truth.get(a) == "cashout"
    tag = f"{R}อายัด{X}" if hit else f"{G}อนุมัติ{X}"
    say(f"  {name(a):<18} risk {r['score']:.2f}  {tag}")
if api_ok:
    say(f"\n  {BOLD}อายัดเงินโจรได้ {frozen} จาก {len(going)} ก้อน{X}  "
        f"{DIM}(ไม่มีกระเป๋าไหนในนี้เคยรับเงินจาก address ที่ถูกแจ้งโดยตรง AI ดูจากรูปแบบและเครือข่ายรอบตัว){X}")

# ---------------------------------------------------------------- ฉาก 7
scene(7, "ห้องนักสืบ: ไล่ทั้งเครือข่าย", [
    "ตำรวจเอา address ที่ถูกแจ้ง ไปให้ระบบช่วยไล่ดูทุก address ที่เกี่ยวข้องในช่วงเกิดเหตุ",
    "เทียบกับเฉลย (ซึ่งเรารู้เพราะเราเป็นคนจัดฉาก ของจริงไม่มีเฉลยแบบนี้)",
])
tp = fp = fn = tn = 0
rows = []
for a, role in truth.items():
    if role in ("victim", "exchange"):
        continue
    r = risk(a) if api_ok else None
    s = None if r is None else r.get("score")
    bad = role in ("thief", "mule", "mixer", "cashout")
    if s is not None:
        hit = s >= 0.5
        tp += hit and bad; fp += hit and not bad; fn += (not hit) and bad; tn += (not hit) and not bad
    rows.append((name(a), role, s, (r or {}).get("reasons", [])))
for n_, role, s, why in rows:
    col = R if role in ("thief", "mule", "mixer", "cashout") else G
    sc = "  -  " if s is None else f"{s:.2f}"
    say(f"  {col}{n_:<22}{X} {role:<9} risk {sc}  {DIM}{'; '.join(why)[:60]}{X}")
if api_ok and tp + fp:
    prec = tp / (tp + fp); rec = tp / max(tp + fn, 1)
    say(f"\n  {BOLD}ชี้ว่าร้าย {tp + fp} · ถูก {tp} · กล่าวหาคนบริสุทธิ์ {fp} · หลุด {fn}{X}"
        f"   precision {prec:.2f} · recall {rec:.2f}")

# ---------------------------------------------------------------- ฉาก 8
bait = held[0] if held else cashouts[-1]
goto(4, 10)
scene(8, "ป้องกัน: เหยื่อรายต่อไป", [
    "เช้าวันศุกร์ โจรยังเหลือเงินในกระเป๋าที่ยังไม่ได้ฝาก exchange มันเปลี่ยนแผน",
    f"มันทักคุณมาในชื่อ 'ทีมกู้เงิน' : \"เราตามเงินคุณเจอแล้ว โอนค่าธรรมเนียม {fmt(2)} มาที่ address นี้ก่อน\"",
    f"    {R}{BOLD}{bait.address}{X}",
    "(หลอกเหยื่อซ้ำแบบนี้เกิดขึ้นจริงบ่อยมาก เรียกว่า recovery scam)",
])
say(f"""  {Y}{BOLD}ลองเองใน Brave:{X}
   1. เปิด {API} แล้วกด เชื่อม MetaMask
   2. วาง address ข้างบนลงช่องปลายทาง ใส่ {fmt(2)} แล้วกดตรวจ
      → ระบบควรขึ้นกรอบแดงและล็อกปุ่มส่ง
   3. เทียบกับ address คนปกติที่ไม่เคยแตะ mixer เช่น Ploy:
      {G}{USERS[0]}{X}
      → ควรส่งผ่าน แล้ว MetaMask เด้งหน้าต่างให้ยืนยัน""")
r = risk(bait.address) if api_ok else None
if r and r.get("score") is not None:
    say(f"\n  {DIM}(ระบบให้ address นี้ risk {r['score']:.2f} · {r.get('level', '')}){X}")
pause("ลองใน Safe Send เสร็จแล้วกด Enter")

# ---------------------------------------------------------------- จบ
meta = {"report": report, "roles": {a: truth[a] for a in truth},
        "names": {a: name(a) for a in truth}, "bait_address": bait.address,
        "normal_example": USERS[0], "cashouts_not_deposited": [c.address for c in held],
        "chain_id": CHAIN, "explorer": EXPLORER, "scale": SCALE, "start_block": START_BLOCK,
        "seeds": SEEDS, "funder": FUNDER.address if FUNDER else None}
if LIVE:   # เก็บ key ของตัวละครไว้ เผื่ออยากเล่นต่อ (testnet เท่านั้น ห้ามใส่เงินจริง)
    meta["testnet_keys"] = {a: ("0x" + k.key.hex().removeprefix("0x")) for a, k in ACCT.items()}
out = "case_live_meta.json" if LIVE else "case_file_meta.json"
json.dump(meta, open(out, "w"), indent=2, ensure_ascii=False)
print(f"""
{BOLD}{M}{'═' * 70}
 ปิดแฟ้มคดี ETH-2026-1128   {DIM}{now()}{X}
{BOLD}{M}{'═' * 70}{X}
  ขโมย {fmt(round(stolen, 4))} → ซอยให้ม้า {len(mules)} ตัว → mixer → กระจาย {len(cashouts)} กระเป๋า → ฝาก exchange {len(going)} ก้อน
  บันทึกบทบาททุก address ไว้ที่ {out}""")
if LIVE:
    print(f"""  ตั้ง REPORTED={thief.address} ใน Render เพื่อให้เหตุผลบอกระยะห่างจาก address ที่ถูกแจ้ง
  ดูเส้นทางเงินทั้งหมดบน Etherscan: {link('address', thief.address)}
""")
else:
    print(f"  {DIM}ทุกธุรกรรมยังอยู่บน Anvil จนกว่าจะปิด anvil{X}\n")
