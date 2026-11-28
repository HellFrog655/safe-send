# เอา Safe Send ขึ้นออนไลน์บน Sepolia

ระบบเหมือนในเครื่องทุกอย่าง แค่ย้ายบล็อกเชนจาก Anvil ไป Sepolia (testnet สาธารณะ ดูได้บน sepolia.etherscan.io)
และย้าย `risk_api.py` + หน้า Safe Send ไปไว้บน Render ใครมีลิงก์ก็เปิดได้

## 1. เตรียมกระเป๋า 2 ใบใน MetaMask (เครือข่าย Sepolia)
- **กระเป๋าแจกเงิน (funder)**: สร้างบัญชีใหม่ → Account details → Show private key → เก็บไว้เป็น `FUNDER_KEY`
- **กระเป๋าเหยื่อ**: บัญชีที่คุณใช้เล่นเป็นเหยื่อตอนพรีเซนต์
- ห้ามใช้กระเป๋าที่มีเงินจริง และห้ามใช้ key ของ Anvil บน Sepolia

## 2. ขอ Sepolia ETH จาก faucet
- กระเป๋าแจกเงินต้องมีประมาณ 0.1 ETH (เช็กตัวเลขจริงด้วย `python3 case_file.py --live --rpc <RPC> --budget`)
- กระเป๋าเหยื่อต้องมีประมาณ 0.04 ETH

## 3. Alchemy
สมัคร → Create app → เลือก Ethereum Sepolia → คัดลอก HTTPS URL (หน้าตา `https://eth-sepolia.g.alchemy.com/v2/xxxx`) = `RPC`

## 4. GitHub
สร้าง repo ใหม่ (เช่น `safe-send`) แล้ว push ไฟล์ในโฟลเดอร์นี้ขึ้นไป

## 5. Render
New → Blueprint → เลือก repo → ใส่ค่า
- `RPC` = URL จาก Alchemy
- `SEEDS` = `<address กระเป๋าแจกเงิน>,<address กระเป๋าเหยื่อ>`
- `START_BLOCK` = เลขบล็อกล่าสุดของ Sepolia ตอนนี้ (ดูที่ sepolia.etherscan.io)
- `SCALE` = `0.002`
รอ deploy เสร็จ จะได้ลิงก์ `https://safe-send-xxxx.onrender.com`

## 6. เล่นคดีบน Sepolia (รันจากเครื่อง Arch)
```bash
cd ~/Downloads/Block/ETH/eth_lab && source .venv/bin/activate
export FUNDER_KEY=0x...            # key ของกระเป๋าแจกเงิน
python3 -u case_file.py --live --rpc "https://eth-sepolia.g.alchemy.com/v2/xxxx" \
    --api https://safe-send-xxxx.onrender.com --victim <address กระเป๋าเหยื่อ> | tee case_sepolia.log
```
- ทุกธุรกรรมต้องรอบล็อก (~12 วินาที) คดีหนึ่งใช้ราว 15–25 นาที ให้เล่นไว้ก่อนวันพรีเซนต์
- ในจังหวะ "ตาคุณลงมือ" ให้ส่งจาก MetaMask บน Sepolia ตามยอดที่กรอบบอก
- ทุกธุรกรรมมีลิงก์ Etherscan พิมพ์ไว้ให้

## 7. หลังเล่นจบ
- ใส่ `REPORTED=<address โจร>` ใน Render (สคริปต์พิมพ์ให้ตอนจบ)
- บันทึกสถานะไว้กันเซิร์ฟเวอร์ลืมตอนหลับ แล้ว push ขึ้น GitHub:
```bash
curl https://safe-send-xxxx.onrender.com/api/snapshot > case_snapshot.json
git add case_snapshot.json && git commit -m "case snapshot" && git push
```

## ตอนพรีเซนต์
- Render แบบฟรีจะหลับเมื่อไม่มีคนใช้ 15 นาที ให้เปิดลิงก์ก่อนพรีเซนต์ราว 1 นาทีเพื่อปลุก
- คนฟังเปิดลิงก์จากมือถือได้เลย ดูรายการกระเป๋า กดตรวจ และกดลิงก์ Etherscan ได้
- ถ้าจะลองส่งเงินจากมือถือ ให้เปิดลิงก์ในเบราว์เซอร์ของแอป MetaMask และสลับเครือข่ายเป็น Sepolia
