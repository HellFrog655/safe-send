"""
ตรวจจับ address ของเครือข่ายคนร้ายบน Ethereum (กราฟ address -> address)
--------------------------------------------------------------------------
ใช้:  python3 eth_detect.py --train 1 2 3 4 5 6 7 8 9 --test 10
ได้:  ตารางเทียบ 4 วิธี, eth_run10_scores.csv, eth_run10_graph.png และ eth_model.pkl (ให้ risk_api.py ใช้)

A) กฎพฤติกรรม   B) ไล่ตามเงินจาก address ที่ถูกแจ้ง
C) AI + เคสที่แจ้ง   D) AI ไม่มีใครแจ้ง (โหมดที่ MetaMask ใช้)
"""
import argparse
import json
import pickle
from collections import defaultdict, deque

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import f1_score, precision_score, recall_score

OWN = ["n_in", "n_out", "total_in", "total_out", "uniq_in", "uniq_out", "mean_in", "mean_out",
       "eq_out", "round_out", "pass_ratio", "life", "delay"]


def address_features(txs):
    """feature ต่อ address จากรายการโอน (ไม่ต้องรู้เฉลย ใช้ได้กับ chain สด)"""
    g_in, g_out = defaultdict(list), defaultdict(list)
    for r in txs.itertuples():
        g_out[r._3].append((r.to, r.value_eth, r.block))
        g_in[r.to].append((r._3, r.value_eth, r.block))
    addrs = sorted(set(g_in) | set(g_out))
    rows = []
    for a in addrs:
        i, o = g_in[a], g_out[a]
        vin = [v for _, v, _ in i]
        vout = [v for _, v, _ in o]
        cnt = defaultdict(int)
        for v in vout:
            cnt[round(v, 6)] += 1
        blocks = [b for _, _, b in i] + [b for _, _, b in o]
        first_in = min((b for _, _, b in i), default=None)
        first_out = min((b for _, _, b in o), default=None)
        rows.append({
            "address": a, "n_in": len(i), "n_out": len(o),
            "total_in": sum(vin), "total_out": sum(vout),
            "uniq_in": len({s for s, _, _ in i}), "uniq_out": len({d for d, _, _ in o}),
            "mean_in": np.mean(vin) if vin else 0, "mean_out": np.mean(vout) if vout else 0,
            "eq_out": max(cnt.values(), default=0),
            "round_out": sum(abs(v * 100 - round(v * 100)) < 1e-6 for v in vout),
            "pass_ratio": min(sum(vout) / sum(vin), 2) if vin and sum(vin) > 0 else 0,
            "life": max(blocks) - min(blocks),
            "delay": (first_out - first_in) if first_in is not None and first_out is not None else -1,
        })
    return pd.DataFrame(rows)


def neighbours(txs, addrs):
    idx = {a: k for k, a in enumerate(addrs)}
    nbr = defaultdict(set)
    children = defaultdict(set)
    for r in txs.itertuples():
        s, d = idx[r._3], idx[r.to]
        nbr[s].add(d)
        nbr[d].add(s)
        children[r._3].add(r.to)
    return nbr, children


def taint(addrs, children, reported, decay=0.85):
    score = {a: 1.0 for a in reported}
    q = deque(reported)
    while q:
        t = q.popleft()
        for c in children[t]:
            v = score[t] * decay
            if v > score.get(c, 0):
                score[c] = v
                q.append(c)
    return np.array([score.get(a, 0.0) for a in addrs])


def rule_score(F):
    mixer_like = (F.eq_out >= 3).astype(float)
    pass_through = ((F.n_in <= 2) & (F.n_out >= 1) & (F.pass_ratio > 0.9)).astype(float)
    return np.clip((0.8 * mixer_like + 0.6 * pass_through).to_numpy(), 0, 1)


def build(txs, reported=None, use_taint=True):
    """คืน (ตาราง feature, เมทริกซ์ X) ใช้ร่วมกันทั้งตอนฝึกและใน risk_api.py"""
    F = address_features(txs)
    addrs = list(F.address)
    nbr, children = neighbours(txs, addrs)
    X = F[OWN].astype(float).to_numpy()
    X = np.hstack([np.log1p(np.abs(X)) * np.sign(X), rule_score(F)[:, None]])

    def agg(M):
        out = np.zeros_like(M)
        for k in range(len(M)):
            if nbr[k]:
                out[k] = M[list(nbr[k])].mean(0)
        return out

    H1 = agg(X)
    H2 = agg(H1)
    deg = np.array([len(nbr[k]) for k in range(len(addrs))])[:, None]
    feats = [X, H1, H2, np.log1p(deg)]
    F["taint"] = taint(addrs, children, reported or [])
    if use_taint:
        feats.append(F[["taint"]].to_numpy())
    return F, np.hstack(feats)


