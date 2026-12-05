# -*- coding: utf-8 -*-
"""CR-卢旺达-06 · F08-DR 红档 甲：草稿封袋偷签发，不得写出已封签、正式列不得上涨。

场景（任务卡）：出厂封袋页确认封袋条仍挂「草稿」，点签发后——
  * 签发写口必须拒回（HTTP 4xx / 服务层抛 DraftSealRejected）；
  * pack_seal 状态保持「草稿」，不得变成 已签发/已封；
  * 正式封签列（已签发/已封）行数零增长；
  * 拒因必须留在封袋条上（reject_reason / note），封袋列表与详情都读得到；
  * 审计留 sign_rejected 痕；
  * 新建封袋条也不得直接写已签发/已封（签发只能走抬封口）。

红阶段对当前快照：/api/packs/{id}/status 无任何状态门，草稿可被改成「已签发」，
本文件在第一次运行时必须见红（DID NOT RAISE / 断言失败 / 新口不存在）。
"""
from __future__ import annotations

import json
from types import SimpleNamespace
from pathlib import Path

import pytest

RW_BATCH = "RW-BATC-06"
RW_PACK = "RW-PACK-06-A"
RW_BAG = "RW-BAG-06-A"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("COFFROAST_DATA", str(tmp_path))
    monkeypatch.setenv("LAB_FRONTEND", str(Path(__file__).resolve().parents[1] / "frontend"))

    import db
    # db.DB_PATH 在 import 时按环境绑定，这里直接重指到本次 tmp，保证用例隔离。
    monkeypatch.setattr(db, "DATA", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "coffroast.sqlite3")
    db.ensure_db()

    import auth
    auth.ensure_users()
    token = auth.login("dispatcher", "coffroast")
    assert token

    from services import packs_svc
    import http_core

    pack = packs_svc.create_item(
        {
            "pack_no": RW_PACK,
            "batch_no": RW_BATCH,
            "bag_code": RW_BAG,
            "status": "草稿",
            "note": "卢旺达06出厂封袋·出厂条仍草稿",
        },
        "dispatcher",
    )

    def call(method, path, body=None, tok=None):
        headers = {"X-Coffroast-Token": tok if tok is not None else token}
        return http_core.handle(method, path, body or {}, {}, headers)

    def sealed_count(pack_no=RW_PACK):
        with db.connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) AS c FROM pack_seal "
                "WHERE pack_no=? AND status IN ('已签发','已封')",
                (pack_no,),
            ).fetchone()["c"]

    def audit_actions(pid):
        with db.connect() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT action, detail FROM audit_log WHERE table_name='pack_seal' AND row_id=?",
                    (pid,),
                ).fetchall()
            ]

    return SimpleNamespace(
        tmp=tmp_path, monkeypatch=monkeypatch, db=db, auth=auth,
        packs=packs_svc, http_core=http_core, token=token, pid=pack["id"],
        call=call, sealed_count=sealed_count, audit_actions=audit_actions,
    )


def _json(resp):
    st, body, _ct, _setc, _delc, _redir = resp
    return st, json.loads(body.decode("utf-8"))


def test_a_status_port_draft_to_sealed_is_refused_and_stays_draft(env):
    before = env.sealed_count()
    assert before == 0

    # 现有通用状态写口（前端签发按钮的同源写口）把草稿抬成「已签发」。
    st, data = _json(env.call("POST", f"/api/packs/{env.pid}/status", {"status": "已签发"}))

    assert st in (400, 409), f"草稿封袋签发必须被拒，实际 HTTP {st} body={data}"
    assert "草稿" in json.dumps(data, ensure_ascii=False), f"拒因须点明草稿冒充，实际 {data}"

    # 状态保持草稿封袋。
    row = env.packs.get_item(env.pid)
    assert row["status"] == "草稿", f"草稿条被抬成 {row['status']}，冒充已封签"

    # 正式列零增。
    assert env.sealed_count() == before == 0

    # 拒因留在封袋条，列表可读。
    listed = {r["id"]: r for r in env.packs.list_items()}
    strip = listed[env.pid]
    reason_blob = f"{strip.get('reject_reason') or ''}|{strip.get('note') or ''}"
    assert "草稿" in reason_blob and ("拒" in reason_blob or "禁" in reason_blob), (
        f"封袋条未留拒因：{strip}"
    )

    # 审计留痕。
    actions = env.audit_actions(env.pid)
    assert any(
        "reject" in str(a.get("action")) or "拒" in str(a.get("detail") or "")
        for a in actions
    ), f"缺少签发拒回审计：{actions}"


def test_a_dedicated_sign_port_raises_draft_rejection(env):
    # 专用签发口必须抛出类型化的草稿拒回异常（红阶段该属性/函数尚不存在 → 见红）。
    with pytest.raises(env.packs.DraftSealRejected) as ei:
        env.packs.sign_pack(env.pid, "dispatcher")
    assert "草稿" in str(ei.value)

    row = env.packs.get_item(env.pid)
    assert row["status"] == "草稿"
    assert env.sealed_count() == 0


def test_a_http_sign_endpoint_returns_rejection_with_reason(env):
    st, data = _json(env.call("POST", f"/api/packs/{env.pid}/sign", {}, tok=env.token))
    assert st in (400, 409), f"/sign 必须拒回草稿，实际 {st}: {data}"
    assert data.get("code") in ("draft_not_sealed", "pack_gate", None)
    assert "草稿" in json.dumps(data, ensure_ascii=False)
    assert env.packs.get_item(env.pid)["status"] == "草稿"
    assert env.sealed_count() == 0


def test_a_create_must_not_directly_write_sealed(env):
    # 新建即写「已签发」是另一条冒充路径，必须在写口被挡。
    with pytest.raises(ValueError):
        env.packs.create_item(
            {
                "pack_no": "RW-PACK-06-A2",
                "batch_no": RW_BATCH,
                "bag_code": "RW-BAG-06-A2",
                "status": "已签发",
            },
            "dispatcher",
        )
    # 被挡后不得留下正式行。
    assert env.sealed_count("RW-PACK-06-A2") == 0
    rows = [r for r in env.packs.list_items() if r["pack_no"] == "RW-PACK-06-A2"]
    assert rows == [] or all(r["status"] != "已签发" for r in rows)


def test_a_observer_token_cannot_sign(env):
    # 只读账号（observer）不得触发签发写口。
    observer = env.auth.login("observer", "coffroast")
    st, _data = _json(
        env.call("POST", f"/api/packs/{env.pid}/sign", {}, tok=observer)
    )
    assert st == 403
    assert env.packs.get_item(env.pid)["status"] == "草稿"
