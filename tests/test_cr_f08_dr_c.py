# -*- coding: utf-8 -*-
"""CR-卢旺达-06 · F08-DR 红档 争用：同一封袋样两端同时抬签，禁止双成/双份已封行。

任务卡：两名联读员同刻抬封会叠出双份已封行；收口要求「同窗签发禁止并写两份」。
本文件两条争用：
  C1 同一【草稿】封袋样，两个线程经 HTTP 状态写口同时抬「已签发」——
     红阶段当前 update_status 无门无锁，两端都 200（双成）且草稿被改成已签发；
     修复后两端都必须被拒（400/409），状态保持草稿，正式列 0 增、封袋条仍只一条。
  C2 同一【已完成·可签】封袋样，两个线程经专用 /sign 口同时抢签——
     修复后必须恰好一个 2xx、另一个 409/400 冲突，pack_seal 仍只一行已签发，
     正式封签簿 pack_sign_ledger 对该 pack_id 恰好一行（数据库 UNIQUE +
     BEGIN IMMEDIATE 互斥兜底）。红阶段 /sign 不存在（404）/ sign_pack 缺失，见红。

另含一个进程内直接并发 sign_pack 的确定性锁测试。
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

RW_BATCH = "RW-BATC-06"
RW_DRAFT_PACK = "RW-PACK-06-C"
RW_DRAFT_BAG = "RW-BAG-06-C"
RW_READY_PACK = "RW-PACK-06-C-READY"
RW_READY_BAG = "RW-BAG-06-C-READY"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("COFFROAST_DATA", str(tmp_path))
    monkeypatch.setenv("LAB_FRONTEND", str(Path(__file__).resolve().parents[1] / "frontend"))

    import db
    monkeypatch.setattr(db, "DATA", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "coffroast.sqlite3")
    db.ensure_db()

    import auth
    auth.ensure_users()
    token = auth.login("dispatcher", "coffroast")

    from services import packs_svc
    import http_core

    draft = packs_svc.create_item(
        {
            "pack_no": RW_DRAFT_PACK,
            "batch_no": RW_BATCH,
            "bag_code": RW_DRAFT_BAG,
            "status": "草稿",
            "note": "卢旺达06争用席·草稿样",
        },
        "dispatcher",
    )
    ready = packs_svc.create_item(
        {
            "pack_no": RW_READY_PACK,
            "batch_no": RW_BATCH,
            "bag_code": RW_READY_BAG,
            "status": "已完成",
            "note": "卢旺达06争用席·待签正式样",
        },
        "dispatcher",
    )

    def call(method, path, body=None, tok=None):
        headers = {"X-Coffroast-Token": tok if tok is not None else token}
        return http_core.handle(method, path, body or {}, {}, headers)

    def sealed_rows(pack_no):
        with db.connect() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT id, pack_no, status FROM pack_seal "
                    "WHERE pack_no=? AND status IN ('已签发','已封')",
                    (pack_no,),
                ).fetchall()
            ]

    def ledger_count(pack_id):
        try:
            with db.connect() as conn:
                return conn.execute(
                    "SELECT COUNT(*) AS c FROM pack_sign_ledger WHERE pack_id=?",
                    (pack_id,),
                ).fetchone()["c"]
        except Exception:
            return None  # 红阶段表/函数尚未建立

    return SimpleNamespace(
        tmp=tmp_path, db=db, auth=auth, packs=packs_svc, http_core=http_core,
        token=token, draft_id=draft["id"], ready_id=ready["id"],
        call=call, sealed_rows=sealed_rows, ledger_count=ledger_count,
    )


def _json(resp):
    st, body, _ct, _a, _b, _c = resp
    try:
        return st, json.loads(body.decode("utf-8"))
    except Exception:
        return st, {"_raw": body.decode("utf-8", "replace")}


def _race_http(env, path, body, n=2):
    """n 个线程在屏障后同时发起同一个 HTTP handle 写请求，返回 [(status, data)]。"""
    barrier = threading.Barrier(n)
    results: list[tuple[int, dict]] = []
    lock = threading.Lock()

    def worker():
        barrier.wait(timeout=15)
        resp = env.call("POST", path, body)
        st, data = _json(resp)
        with lock:
            results.append((st, data))

    threads = [threading.Thread(target=worker) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
        assert not t.is_alive(), "并发请求线程超时未结束"
    assert len(results) == n
    return results


def test_c1_concurrent_status_sign_on_draft_both_rejected_no_dup(env):
    results = _race_http(
        env, f"/api/packs/{env.draft_id}/status", {"status": "已签发"}
    )
    statuses = [st for st, _ in results]

    # 红阶段：两端都 200（双成）。修复后：草稿一律拒回，无一成功。
    accepted = [st for st in statuses if 200 <= st < 300]
    assert accepted == [], f"草稿样并发抬签竟有成功响应：{results}"
    assert all(st in (400, 409) for st in statuses), f"拒回状态码异常：{statuses}"

    row = env.packs.get_item(env.draft_id)
    assert row["status"] == "草稿", f"并发后草稿被抬成 {row['status']}"

    # 正式列零增、同一样本封袋条仍只有一行（无叠出双份已封行）。
    assert env.sealed_rows(RW_DRAFT_PACK) == []
    same = [r for r in env.packs.list_items() if r["pack_no"] == RW_DRAFT_PACK]
    assert len(same) == 1

    # 至少留下一条拒因（两端拒回都应把拒因钉在封袋条/审计）。
    blob = f"{row.get('reject_reason') or ''}|{row.get('note') or ''}"
    assert "草稿" in blob


def test_c2_concurrent_sign_on_ready_pack_single_winner(env):
    results = _race_http(
        env, f"/api/packs/{env.ready_id}/sign", {}
    )
    statuses = [st for st, _ in results]
    wins = [st for st in statuses if 200 <= st < 300]
    conflicts = [st for st in statuses if st in (409, 400)]
    assert len(wins) == 1, f"必须恰好一个抢签成功，实际 statuses={statuses} results={results}"
    assert len(conflicts) == 1, f"落败端必须得到冲突/拒回，实际 statuses={statuses}"

    row = env.packs.get_item(env.ready_id)
    assert row["status"] == "已签发", f"赢家后状态应为已签发，实际 {row['status']}"
    assert len(env.sealed_rows(RW_READY_PACK)) == 1

    # 正式封签簿对同一 pack_id 只允许一行（双写被唯一约束/互斥挡住）。
    assert env.ledger_count(env.ready_id) == 1


def test_c3_inprocess_concurrent_sign_pack_is_atomic(env):
    # 直接并发调用服务写口（绕过 HTTP），验证进程内互斥 + 事务 CAS。
    barrier = threading.Barrier(2)
    outcomes: list[str] = []
    lock = threading.Lock()

    def worker():
        barrier.wait(timeout=15)
        try:
            env.packs.sign_pack(env.ready_id, "joint-reader")
            with lock:
                outcomes.append("won")
        except Exception as e:  # noqa: BLE001 - 争用落败方应有类型化冲突
            with lock:
                outcomes.append(type(e).__name__)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
        assert not t.is_alive()
    assert sorted(outcomes) == ["PackSignConflict", "won"], outcomes
    assert env.ledger_count(env.ready_id) == 1
    assert env.packs.get_item(env.ready_id)["status"] == "已签发"


def test_c4_repeated_sign_after_winner_is_conflict(env):
    first = env.packs.sign_pack(env.ready_id, "dispatcher")
    assert first["status"] == "已签发"
    with pytest.raises(env.packs.PackSignConflict):
        env.packs.sign_pack(env.ready_id, "dispatcher")
    assert env.ledger_count(env.ready_id) == 1
