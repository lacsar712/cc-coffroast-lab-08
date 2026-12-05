# -*- coding: utf-8 -*-
"""咖啡烘焙曲线台 · 行业规则册（CR-卢旺达-06 / F08-DR：草稿封袋禁冒充已封签）。

本模块是主链 8 道工序的终点旁证册。出厂封袋（第 8 步）的签发判定集中在
``pack_sign_verdict`` / ``packs_readiness``：草稿条一律 ``can_sign=False``、
灯色 ``err``，已封签条才是正式绿；roast_gate 的齐套灯与 packs_svc 的签发口
共用这里的状态词表，避免“写口一套、灯色一套”的假绿。
"""
from __future__ import annotations
from typing import Any

CHAIN = '生豆入仓 → 烘焙批 → 温升曲线 → 一爆标记 → 出豆冷却 → 色泽杯测 → 含水复测 → 出厂封袋'
FORBID = '渥堆/F0/扣留匣/放行证/轧染/切向/波美'
PRODUCT = 'cc-coffroast-lab'

# ---- 出厂封袋轨状态词表（packs_svc / roast_gate / http_core 共用） ----
PACK_DRAFT_STATUS = '草稿'
PACK_FAIL_STATUS = '失败'
PACK_SEALED_STATUSES = ('已签发', '已封')          # 正式封签族：只有签发口能进入
PACK_SIGN_BLOCKED_STATUSES = (PACK_DRAFT_STATUS, PACK_FAIL_STATUS)
TRIAL_STATUSES = {'草稿', '试焙', '试煮', '试凝', '试拆', '试配'}


def _hint(title: str, status: str) -> str:
    return f"{title}当前态={status}；主链={CHAIN}"


def rule_beans_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """生豆入仓入口规则：状态与邻工序对照。"""
    row = row or {}
    status = str(row.get("status") or '草稿')
    title = '生豆入仓'
    return {
        "step": 1,
        "slug": 'beans',
        "title": title,
        "table": 'green_bean',
        "status": status,
        "default_status": '草稿',
        "hint": _hint(title, status),
    }

def rule_beans_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """生豆入仓阻断文案（基线门闩）。"""
    info = rule_beans_entry(row)
    out = []
    if info["status"] in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配"}:
        out.append("生豆入仓仍为试/草稿档，下游正式写口应拒")
    if info["status"] in {"失败"}:
        out.append("生豆入仓失败档禁止签发类写口")
    return out

def rule_batches_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """烘焙批入口规则：状态与邻工序对照。"""
    row = row or {}
    status = str(row.get("status") or '试焙')
    title = '烘焙批'
    return {
        "step": 2,
        "slug": 'batches',
        "title": title,
        "table": 'roast_batch',
        "status": status,
        "default_status": '试焙',
        "hint": _hint(title, status),
    }

def rule_batches_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """烘焙批阻断文案（基线门闩）。"""
    info = rule_batches_entry(row)
    out = []
    if info["status"] in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配"}:
        out.append("烘焙批仍为试/草稿档，下游正式写口应拒")
    if info["status"] in {"失败"}:
        out.append("烘焙批失败档禁止签发类写口")
    return out

def rule_curves_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """温升曲线入口规则：状态与邻工序对照。"""
    row = row or {}
    status = str(row.get("status") or '待开')
    title = '温升曲线'
    return {
        "step": 3,
        "slug": 'curves',
        "title": title,
        "table": 'roast_curve',
        "status": status,
        "default_status": '待开',
        "hint": _hint(title, status),
    }

def rule_curves_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """温升曲线阻断文案（基线门闩）。"""
    info = rule_curves_entry(row)
    out = []
    if info["status"] in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配"}:
        out.append("温升曲线仍为试/草稿档，下游正式写口应拒")
    if info["status"] in {"失败"}:
        out.append("温升曲线失败档禁止签发类写口")
    return out

def rule_cracks_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """一爆标记入口规则：状态与邻工序对照。"""
    row = row or {}
    status = str(row.get("status") or '未记')
    title = '一爆标记'
    return {
        "step": 4,
        "slug": 'cracks',
        "title": title,
        "table": 'first_crack',
        "status": status,
        "default_status": '未记',
        "hint": _hint(title, status),
    }

