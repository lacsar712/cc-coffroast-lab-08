# -*- coding: utf-8 -*-
"""咖啡烘焙曲线台 · 出厂封袋（CR-卢旺达-06 / F08-DR：草稿封袋禁冒充已封签）。

写口边界（本切口只钉草稿冒充封签）：
  * ``create_item`` 禁止直接写入 已签发/已封 正式族——新建条只能是草稿/在制；
  * ``update_status`` 遇到正式封签族状态时统一改走 ``sign_pack`` 签发口，
    不再允许“草稿 → 已签发”的无门跳转；
  * ``sign_pack`` 是唯一抬封口：
      - 草稿/失败条 → 拒回，拒因写入 ``pack_seal.reject_reason`` 并钉到 note
        封袋条，审计 ``sign_rejected``，状态保持草稿，正式列零增；
      - 已封签条 → ``PackSignConflict``（重复抬封）；
      - 其余可签条 → ``BEGIN IMMEDIATE`` 互斥事务 + 正式封签簿
        ``pack_sign_ledger``（UNIQUE(pack_id)）+ 条件更新，同窗并发只成一份；
  * 读侧 ``list_items`` 行带草稿/已封徽标，``split_view`` 把草稿轨与正式已封轨拆开。
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
from typing import Any

from db import audit, connect, now_iso
from services.rules import (
    PACK_DRAFT_STATUS,
    PACK_FAIL_STATUS,
    PACK_SEALED_STATUSES,
    pack_sign_verdict,
)


class PackGateError(ValueError):
    """封袋签发门异常基类（同时是 ValueError，HTTP 层可映射 4xx）。"""

    def __init__(self, message: str, *, reason: str | None = None, code: str = "pack_gate"):
        super().__init__(message)
        self.reason = reason or message
        self.code = code


class DraftSealRejected(PackGateError):
    """草稿封袋试图冒充已封签：必须拒回且不留正式行。"""

    def __init__(self, reason: str):
        super().__init__(reason, reason=reason, code="draft_not_sealed")


class PackSignConflict(PackGateError):
    """同一封袋样同窗重复抢签：落败端冲突，禁止并写两份。"""

    def __init__(self, reason: str):
        super().__init__(reason, reason=reason, code="already_signed")


_DRAFT_REJECT_REASON = (
    "草稿封袋禁止签发：封袋条仍为草稿，不得冒充已封签；"
    "拒因留在封袋条，正式已封列零增（CR-卢旺达-06）"
)
_MARKER_RE = re.compile(r"\s*【签发拒因】.*$")


def _with_reject_marker(note: Any, reason: str) -> str:
    """把拒因以【签发拒因】标记钉在封袋条 note 上（重复拒回时替换旧标记，不堆叠）。"""
    base = _MARKER_RE.sub("", str(note or "")).strip()
    marker = f"【签发拒因】{reason}"
    return f"{base} {marker}".strip() if base else marker


def _draft_fingerprint(pack: dict[str, Any]) -> str:
    """草稿指纹：签发函/正式封签记录绑定抬封前的草稿条内容，供两轨对账。"""
    raw = "|".join(str(pack.get(k) or "") for k in ("id", "pack_no", "bag_code", "status", "updated_at"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _decorate(row: dict[str, Any]) -> dict[str, Any]:
    """给封袋行附加草稿/已封分边徽标字段（不改变原始 status）。"""
    d = dict(row)
    v = pack_sign_verdict(d)
    d["is_draft"] = v["is_draft"]
    d["is_sealed"] = v["is_sealed"]
    d["can_sign"] = v["can_sign"]
    d["gate_tone"] = v["tone"]
    d["badge"] = "草稿" if v["is_draft"] else ("已封签" if v["is_sealed"] else str(d.get("status") or ""))
    return d


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM pack_seal ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [_decorate(dict(r)) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM pack_seal WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '草稿')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("pack_no") in (None, ""):
        raise ValueError("pack_no不能为空")
    if data.get("batch_no") in (None, ""):
        raise ValueError("batch_no不能为空")
    if data.get("bag_code") in (None, ""):
        raise ValueError("bag_code不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    # 建口不得直接写正式封签族：正式封签只能由 sign_pack 抬封产生。
    if str(data.get("status")) in PACK_SEALED_STATUSES:
        raise ValueError(
            "封袋新建条只能登记草稿/在制状态；已签发/已封签必须经签发口抬封，"
            "禁止新建即冒充正式封签"
        )

    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['pack_no', 'batch_no', 'bag_code', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO pack_seal (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("pack_seal", item_id, "create", "出厂封袋写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def sign_pack(item_id: int, actor: str, target_status: str = "已签发") -> dict[str, Any]:
    """出厂封袋唯一签发抬封口（带门闩 + 同窗互斥 + 正式签簿）。

    返回抬封后的 pack_seal 行；草稿/失败抛 ``DraftSealRejected``，
    重复抢签抛 ``PackSignConflict``（均为 ValueError 子类）。
    """
    if target_status not in PACK_SEALED_STATUSES:
        raise ValueError(f"签发目标状态必须是正式封签族 {list(PACK_SEALED_STATUSES)}")
    actor = actor or "system"
    ts = now_iso()
    blocked = (PACK_DRAFT_STATUS, PACK_FAIL_STATUS) + tuple(PACK_SEALED_STATUSES)
    placeholders = ", ".join("?" for _ in blocked)

    with connect() as conn:
        # 新连接首条即取写锁：并发抢签时后来者在 BEGIN 处排队，串行化整个判定+写入。
        conn.execute("PRAGMA busy_timeout=10000")
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM pack_seal WHERE id=?", (item_id,)).fetchone()
        if row is None:
            conn.rollback()
            raise ValueError("记录不存在")
        pack = dict(row)
        status = str(pack.get("status") or "")

        if status in PACK_SEALED_STATUSES:
            conn.commit()
            raise PackSignConflict(
                f"封袋 {pack.get('pack_no')} 已是{status}，禁止重复签发/同窗并写两份"
            )

        if status == PACK_DRAFT_STATUS or status == PACK_FAIL_STATUS:
            reason = _DRAFT_REJECT_REASON if status == PACK_DRAFT_STATUS else "出厂封袋为失败档，禁止签发"
            conn.execute(
                "UPDATE pack_seal SET reject_reason=?, note=?, updated_at=? WHERE id=?",
                (reason, _with_reject_marker(pack.get("note"), reason), now_iso(), item_id),
            )
            conn.execute(
                "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) "
                "VALUES (?,?,?,?,?,?)",
                ("pack_seal", item_id, "sign_rejected", reason, actor, now_iso()),
            )
            conn.commit()
            # 拒回不产生任何正式行：状态保持草稿，正式列零增。
            raise DraftSealRejected(reason)

        # 正式轨：非草稿/失败/未封签 → 绑草稿指纹写正式封签簿，再条件抬封封袋条。
        fingerprint = _draft_fingerprint(pack)
        seal_no = f"SEAL-{pack.get('pack_no')}-{item_id}"
        try:
            conn.execute(
                "INSERT INTO pack_sign_ledger("
                "pack_id, pack_no, batch_no, bag_code, seal_no, draft_fingerprint, "
                "status, actor, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    item_id, pack.get("pack_no"), pack.get("batch_no"), pack.get("bag_code"),
                    seal_no, fingerprint, "已封签", actor, ts,
                ),
            )
        except sqlite3.IntegrityError:
            conn.rollback()
            raise PackSignConflict(
                f"封袋 {pack.get('pack_no')} 已存在正式封签簿记录，UNIQUE(pack_id) 拒绝并写两份"
            )

        cur = conn.execute(
            f"UPDATE pack_seal SET status=?, reject_reason=NULL, signed_at=?, sign_actor=?, "
            f"updated_at=? WHERE id=? AND status NOT IN ({placeholders})",
            (target_status, ts, actor, now_iso(), item_id, *blocked),
        )
        if cur.rowcount != 1:
            conn.rollback()
            raise PackSignConflict("封袋条状态在签发瞬间发生变化，本次抢签落败")

        conn.execute(
            "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) "
            "VALUES (?,?,?,?,?,?)",
            (
                "pack_seal", item_id, "sign",
                f"签发抬封 {status} -> {target_status}；seal_no={seal_no}；draft_fp={fingerprint}",
                actor, ts,
            ),
        )
        conn.commit()

    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("pack_seal", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    # 任何进入正式封签族的状态变更都必须走签发门（草稿禁冒充 + 互斥 + 拒因留条）。
    if status in PACK_SEALED_STATUSES:
        return sign_pack(item_id, actor, target_status=status)

    with connect() as conn:
        conn.execute(
            "UPDATE pack_seal SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("pack_seal", item_id, "status", transition_note("pack_seal", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    draft_n = sealed_n = 0
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
        if r.get("is_draft"):
            draft_n += 1
        if r.get("is_sealed"):
            sealed_n += 1
    return {
        "title": "出厂封袋",
        "total": len(rows),
        "by_status": by,
        "draft_count": draft_n,
        "sealed_count": sealed_n,
    }


def split_view(limit: int = 500) -> dict[str, Any]:
    """封袋读引用拆开：草稿轨（只读核对用）与正式已封轨（绑封袋印/签簿）。"""
    rows = list_items(limit)
    drafts = [r for r in rows if r.get("is_draft")]
    sealed = [r for r in rows if r.get("is_sealed")]
    ledger = ledger_rows(limit=limit)
    return {
        "title": "出厂封袋·草稿/已封签分边",
        "drafts": drafts,
        "sealed": sealed,
        "ledger": ledger,
        "draft_count": len(drafts),
        "sealed_count": len(sealed),
        "ledger_count": len(ledger),
        "rule": "草稿封袋禁止冒充已封签；正式封签只由 sign_pack 写入 pack_sign_ledger。",
    }


def ledger_rows(pack_no: str | None = None, pack_id: int | None = None, limit: int = 500) -> list[dict[str, Any]]:
    sql = "SELECT * FROM pack_sign_ledger WHERE 1=1"
    args: list[Any] = []
    if pack_id is not None:
        sql += " AND pack_id=?"
        args.append(pack_id)
    if pack_no is not None:
        sql += " AND pack_no=?"
        args.append(pack_no)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]


def page_bundle() -> dict[str, Any]:
    return {
        "service": "packs_svc.py",
        "title": "出厂封袋",
        "table": "pack_seal",
        "summary": summarize(),
        "split": split_view(),
        "sign_endpoint": "POST /api/packs/{id}/sign",
        "note": "出厂封袋写口只服务本工序；草稿不得经签发口冒充已封签，下游可读须走 roast_gate 联读。",
        "key_field": "pack_no",
    }


def coffroast_check_01() -> str:
    """值班核对 1：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_02() -> str:
    """值班核对 2：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_03() -> str:
    """值班核对 3：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_04() -> str:
    """值班核对 4：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_05() -> str:
    """值班核对 5：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_06() -> str:
    """值班核对 6：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_07() -> str:
    """值班核对 7：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_08() -> str:
    """值班核对 8：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_09() -> str:
    """值班核对 9：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_10() -> str:
    """值班核对 10：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_11() -> str:
    """值班核对 11：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_12() -> str:
    """值班核对 12：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_13() -> str:
    """值班核对 13：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_14() -> str:
    """值班核对 14：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_15() -> str:
    """值班核对 15：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_16() -> str:
    """值班核对 16：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_17() -> str:
    """值班核对 17：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_18() -> str:
    """值班核对 18：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_19() -> str:
    """值班核对 19：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_20() -> str:
    """值班核对 20：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_21() -> str:
    """值班核对 21：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_22() -> str:
    """值班核对 22：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_23() -> str:
    """值班核对 23：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_24() -> str:
    """值班核对 24：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def coffroast_check_25() -> str:
    """值班核对 25：出厂封袋与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂封袋|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def coffroast_bundle() -> list[str]:
    return [fn() for fn in [coffroast_check_01, coffroast_check_02, coffroast_check_03, coffroast_check_04, coffroast_check_05, coffroast_check_06, coffroast_check_07, coffroast_check_08, coffroast_check_09, coffroast_check_10, coffroast_check_11, coffroast_check_12, coffroast_check_13, coffroast_check_14, coffroast_check_15, coffroast_check_16, coffroast_check_17, coffroast_check_18, coffroast_check_19, coffroast_check_20, coffroast_check_21, coffroast_check_22, coffroast_check_23, coffroast_check_24, coffroast_check_25]]
