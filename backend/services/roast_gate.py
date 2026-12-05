# -*- coding: utf-8 -*-
"""联读门闩 · 咖啡烘焙曲线台（CR-卢旺达-06 / F08-DR：草稿封袋不得在联读灯上假绿）。

snapshot 是八页联读的唯一读口：各表仍回报“有无记录”，但出厂封袋（packs）
这一终点灯改用 ``rules.packs_readiness`` 按草稿/已封签分边判定——
一条草稿封袋记录不再让 packs 灯变绿；快照同时附带 ``packs_gate`` 旁证与
``packs_split`` 读引用拆分，供封袋页列表/详情核对。
并发抢签的写互斥在 ``packs_svc.sign_pack`` 的 BEGIN IMMEDIATE + UNIQUE 签簿，
本模块只负责诚实联读，不做写口。
"""
from __future__ import annotations
from typing import Any
from db import connect


def snapshot(ref: str = "") -> dict[str, Any]:
    with connect() as conn:
        packs = {
        "beans": conn.execute("SELECT * FROM green_bean ORDER BY id DESC LIMIT 8").fetchall(),
        "batches": conn.execute("SELECT * FROM roast_batch ORDER BY id DESC LIMIT 8").fetchall(),
        "curves": conn.execute("SELECT * FROM roast_curve ORDER BY id DESC LIMIT 8").fetchall(),
        "cracks": conn.execute("SELECT * FROM first_crack ORDER BY id DESC LIMIT 8").fetchall(),
        "cools": conn.execute("SELECT * FROM bean_cool ORDER BY id DESC LIMIT 8").fetchall(),
        "cups": conn.execute("SELECT * FROM cup_color ORDER BY id DESC LIMIT 8").fetchall(),
        "moistures": conn.execute("SELECT * FROM moisture_recheck ORDER BY id DESC LIMIT 8").fetchall(),
        "packs": conn.execute("SELECT * FROM pack_seal ORDER BY id DESC LIMIT 8").fetchall(),
        }
    out = {k: [dict(r) for r in rows] for k, rows in packs.items()}
    from services.rules import packs_readiness, rules_bundle

    packs_gate = packs_readiness(out["packs"], ref)

    checks = []
    for k, rows in out.items():
        if k == "packs":
            # 终点封袋灯：草稿条 → ok=False/tone=err；已封分边计数随灯返回。
            checks.append({
                "title": k,
                "ok": packs_gate["ok"],
                "present": packs_gate["present"],
                "tone": packs_gate["tone"],
                "signable": packs_gate["signable"],
                "draft_count": packs_gate["draft_count"],
                "sealed_count": packs_gate["sealed_count"],
                "detail": packs_gate["detail"],
            })
            continue
        ok = bool(rows)
        checks.append({
            "title": k,
            "ok": ok,
            "present": ok,
            "tone": "ok" if ok else "warn",
            "detail": ("已有记录" if ok else "尚无记录") + (f" · 引用={ref}" if ref else ""),
        })
    return {
        "ref": ref,
        "pages": out,
        "rules": rules_bundle(),
        "packs_gate": packs_gate,
        "packs_split": {
            "drafts": [v for v in packs_gate["verdicts"] if v["is_draft"]],
            "sealed": [v for v in packs_gate["verdicts"] if v["is_sealed"]],
            "draft_count": packs_gate["draft_count"],
            "sealed_count": packs_gate["sealed_count"],
        },
        "readiness": {
            "summary_zh": "联读齐套概览（封袋灯按草稿/已封签分边：草稿不得亮可签绿）",
            "checks": checks,
        },
    }


def triage() -> dict[str, Any]:
    items = []
    snap = snapshot()
    for c in snap["readiness"]["checks"]:
        if not c["ok"]:
            if c["title"] == "packs" and c.get("draft_count"):
                items.append({"kind": "草稿封袋", "ref": "packs", "text": c["detail"]})
            else:
                items.append({"kind": "缺册", "ref": c["title"], "text": c["detail"]})
    # 封袋条上的签发拒因也要进阻断队列（拒因留在封袋条，联读可见）。
    for v in snap.get("packs_gate", {}).get("verdicts", []):
        if v.get("is_draft"):
            items.append({
                "kind": "签发拒回",
                "ref": str(v.get("pack_no") or "packs"),
                "text": v["reason"],
            })
    from services.rules import all_rule_entries
    for e in all_rule_entries():
        if e.get("status") in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配", "失败"}:
            items.append({"kind": "规则提示", "ref": e["slug"], "text": e["hint"]})
    return {"count": len(items), "items": items}


def board() -> dict[str, Any]:
    t = triage()
    from services.rules import rules_bundle
    return {"title": '咖啡烘焙曲线台', "triage": t, "chain": '生豆入仓 → 烘焙批 → 温升曲线 → 一爆标记 → 出豆冷却 → 色泽杯测 → 含水复测 → 出厂封袋', "rules": rules_bundle()}
