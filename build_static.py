"""สร้างเว็บแบบไฟล์นิ่งสำหรับ GitHub Pages (ไม่ต้องมีเซิร์ฟเวอร์)

GitHub Actions รันไฟล์นี้ทุก ~10 นาที: อ่านบล็อกใหม่บน Sepolia ต่อจากรอบที่แล้ว
ให้ AI ให้คะแนนทุกกระเป๋าในคดี แล้วเขียนผลเป็น JSON ไว้ใน docs/data/
หน้าเว็บ docs/index.html อ่าน JSON พวกนี้แทนการเรียก risk API

ใช้ตรรกะเดียวกับ risk_api.py ทุกบรรทัด (import มาใช้ตรงๆ ผ่าน Flask test client)
"""
import json
import os
import re
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "docs", "data")
os.makedirs(OUT, exist_ok=True)
os.environ["NO_THREAD"] = "1"
os.environ.setdefault("SNAPSHOT", os.path.join("docs", "data", "state.json"))

import risk_api as R  # noqa: E402

for i in range(5):                                   # RPC สาธารณะสะดุดบ้าง ลองใหม่
    try:
        R.sync_once()
        break
    except Exception as e:
        print("sync สะดุด:", e)
        time.sleep(10)

c = R.app.test_client()
graph = c.get("/api/graph").get_json()          # ให้คะแนนก่อน info จะได้นับกระเป๋าถูก
info = c.get("/api/info").get_json()
info["generated_at"] = int(time.time())
info["static"] = True
risk = {}
for n in graph["nodes"]:
    d = c.get(f"/risk/{n['address']}").get_json()
    risk[n["address"].lower()] = {k: d[k] for k in ("address", "known", "score", "level", "reasons")}


def dump(name, obj):
    with open(os.path.join(OUT, name), "w") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------- เขียนคะแนนขึ้น RiskOracle บน chain
CFG = os.path.join(HERE, "oracle.json")
onchain = {}
if os.path.exists(CFG):
    oc = json.load(open(CFG))
    info["oracle"] = oc
    try:
        onchain = json.load(open(os.path.join(OUT, "onchain.json")))
    except Exception:
        onchain = {}
    raw = os.environ.get("ORACLE_KEY", "")
    m = re.search(r"(?:0x)?([0-9a-fA-F]{64})", raw)        # ทนกรณีวางมามีช่องว่าง/ขึ้นบรรทัด/ข้อความอื่นติดมา
    key = "0x" + m.group(1) if m else ""
    if raw and not key:
        print(f"ORACLE_KEY ไม่ใช่ private key ที่ถูกรูปแบบ (ยาว {len(raw)} ตัวอักษร) ข้ามการเขียนขึ้น chain รอบนี้")
    acct = None
    if key:
        from eth_account import Account
        acct = Account.from_key(key)
        if acct.address != oc["updater"]:
            print(f"ORACLE_KEY เป็นของ {acct.address} แต่ updater ใน oracle.json คือ {oc['updater']} ข้ามการเขียนขึ้น chain")
            acct = None
    if acct:
        w3 = R.w3
        O = w3.eth.contract(address=oc["oracle"], abi=json.load(open(os.path.join(HERE, "contracts.json")))["RiskOracle"]["abi"])
        todo = [(d["address"], int(round(d["score"] * 10000))) for d in risk.values() if d["known"] and d["score"] is not None]
        todo = [(a, s) for a, s in todo if abs(s - onchain.get(a, -10**6)) >= 100]    # เปลี่ยนตั้งแต่ 0.01 ขึ้นไป
        gone = [a for a, s in onchain.items() if a.lower() not in risk and s != 0]       # ไม่อยู่ในคดีแล้ว → ล้างเป็น 0
        todo += [(a, 0) for a in gone]
        for i in range(0, len(todo), 40):
            batch = todo[i:i + 40]
            try:
                base = w3.eth.get_block("latest")["baseFeePerGas"]
                tip = min(w3.eth.max_priority_fee, 1_500_000_000)
                tx = O.functions.setScores([a for a, _ in batch], [s for _, s in batch]).build_transaction({
                    "from": acct.address, "chainId": 11155111, "type": 2,
                    "maxFeePerGas": 2 * base + tip, "maxPriorityFeePerGas": tip,
                    "nonce": w3.eth.get_transaction_count(acct.address, "pending")})
                tx["gas"] = int(w3.eth.estimate_gas(tx) * 1.25)
                h = w3.eth.send_raw_transaction(acct.sign_transaction(tx).raw_transaction)
                r = w3.eth.wait_for_transaction_receipt(h, timeout=300)
                if r.status == 1:
                    onchain.update(dict(batch))
                    print(f"เขียนคะแนน {len(batch)} กระเป๋าขึ้น chain: {h.hex()}")
                else:
                    print("setScores fail:", h.hex())
            except Exception as e:                 # ไม่ให้ทั้งรอบล้มเพราะ chain สะดุด รอบหน้าค่อยเขียนใหม่
                print("เขียนขึ้น chain ไม่สำเร็จ:", e)
                break
    info["onchain_count"] = len(onchain)
    dump_later = True
