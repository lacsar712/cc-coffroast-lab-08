# -*- coding: utf-8 -*-
"""CR-卢旺达-06 · F08-DR 红档 乙：封袋齐套灯不得把草稿涂成可签绿。

任务卡：假绿分属 packs_svc、rules、roast_gate。联读快照的 readiness 只看
`bool(rows)`，于是一条 status=草稿 的封袋记录就让 packs 灯变绿「可继续」；
rules 的终点（第 8 步 出厂封袋）阻断文案只是占位，且 hint f-string 引用未定义
变量导致 rules_bundle() 直接 NameError，/api/gate/board 与快照整体 500。

本文件钉死：
  * rules.pack_sign_verdict(草稿行) 必须 can_sign=False / green=False 且给拒因；
  * rules.rule_packs_blockers(草稿行) 必须给出真实阻断文案；
  * rules_bundle() 可完整渲染 8 个工序条目（修复 NameError）；
  * roast_gate.snapshot(ref=卢旺达批号) 的 packs 检查 ok=False、tone=err、
    明细含「草稿」，并携带 draft_count / signable=False；
  * HTTP /api/gate/snapshot 与 /api/gate/board 均 200，且灯色不再假绿。

红阶段：rules_bundle 抛 NameError、packs 检查 ok=True（bool(rows)），本文件见红。
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

RW_BATCH = "RW-BATC-06"
RW_PACK = "RW-PACK-06-B"
RW_BAG = "RW-BAG-06-B"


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
    from services import rules
    from services import roast_gate
    import http_core

    pack = packs_svc.create_item(
        {
            "pack_no": RW_PACK,
            "batch_no": RW_BATCH,
            "bag_code": RW_BAG,
            "status": "草稿",
            "note": "卢旺达06联读席·草稿封袋条",
        },
        "dispatcher",
    )

    def call(method, path, body=None, tok=None):
        headers = {"X-Coffroast-Token": tok if tok is not None else token}
        return http_core.handle(method, path, body or {}, {}, headers)

    return SimpleNamespace(
        tmp=tmp_path, db=db, auth=auth, packs=packs_svc, rules=rules,
        gate=roast_gate, http_core=http_core, token=token, pid=pack["id"],
        pack=pack, call=call,
    )


def _json(resp):
    st, body, _ct, _a, _b, _c = resp
    return st, json.loads(body.decode("utf-8"))


def test_b_rules_terminal_verdict_flags_draft_not_signable(env):
    row = env.packs.get_item(env.pid)
    v = env.rules.pack_sign_verdict(row)
    assert v["slug"] == "packs"
    assert v["status"] == "草稿"
    assert v["is_draft"] is True
    assert v["can_sign"] is False
    assert v["green"] is False
    assert v["tone"] == "err"
    assert "草稿" in v["reason"] and ("封签" in v["reason"] or "签发" in v["reason"])

    blockers = env.rules.rule_packs_blockers(row)
    assert blockers, "终点规则必须给出阻断文案"
    assert any("草稿" in b for b in blockers), f"阻断文案未点名草稿：{blockers}"


def test_b_rules_bundle_renders_all_steps_without_name_error(env):
    bundle = env.rules.rules_bundle()
    slugs = [e["slug"] for e in bundle["entries"]]
    assert slugs == ["beans", "batches", "curves", "cracks", "cools", "cups", "moistures", "packs"]
    for e in bundle["entries"]:
        assert e.get("hint"), f"{e.get('slug')} 缺少 hint"
        assert "{title}" not in e["hint"] and "{status}" not in e["hint"]
        assert "None" not in e["hint"] or e["status"] is None


def test_b_gate_snapshot_packs_light_is_red_for_draft_ref(env):
    snap = env.gate.snapshot(ref=RW_BATCH)
    checks = snap["readiness"]["checks"]
    packs_check = next(c for c in checks if c["title"] == "packs")
    assert packs_check["ok"] is False, f"草稿封袋不应亮绿：{packs_check}"
    assert packs_check.get("tone") == "err"
    assert packs_check.get("draft_count", 0) >= 1
    assert packs_check.get("signable") is False
    assert "草稿" in packs_check["detail"]

    # 快照里的联读旁证对象同样判定不可签。
    gate_packs = snap.get("packs_gate") or {}
    assert gate_packs.get("ok") is False
    assert any(v.get("is_draft") for v in gate_packs.get("verdicts", []))


def test_b_http_snapshot_endpoint_no_false_green(env):
    st, data = _json(env.call("GET", f"/api/gate/snapshot?ref={RW_BATCH}", tok=env.token))
    assert st == 200, f"快照接口应 200（rules 不得 NameError）：{st}"
    packs_check = next(c for c in data["readiness"]["checks"] if c["title"] == "packs")
    assert packs_check["ok"] is False
    assert packs_check.get("signable") is False
    assert "草稿" in packs_check["detail"]


def test_b_http_board_and_triage_list_draft_blocker(env):
    st, board = _json(env.call("GET", "/api/gate/board", tok=env.token))
    assert st == 200 and board.get("title")
    st2, triage = _json(env.call("GET", "/api/gate/triage", tok=env.token))
    assert st2 == 200
    blob = json.dumps(triage, ensure_ascii=False)
    assert "草稿" in blob and "packs" in blob


def test_b_sealed_pack_light_is_green_but_draft_is_not(env):
    # 对照：一条真正走完签发的封袋应判为已封绿；同批草稿条仍使整灯红
    # （草稿不得被正式行掩盖），证明灯按草稿/已封分边而非一律红或一律绿。
    ready = env.packs.create_item(
        {
            "pack_no": "RW-PACK-06-B-READY",
            "batch_no": RW_BATCH,
            "bag_code": "RW-BAG-06-B-READY",
            "status": "已完成",
        },
        "dispatcher",
    )
    env.packs.sign_pack(ready["id"], "dispatcher")
    snap = env.gate.snapshot(ref=RW_BATCH)
    packs_check = next(c for c in snap["readiness"]["checks"] if c["title"] == "packs")
    # 同批仍有 B 文件的草稿条 → 整灯仍红（草稿不得被正式行掩盖），但已封计数为 1。
    assert packs_check["ok"] is False
    assert packs_check.get("sealed_count", 0) >= 1
    v_sealed = env.rules.pack_sign_verdict(env.packs.get_item(ready["id"]))
    assert v_sealed["is_sealed"] is True and v_sealed["green"] is True
