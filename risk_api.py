"""
Risk API: ให้คะแนนความเสี่ยงของ address จาก chain สด (Anvil หรือ Sepolia)
------------------------------------------------------------------------
ใช้ในเครื่อง (Anvil):   python3 risk_api.py            แล้วเปิด http://localhost:5000
ใช้ออนไลน์ (Sepolia):  ตั้ง env แล้วรันด้วย gunicorn (ดู DEPLOY.md)

API
  GET /risk/<address>  -> {"score": 0-1, "level": "...", "reasons": [...]}
  GET /api/info        -> chain, explorer, สถานะการ sync, ขนาดกราฟ
  GET /api/graph       -> โหนด (address + คะแนน) และเส้นโอนเงินทั้งหมดที่ระบบเห็น

env
  RPC          URL ของ node (ค่าเริ่มต้น http://127.0.0.1:8545)
  START_BLOCK  บล็อกแรกที่อ่าน (บน Sepolia ตั้งเป็นบล็อกก่อนเริ่มคดี)
  SEEDS        address ต้นทางของคดี คั่นด้วย , (บัญชีแจกเงิน + เหยื่อ) ถ้าตั้งไว้
               ระบบจะเก็บเฉพาะธุรกรรมที่เงินไหลออกจากกลุ่มนี้ ไม่ปนธุรกรรมของคนอื่นบน Sepolia
  SCALE        คดีบน Sepolia ใช้ยอดเงินย่อส่วน (เช่น 0.01) API จะหารกลับ ให้โมเดลเห็นขนาดเดียวกับตอนฝึก
  REPORTED     address ที่เหยื่อแจ้ง (ใช้อธิบายเหตุผลเท่านั้น ไม่ใช้ให้คะแนน)
  EXPLORER     URL ของ block explorer (Sepolia ตั้งให้อัตโนมัติ)
  POLL         วินาทีระหว่างการอ่านบล็อกใหม่ (ค่าเริ่มต้น 6)

ทุกครั้งที่มีธุรกรรมใหม่ จะสร้างกราฟ address ใหม่แล้วให้โมเดลโหมด D (ไม่ต้องมีใครแจ้ง) ใน eth_model.pkl ให้คะแนน
"""
import glob
import json
import math
import os
import pickle
import threading
import time

import pandas as pd
from flask import Flask, jsonify, send_from_directory
from web3 import Web3

from eth_detect import build

HERE = os.path.dirname(os.path.abspath(__file__))
RPC = os.environ.get("RPC", "http://127.0.0.1:8545")
START_BLOCK = int(os.environ.get("START_BLOCK", "0"))
SCALE = float(os.environ.get("SCALE", "1"))
POLL = float(os.environ.get("POLL", "6"))
SEEDS = {Web3.to_checksum_address(a.strip()) for a in os.environ.get("SEEDS", "").split(",") if a.strip()}
# address ของระบบเอง (updater, contract) ไม่ใช่ส่วนของคดี ไม่เอาเข้ากราฟ
IGNORE = {Web3.to_checksum_address(a.strip()) for a in os.environ.get("IGNORE", "").split(",") if a.strip()}
REPORTED = [Web3.to_checksum_address(a.strip()) for a in os.environ.get("REPORTED", "").split(",") if a.strip()]
SNAPSHOT = os.path.join(HERE, os.environ.get("SNAPSHOT", "case_snapshot.json"))
EXPLORERS = {11155111: "https://sepolia.etherscan.io", 17000: "https://holesky.etherscan.io", 1: "https://etherscan.io"}

w3 = Web3(Web3.HTTPProvider(RPC, request_kwargs={"timeout": 30}))
MODEL = pickle.load(open(os.path.join(HERE, "eth_model.pkl"), "rb"))["model"]
app = Flask(__name__)

state = {"next_block": START_BLOCK, "head": None, "rows": [], "core": set(SEEDS), "leaf": set(),
         "scored_n": -1, "F": None, "score": {}, "error": None, "chain_id": None, "synced_at": None}
lock = threading.Lock()


def load_snapshot():
    """เซิร์ฟเวอร์ฟรีหลับแล้วตื่นใหม่จะลืมทุกอย่าง: โหลดธุรกรรมของคดีที่บันทึกไว้ แล้วอ่านต่อจากบล็อกถัดไป"""
    if not (SEEDS and os.path.exists(SNAPSHOT)):
        return
    snap = json.load(open(SNAPSHOT))
    if set(snap.get("seeds", [])) != SEEDS or snap.get("start_block") != START_BLOCK:
        return                            # เป็นของคดีชุดอื่น
    state.update(rows=snap["rows"], next_block=snap["next_block"],
                 core=set(snap["core"]), leaf=set(snap["leaf"]))