def rule_cracks_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """一爆标记阻断文案（基线门闩）。"""
    info = rule_cracks_entry(row)
    out = []
    if info["status"] in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配"}:
        out.append("一爆标记仍为试/草稿档，下游正式写口应拒")
    if info["status"] in {"失败"}:
        out.append("一爆标记失败档禁止签发类写口")
    return out

def rule_cools_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """出豆冷却入口规则：状态与邻工序对照。"""
    row = row or {}
    status = str(row.get("status") or '降温中')
    title = '出豆冷却'
    return {
        "step": 5,
        "slug": 'cools',
        "title": title,
        "table": 'bean_cool',
        "status": status,
        "default_status": '降温中',
        "hint": _hint(title, status),
    }

def rule_cools_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """出豆冷却阻断文案（基线门闩）。"""
    info = rule_cools_entry(row)
    out = []
    if info["status"] in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配"}:
        out.append("出豆冷却仍为试/草稿档，下游正式写口应拒")
    if info["status"] in {"失败"}:
        out.append("出豆冷却失败档禁止签发类写口")
    return out

def rule_cups_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """色泽杯测入口规则：状态与邻工序对照。"""
    row = row or {}
    status = str(row.get("status") or '待测')
    title = '色泽杯测'
    return {
        "step": 6,
        "slug": 'cups',
        "title": title,
        "table": 'cup_color',
        "status": status,
        "default_status": '待测',
        "hint": _hint(title, status),
    }

def rule_cups_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """色泽杯测阻断文案（基线门闩）。"""
    info = rule_cups_entry(row)
    out = []
    if info["status"] in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配"}:
        out.append("色泽杯测仍为试/草稿档，下游正式写口应拒")
    if info["status"] in {"失败"}:
        out.append("色泽杯测失败档禁止签发类写口")
    return out

def rule_moistures_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """含水复测入口规则：状态与邻工序对照。"""
    row = row or {}
    status = str(row.get("status") or '未测')
    title = '含水复测'
    return {
        "step": 7,
        "slug": 'moistures',
        "title": title,
        "table": 'moisture_recheck',
        "status": status,
        "default_status": '未测',
        "hint": _hint(title, status),
    }

def rule_moistures_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """含水复测阻断文案（基线门闩；正式封签的含水裁决旁证见 pack_sign_evidence）。"""
    info = rule_moistures_entry(row)
    out = []
    if info["status"] in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配"}:
        out.append("含水复测仍为试/草稿档，下游正式写口应拒")
    if info["status"] in {"失败"}:
        out.append("含水复测失败档禁止签发类写口")
    return out