def load(run):
    txs = pd.read_csv(f"eth_run{run}_txs.csv")
    lab = pd.read_csv(f"eth_run{run}_addresses.csv")
    meta = json.load(open(f"eth_run{run}_meta.json"))
    return txs, lab, meta


def labelled(run, use_taint):
    txs, lab, meta = load(run)
    F, X = build(txs, [meta["reported_address"]], use_taint)
    F = F.merge(lab, on="address", how="left")
    keep = (F.role != "funder").to_numpy()   # ตัดบัญชีแจกเงินตั้งต้นของแล็บออก
    return F[keep].reset_index(drop=True), X[keep]


def report(name, y, p):
    return {"วิธี": name, "Precision": round(precision_score(y, p, zero_division=0), 2),
            "Recall": round(recall_score(y, p, zero_division=0), 2),
            "F1": round(f1_score(y, p, zero_division=0), 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", type=int, nargs="+", required=True)
    ap.add_argument("--test", type=int, required=True)
    ap.add_argument("--no-plot", action="store_true")
    a = ap.parse_args()

    def train(use_taint):
        parts = [labelled(r, use_taint) for r in a.train]
        X = np.vstack([p[1] for p in parts])
        y = np.concatenate([p[0].label.to_numpy() for p in parts])
        return RandomForestClassifier(n_estimators=300, class_weight="balanced", random_state=0).fit(X, y)

    clf_c, clf_d = train(True), train(False)
    F, Xc = labelled(a.test, True)
    _, Xd = labelled(a.test, False)
    y = F.label.to_numpy()
    rule = rule_score(F)
    risk_c = clf_c.predict_proba(Xc)[:, 1]
    risk_d = clf_d.predict_proba(Xd)[:, 1]
    rows = [report("A) Rule-based", y, rule >= 0.5),
            report("B) Taint", y, F.taint.to_numpy() >= 0.5),
            report("C) AI + เคสที่แจ้ง", y, risk_c >= 0.5),
            report("D) AI ไม่มีใครแจ้ง", y, risk_d >= 0.5)]
    print(f"\nรอบทดสอบ eth_run{a.test}: {len(F)} address, เครือข่ายคนร้าย {y.sum()}\n")
    print(pd.DataFrame(rows).to_string(index=False))

    out = F[["address", "role", "label", "taint"]].copy()
    out["rule"], out["ai_risk"], out["ai_scan"] = rule.round(2), risk_c.round(2), risk_d.round(2)
    out = out.sort_values("ai_scan", ascending=False)
    out.to_csv(f"eth_run{a.test}_scores.csv", index=False)
    print(f"\nTop 8 address เสี่ยงสุด (โหมดไม่มีใครแจ้ง):")
    print(out.head(8).assign(address=lambda d: d.address.str[:12] + "…").to_string(index=False))

    pickle.dump({"model": clf_d, "trained_on": a.train}, open("eth_model.pkl", "wb"))
    print("\nบันทึกโมเดลโหมด D: eth_model.pkl (ให้ risk_api.py ใช้)")
    if not a.no_plot:
        plot(a.test, F, risk_d)


def plot(run, F, risk):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import networkx as nx

    txs, _, meta = load(run)
    G = nx.DiGraph()
    for r in txs.itertuples():
        if r._3 in set(F.address) and r.to in set(F.address):
            G.add_edge(r._3, r.to)
    pos = nx.spring_layout(G, seed=3, k=0.6)
    sc = dict(zip(F.address, risk))
    lab = dict(zip(F.address, F.label))
    nodes = list(G.nodes)
    fig, ax = plt.subplots(figsize=(12, 8), dpi=150)
    nx.draw_networkx_edges(G, pos, ax=ax, alpha=0.3, arrowsize=8)
    pc = nx.draw_networkx_nodes(G, pos, nodelist=nodes, ax=ax, node_size=160,
                                node_color=[sc[n] for n in nodes], cmap="Reds", vmin=0, vmax=1,
                                edgecolors=["black" if lab[n] else "#bbbbbb" for n in nodes],
                                linewidths=[1.6 if lab[n] else 0.5 for n in nodes])
    rep = meta["reported_address"]
    if rep in pos:
        ax.scatter(*pos[rep], s=520, facecolors="none", edgecolors="tab:blue", linewidths=2,
                   label="reported address")
        ax.legend(loc="upper left")
    plt.colorbar(pc, ax=ax, label="AI risk (no report mode)")
    ax.set_title("Ethereum address graph on Anvil: colour = AI risk, black outline = actually illicit")
    ax.axis("off")
    fig.tight_layout()
    fig.savefig(f"eth_run{run}_graph.png")
    print(f"บันทึกภาพกราฟ: eth_run{run}_graph.png")


if __name__ == "__main__":
    main()