load_snapshot()
sync_lock = threading.Lock()
score_lock = threading.Lock()


def reported_addresses():
    if REPORTED:
        return REPORTED
    return [json.load(open(p))["reported_address"] for p in glob.glob(os.path.join(HERE, "eth_run*_meta.json"))]


def keep(frm, to):
    """เลือกธุรกรรมที่เกี่ยวกับคดี: เงินที่ไหลออกจากกลุ่มต้นทาง (core) และคนนอกที่โอนเข้ามาหา core"""
    if frm in IGNORE or to in IGNORE:
        return False
    if not SEEDS:
        return True                       # Anvil ในเครื่อง: ทุกธุรกรรมเป็นของแล็บ
    core = state["core"]
    if frm in core:
        core.add(to)                      # เงินไหลต่อ -> ปลายทางเข้ากลุ่มคดี
        return True
    if to in core:
        state["leaf"].add(frm)            # คนนอกโอนเข้ามา: เก็บไว้ให้คะแนน แต่ไม่ขยายกลุ่มจากเขา
        return True
    return False


def sync_once():
    head = w3.eth.block_number
    if state["chain_id"] is None:
        state["chain_id"] = w3.eth.chain_id
    b = state["next_block"]
    while b <= head:
        blk = w3.eth.get_block(b, full_transactions=True)
        new = []
        for tx in blk.transactions:
            to = tx["to"]
            if to is None:
                continue
            frm = Web3.to_checksum_address(tx["from"])
            to = Web3.to_checksum_address(to)
            if keep(frm, to):
                new.append([tx["hash"].hex(), b, frm, to, tx["value"] / 1e18])
        with lock:
            state["rows"].extend(new)
            state["next_block"] = b + 1
        b += 1
    state["head"] = head
    state["synced_at"] = time.time()


def sync_guarded():
    with sync_lock:
        sync_once()


def catch_up():
    """ก่อนตอบคำถาม อ่านบล็อกล่าสุดที่ยังค้าง (ถ้าค้างไม่มาก) คะแนนจะได้ทันธุรกรรมที่เพิ่งเกิด"""
    try:
        if w3.eth.block_number - state["next_block"] < 20:
            sync_guarded()
    except Exception as e:
        state["error"] = f"{type(e).__name__}: {e}"[:300]


def sync_loop():
    while True:
        try:
            sync_guarded()
            state["error"] = None
        except Exception as e:            # node ช้าหรือหลุด: ลองใหม่รอบหน้า
            state["error"] = f"{type(e).__name__}: {e}"[:300]
        time.sleep(POLL)


def scored():
    """สร้างกราฟและให้คะแนนใหม่เมื่อมีธุรกรรมเพิ่ม"""
    catch_up()
    with lock:
        rows = [r for r in state["rows"] if r[2] not in IGNORE and r[3] not in IGNORE]
    with score_lock:
        return _rescore(rows)


def _rescore(rows):
    if len(rows) != state["scored_n"]:
        if rows:
            txs = pd.DataFrame(rows, columns=["hash", "block", "from", "to", "value_eth"])
            txs["value_eth"] = txs["value_eth"] / SCALE
            if SEEDS:
                # บน Sepolia หนึ่งบล็อกมีหลายธุรกรรมและออกทุก 12 วินาที ส่วนตอนฝึกบน Anvil หนึ่งธุรกรรมคือหนึ่งบล็อก
                # จึงใช้ลำดับของธุรกรรมในคดีแทนเลขบล็อก ให้ feature ด้านเวลา (life, delay) อยู่ในหน่วยเดียวกับตอนฝึก
                txs["block"] = range(len(txs))
            F, X = build(txs, reported_addresses(), use_taint=False)
            score = dict(zip(F.address, MODEL.predict_proba(X)[:, 1]))
            state.update(F=F.set_index("address"), score=score)
        state["scored_n"] = len(rows)
    return state["F"], state["score"]