else:
    dump_later = False

dump("info.json", info)
if dump_later:
    dump("onchain.json", onchain)
    dump("oracle.json", json.load(open(CFG)))
dump("graph.json", graph)
dump("risk.json", risk)
dump("state.json", c.get("/api/snapshot").get_json())

# หน้าเว็บ: ใช้ safe_send.html ตัวเดียวกัน เปลี่ยนแค่ที่อ่านข้อมูล
html = open(os.path.join(HERE, "safe_send.html"), encoding="utf-8").read()
html = html.replace('fetch("api/info")', 'fetch("data/info.json?t=" + Date.now())')
html = html.replace('fetch("api/graph")', 'fetch("data/graph.json?t=" + Date.now())')
html = html.replace("const r = await fetch(`risk/${to}`);\n    const d = await r.json();\n    if (!r.ok) throw new Error(d.error || r.status);",
                    "const d = await staticRisk(to);")
html = html.replace("const log = t =>", """async function staticRisk(to) {
  if (!/^0x[0-9a-fA-F]{40}$/.test(to)) throw new Error("address ไม่ถูกต้อง");
  const all = await (await fetch("data/risk.json?t=" + Date.now())).json();
  return all[to.toLowerCase()] || { address: to, known: false, score: null, level: "ไม่มีข้อมูล",
    reasons: ["ยังไม่มีประวัติธุรกรรมในคดีที่ระบบติดตาม (ธุรกรรมใหม่ใช้เวลาราว 10–20 นาทีกว่าจะขึ้น)"] };
}
const log = t =>""", 1)
html = re.sub(r'(\$\("net"\)\.textContent = `[^`]*`)',
              lambda m: m.group(1) + " + ` · อัปเดต ${new Date(info.generated_at*1000).toLocaleTimeString('th-TH')}`", html, count=1)
# ---- ส่วนที่ใช้ contract บน Sepolia (ทำงานเมื่อมี oracle.json)
html = html.replace("const d = await staticRisk(to);", "const d = await staticRisk(to);\n    await onchainRisk(d, to);")
html = html.replace("params: [{ from: account, to: checked.to, value }]", "params: [sendParams(value)]")
html = html.replace('<p id="log"></p>', """<p id="log"></p>

  <div class="card" id="chainCard" style="display:none">
    <h2 style="margin-top:0">คะแนนอยู่บน chain</h2>
    <p>คะแนน AI ทุกกระเป๋าถูกเขียนไว้ใน smart contract <b>RiskOracle</b> บน Sepolia ใครก็อ่านได้ด้วย <span class="mono">riskOf(address)</span> ไม่ต้องผ่านเว็บนี้
    ส่วนการโอนจากหน้านี้วิ่งผ่าน contract <b>SafeSend</b> ซึ่งปฏิเสธเองบน chain ถ้าปลายทางคะแนนตั้งแต่ 0.50 และหักค่าธรรมเนียม 0.3%</p>
    <p id="chainInfo" class="mono"></p>
  </div>""", 1)
