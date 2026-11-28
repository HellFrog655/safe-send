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


dump("info.json", info)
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
assert "staticRisk(to)" in html and "data/info.json" in html
with open(os.path.join(HERE, "docs", "index.html"), "w", encoding="utf-8") as f:
    f.write(html)
open(os.path.join(HERE, "docs", ".nojekyll"), "w").close()
print(f"บล็อก {info['head']} · ธุรกรรม {info['txs']} · กระเป๋า {info['addresses']}")