def reasons(row):
    out = []
    if row.eq_out >= 3:
        out.append(f"จ่ายเงินออกยอดเท่ากัน {int(row.eq_out)} ครั้ง (คล้าย mixer)")
    if row.n_in <= 2 and row.n_out >= 1 and row.pass_ratio > 0.9:
        out.append("รับเงินแล้วส่งต่อเกือบทั้งหมด (คล้ายบัญชีม้า)")
    if row.taint > 0:
        hops = round(math.log(row.taint) / math.log(0.85)) if row.taint < 1 else 0
        out.append("เป็น address ที่ถูกแจ้งเอง" if hops == 0 else f"รับเงินต่อจาก address ที่ถูกแจ้ง {hops} ทอด")
    if not out:
        out.append(f"รับเงิน {int(row.n_in)} ครั้ง ส่งออก {int(row.n_out)} ครั้ง ไม่พบรูปแบบเด่น")
    return out


def level(s):
    return "เสี่ยงสูง" if s >= 0.5 else ("น่าสงสัย" if s >= 0.2 else "ต่ำ")


@app.after_request
def cors(resp):  # ให้ MetaMask Snap และหน้าเว็บจากโดเมนอื่นเรียกได้
    resp.headers["Access-Control-Allow-Origin"] = "*"
    return resp


@app.get("/risk/<address>")
def risk(address):
    t0 = time.time()
    if not Web3.is_address(address):
        return jsonify(error="address ไม่ถูกต้อง"), 400
    a = Web3.to_checksum_address(address)
    F, score = scored()
    if a not in score:
        return jsonify(address=a, known=False, score=None, level="ไม่มีข้อมูล",
                       reasons=["ไม่มีประวัติธุรกรรมในคดีที่ระบบติดตาม" if SEEDS else "ไม่มีประวัติธุรกรรมบน chain นี้"])
    s = float(score[a])
    return jsonify(address=a, known=True, score=round(s, 2), level=level(s), reasons=reasons(F.loc[a]),
                   chain_id=state["chain_id"], block=state["head"], ms=int((time.time() - t0) * 1000))


@app.get("/api/info")
def info():
    cid = state["chain_id"]
    return jsonify(chain_id=cid, explorer=os.environ.get("EXPLORER", EXPLORERS.get(cid, "")),
                   head=state["head"], next_block=state["next_block"], start_block=START_BLOCK,
                   txs=len(state["rows"]), addresses=len(state["score"]), live=bool(SEEDS), scale=SCALE,
                   synced_ago=None if state["synced_at"] is None else round(time.time() - state["synced_at"], 1),
                   error=state["error"])


@app.get("/api/graph")
def graph():
    F, score = scored()
    with lock:
        rows = [r for r in state["rows"] if r[2] not in IGNORE and r[3] not in IGNORE]
    # คนนอกที่แค่โอนเข้ากระเป๋าต้นทาง (เช่น faucet ที่เติมเงินให้กระเป๋าแจกเงิน) ไม่เกี่ยวกับคดี ไม่ต้องแสดง
    touches = {}
    for _, _, f, t, _ in rows:
        touches.setdefault(f, set()).add(t)
        touches.setdefault(t, set()).add(f)
    hide = {a for a in state["leaf"] if touches.get(a, set()) <= SEEDS}
    nodes = [{"address": a, "score": round(float(s), 2), "level": level(float(s)),
              "n_in": int(F.loc[a].n_in), "n_out": int(F.loc[a].n_out), "seed": a in SEEDS}
             for a, s in score.items() if a not in hide]
    edges = [{"hash": h if h.startswith("0x") else "0x" + h, "block": b, "from": f, "to": t,
              "eth": v, "units": round(v / SCALE, 6)} for h, b, f, t, v in rows if f not in hide and t not in hide]
    return jsonify(nodes=sorted(nodes, key=lambda n: -n["score"]), edges=edges)


@app.get("/api/snapshot")
def snapshot():
    """บันทึกสถานะไว้ใส่ใน repo: curl https://<ชื่อ>.onrender.com/api/snapshot > case_snapshot.json"""
    with lock:
        return jsonify(seeds=sorted(SEEDS), start_block=START_BLOCK, next_block=state["next_block"],
                       rows=state["rows"], core=sorted(state["core"]), leaf=sorted(state["leaf"]))


@app.get("/")
def page():
    return send_from_directory(HERE, "safe_send.html")


if os.environ.get("NO_THREAD") != "1":       # build_static.py ใช้ฟังก์ชันเดียวกันแบบไม่ต้องมีตัวอ่านเบื้องหลัง
    threading.Thread(target=sync_loop, daemon=True).start()

if __name__ == "__main__":
    assert w3.is_connected(), f"ต่อ {RPC} ไม่ได้"
    time.sleep(0.5)
    print(f"chain id {w3.eth.chain_id} · เปิด http://localhost:{os.environ.get('PORT', 5000)}")
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5000)))