def pack_sign_verdict(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """出厂封袋终点旁证：判定一条封袋条能否走签发抬封。

    本切口只钉一件事——**草稿封袋禁止冒充已封签**：
      * status=草稿/失败 → can_sign=False、green=False、tone=err，并给拒因；
      * status=已签发/已封 → 已是正式封签，green=True 但 can_sign=False（重复签发=冲突）；
      * 其余在制/完成态 → can_sign=True、green=True，可在同窗互斥下抬封。
    """
    row = row or {}
    status = str(row.get("status") or PACK_DRAFT_STATUS)
    is_draft = status == PACK_DRAFT_STATUS
    is_failed = status == PACK_FAIL_STATUS
    is_sealed = status in PACK_SEALED_STATUSES

    if is_draft:
        reason = (
            "出厂封袋条仍挂草稿：草稿封袋禁止签发抬成已封签，"
            "签发口必须拒回且不得计入正式已封列（CR-卢旺达-06）"
        )
        tone = "err"
    elif is_failed:
        reason = "出厂封袋失败档禁止签发类写口"
        tone = "err"
    elif is_sealed:
        reason = f"封袋条已是正式封签（{status}），重复抬封按争用冲突处理，禁止并写两份"
        tone = "ok"
    else:
        reason = f"封袋条当前态={status}，非草稿/失败，可经签发口在同窗互斥下抬封"
        tone = "ok"

    can_sign = status not in PACK_SIGN_BLOCKED_STATUSES and not is_sealed
    return {
        "slug": "packs",
        "step": 8,
        "table": "pack_seal",
        "pack_no": row.get("pack_no"),
        "batch_no": row.get("batch_no"),
        "bag_code": row.get("bag_code"),
        "status": status,
        "is_draft": is_draft,
        "is_failed": is_failed,
        "is_sealed": is_sealed,
        "can_sign": can_sign,
        "green": is_sealed or can_sign,
        "tone": tone,
        "reason": reason,
    }


def rule_packs_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """出厂封袋入口规则：状态与邻工序对照。"""
    row = row or {}
    verdict = pack_sign_verdict(row)
    status = verdict["status"]
    title = '出厂封袋'
    return {
        "step": 8,
        "slug": 'packs',
        "title": title,
        "table": 'pack_seal',
        "status": status,
        "default_status": '草稿',
        "hint": _hint(title, status),
        "sign_verdict": verdict,
    }


def rule_packs_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """出厂封袋阻断文案：草稿冒充已封签必须给出真实拒因（不再是占位）。"""
    v = pack_sign_verdict(row)
    out: list[str] = []
    if v["is_draft"]:
        out.append(v["reason"])
    if v["is_failed"]:
        out.append(v["reason"])
    if v["is_sealed"]:
        out.append("出厂封袋已正式封签，禁止重复签发/并写两份")
    if v["status"] in TRIAL_STATUSES and not v["is_draft"]:
        out.append("出厂封袋仍为试/草稿档，下游正式写口应拒")
    return out


def packs_readiness(rows: list[dict[str, Any]] | None, ref: str = "") -> dict[str, Any]:
    """封袋齐套灯：把封袋读引用拆开为草稿轨与正式已封轨。

    有任意草稿条（按 ref 批号/封袋号/袋码过滤后）即 ``ok=False`` 亮红，
    杜绝 ``bool(rows)`` 把一条草稿涂成可签绿；无草稿时才绿，并回报正式已封计数。
    """
    rows = list(rows or [])
    ref_s = str(ref or "")
    if ref_s:
        matched = [
            r for r in rows
            if ref_s in "|".join(str(r.get(k) or "") for k in ("batch_no", "pack_no", "bag_code"))
        ]
    else:
        matched = rows

    verdicts = [pack_sign_verdict(r) for r in matched]
    drafts = [v for v in verdicts if v["is_draft"]]
    sealed = [v for v in verdicts if v["is_sealed"]]

    ok = not drafts
    if not matched:
        detail = "尚无封袋记录" + (f" · 引用={ref_s}" if ref_s else "")
    elif drafts:
        keys = ",".join(str(v.get("pack_no") or v.get("status")) for v in drafts)
        detail = (
            f"封袋齐套灯拒绿：{len(drafts)} 条草稿封袋不得冒充已封签（{keys}）"
            + (f" · 引用={ref_s}" if ref_s else "")
        )
    else:
        detail = (
            f"封袋轨已分边：正式已封 {len(sealed)} 条、草稿 0 条"
            + (f" · 引用={ref_s}" if ref_s else "")
        )

    return {
        "title": "packs",
        "ok": ok,
        "present": bool(rows),
        "ref": ref_s,
        "draft_count": len(drafts),
        "sealed_count": len(sealed),
        "signable": ok and bool(matched),
        "green": ok,
        "tone": "ok" if ok else "err",
        "detail": detail,
        "verdicts": verdicts,
    }


def all_rule_entries() -> list[dict[str, Any]]:
    return [
        rule_beans_entry(),
        rule_batches_entry(),
        rule_curves_entry(),
        rule_cracks_entry(),
        rule_cools_entry(),
        rule_cups_entry(),
        rule_moistures_entry(),
        rule_packs_entry(),
    ]


def rules_bundle() -> dict[str, Any]:
    return {
        "product": PRODUCT,
        "chain": CHAIN,
        "forbid": FORBID,
        "entries": all_rule_entries(),
        "packs_gate": packs_readiness([]),
    }
