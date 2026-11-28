// MetaMask Snap: แสดงคะแนนความเสี่ยงของ address ปลายทางในหน้ายืนยันธุรกรรม
// วางไฟล์นี้แทน packages/snap/src/index.tsx ในโปรเจกต์ที่สร้างจาก `npx @metamask/create-snap`
import type { OnTransactionHandler } from '@metamask/snaps-sdk';
import { Box, Heading, Text, Bold, Divider } from '@metamask/snaps-sdk/jsx';

const API = 'http://localhost:5000/risk/';

type Risk = { known: boolean; score: number | null; level: string; reasons: string[] };

export const onTransaction: OnTransactionHandler = async ({ transaction }) => {
  const to = transaction.to as string | undefined;
  if (!to) {
    return { content: <Box><Text>ธุรกรรมนี้ไม่มี address ปลายทาง (เช่น deploy contract)</Text></Box> };
  }
  try {
    const res = await fetch(API + to);
    const r = (await res.json()) as Risk;
    const head = r.score === null ? r.level : `${r.level} · ${r.score.toFixed(2)}`;
    return {
      content: (
        <Box>
          <Heading>{head}</Heading>
          <Text>ปลายทาง: <Bold>{to}</Bold></Text>
          <Divider />
          {r.reasons.map((t) => <Text>• {t}</Text>)}
        </Box>
      ),
      // ใน MetaMask Flask ระดับ critical จะขึ้นหน้าต่างเตือนก่อนกดยืนยัน
      ...(r.score !== null && r.score >= 0.5 ? { severity: 'critical' as const } : {}),
    };
  } catch (e) {
    return { content: <Box><Text>ติดต่อ risk API ที่ localhost:5000 ไม่ได้</Text></Box> };
  }
};