html = html.replace("const log = t =>", """const RPC_PUBLIC = "https://ethereum-sepolia-rpc.publicnode.com";
const pad = a => a.toLowerCase().replace(/^0x/, "").padStart(64, "0");
async function ethCall(to, data) {
  const body = { jsonrpc: "2.0", id: 1, method: "eth_call", params: [{ to, data }, "latest"] };
  const r = await (await fetch(RPC_PUBLIC, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) })).json();
  if (r.error) throw new Error(r.error.message);
  return r.result;
}
async function onchainRisk(d, to) {
  if (!info.oracle) return;
  try {
    const res = await ethCall(info.oracle.oracle, "0x9192724e" + pad(to));
    const w = i => BigInt("0x" + res.slice(2 + 64 * i, 2 + 64 * (i + 1)));
    const known = w(2) === 1n;
    if (known) {
      const s = Number(w(0)) / 10000, t = new Date(Number(w(1)) * 1000);
      d.score = s; d.known = true;
      d.level = s >= 0.5 ? "เสี่ยงสูง" : s >= 0.2 ? "น่าสงสัย" : "ต่ำ";
      d.reasons = [...(d.reasons || []), `คะแนนนี้อ่านจาก RiskOracle บน chain (บันทึกเมื่อ ${t.toLocaleString("th-TH")})`];
    } else if (d.known) {
      d.reasons = [...d.reasons, "คะแนนนี้ยังไม่ขึ้น chain (รอบถัดไปจะเขียนขึ้น) SafeSend จึงยังไม่บล็อก"];
    }
  } catch (e) { d.reasons = [...(d.reasons || []), "อ่าน RiskOracle บน chain ไม่ได้ตอนนี้: " + (e.message || e)]; }
}
function sendParams(value) {
  if (info.oracle && checked && !checked.risky)
    return { from: account, to: info.oracle.safesend, value, data: "0x3e58c58c" + pad(checked.to) };
  return { from: account, to: checked.to, value };
}
async function loadChain() {
  if (!info.oracle) return;
  $("chainCard").style.display = "block";
  let fees = "-", n = "-", tracked = "-";
  try {
    fees = (Number(BigInt(await ethCall(info.oracle.safesend, "0x13114a9d"))) / 1e18).toFixed(6);
    n = Number(BigInt(await ethCall(info.oracle.safesend, "0xab5e28c5")));
    tracked = Number(BigInt(await ethCall(info.oracle.oracle, "0x9dea1c44")));
  } catch (e) {}
  const c = $("chainInfo"); c.innerHTML = "";
  const line = (label, node) => { const div = document.createElement("div"); div.append(label, node); c.appendChild(div); };
  line("RiskOracle: ", linkTo("address", info.oracle.oracle, info.oracle.oracle));
  line("SafeSend: ", linkTo("address", info.oracle.safesend, info.oracle.safesend));
  line(`กระเป๋าที่มีคะแนนบน chain ${tracked} · โอนผ่าน SafeSend แล้ว ${n} ครั้ง · ค่าธรรมเนียมสะสม ${fees} ETH`, document.createTextNode(""));
}
setTimeout(loadChain, 1500);
const log = t =>""", 1)
assert "staticRisk(to)" in html and "data/info.json" in html and "onchainRisk(d, to)" in html and "sendParams(value)" in html
with open(os.path.join(HERE, "docs", "index.html"), "w", encoding="utf-8") as f:
    f.write(html)
open(os.path.join(HERE, "docs", ".nojekyll"), "w").close()
print(f"บล็อก {info['head']} · ธุรกรรม {info['txs']} · กระเป๋า {info['addresses']}")
