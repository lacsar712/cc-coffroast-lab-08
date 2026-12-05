#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CR-卢旺达-06 · F08-DR 并发双请求抢签发脚本（双联读员同刻抬封）。

对一个正在运行的 coffroast 服务发起两组「同一样本、两个并发请求」：

  1) 草稿封袋样：两端同时 POST /api/packs/{id}/sign 抬签
       期望：两端都被拒（400 draft_not_sealed / 409），封袋条状态保持「草稿」，
             reject_reason 留在封袋条，正式已封列对该 pack_no 零增、仍只有一条。
  2) 已完成可签样：两端同时抢签
       期望：恰好一个 200、另一个 409/400 冲突；pack_seal 仅一行「已签发」，
             /api/packs/split 的正式签簿对该 pack_id 恰好一行（不并写两份）。

用法：
  python3 scripts/concurrent_sign_pack.py --base-url http://127.0.0.1:13900
  python3 scripts/concurrent_sign_pack.py            # 默认 13900
退出码：全部 invariant 守住为 0，否则 1。
仅用 Python 标准库。
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import urllib.error
import urllib.request


def http_request(method: str, url: str, token: str | None = None,
                 body: dict | None = None, timeout: int = 30):
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    if token:
        headers["X-Coffroast-Token"] = token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:  # noqa: BLE001
            return e.code, {"_raw": raw}
    except Exception as e:  # noqa: BLE001 - 连接类错误也要进报告
        return 0, {"_error": f"{type(e).__name__}: {e}"}


def login(base: str, user: str, password: str) -> str:
    st, data = http_request("POST", base + "/api/login",
                           body={"username": user, "password": password})
    if st != 200 or not data.get("token"):
        raise RuntimeError(f"登录失败 HTTP {st}: {data}")
    return data["token"]


def create_pack(base: str, token: str, pack_no: str, status: str, note: str) -> dict:
    st, data = http_request("POST", base + "/api/packs", token=token, body={
        "pack_no": pack_no,
        "batch_no": "RW-BATC-06",
        "bag_code": pack_no.replace("RW-", "RW-BAG-", 1),
        "status": status,
        "note": note,
    })
    if st != 200 or not data.get("item"):
        raise RuntimeError(f"创建封袋 {pack_no} 失败 HTTP {st}: {data}")
    return data["item"]


def race_sign(base: str, token: str, pack_id: int, n: int = 2):
    """n 个线程在同一屏障后同时 POST 签发口，返回 [(status, data)]。"""
    barrier = threading.Barrier(n)
    results: list[tuple[int, dict]] = []
    lock = threading.Lock()

    def worker():
        barrier.wait(timeout=30)
        st, data = http_request("POST", f"{base}/api/packs/{pack_id}/sign", token=token, body={})
        with lock:
            results.append((st, data))

    threads = [threading.Thread(target=worker, name=f"joint-reader-{i}") for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
        if t.is_alive():
            raise RuntimeError("并发请求线程超时")
    return results


def list_packs(base: str, token: str) -> list[dict]:
    st, data = http_request("GET", base + "/api/packs", token=token)
    if st != 200:
        raise RuntimeError(f"读取封袋列表失败 HTTP {st}: {data}")
    return data.get("items", [])


def split_view(base: str, token: str) -> dict:
    st, data = http_request("GET", base + "/api/packs/split", token=token)
    if st != 200:
        raise RuntimeError(f"读取分边视图失败 HTTP {st}: {data}")
    return data


def main() -> int:
    ap = argparse.ArgumentParser(description="CR-卢旺达-06 封袋签发并发抢签脚本")
    ap.add_argument("--base-url", default="http://127.0.0.1:13900")
    ap.add_argument("--user", default="dispatcher")
    ap.add_argument("--password", default="coffroast")
    args = ap.parse_args()
    base = args.base_url.rstrip("/")

    failures: list[str] = []
    prints = []

    def log(line: str):
        prints.append(line)
        print(line, flush=True)

    log(f"== CR-卢旺达-06 F08-DR 并发抢签巡检 · {base} · {time.strftime('%Y-%m-%d %H:%M:%S')} ==")
    try:
        token = login(base, args.user, args.password)
        log(f"[login] {args.user} 取得 token（{token[:8]}…）")
    except Exception as e:  # noqa: BLE001
        log(f"[FATAL] {e}")
        log("RESULT: FAIL（服务未就绪或登录失败；请先启动 backend，例如 COFFROAST_PORT=13900 python -m main）")
        return 1

    tag = f"{int(time.time())}-{threading.get_ident() % 100000}"

    # ---- 场景 1：草稿样双端同刻抬签，必须双拒、零正式增、拒因留条 ----
    draft_no = f"RW-RACE-DRAFT-{tag}"
    draft = create_pack(base, token, draft_no, "草稿", "并发脚本·草稿偷签发样")
    log(f"[draft] 建好草稿封袋 id={draft['id']} pack_no={draft_no} status=草稿")
    dres = race_sign(base, token, draft["id"])
    log(f"[draft] 双请求响应：{[(st, (d.get('code') or d.get('error') or '')) for st, d in dres]}")
    d_statuses = [st for st, _ in dres]
    if any(200 <= st < 300 for st in d_statuses):
        failures.append(f"草稿并发抬签出现成功响应 {d_statuses}（草稿冒充已封签）")
    if not all(st in (400, 409) for st in d_statuses):
        failures.append(f"草稿并发抬签状态码异常 {d_statuses}")

    items = list_packs(base, token)
    d_rows = [r for r in items if r.get("pack_no") == draft_no]
    if len(d_rows) != 1:
        failures.append(f"草稿样本封袋条数量={len(d_rows)}，期望恰好 1（不得叠行）")
    else:
        row = d_rows[0]
        if row.get("status") != "草稿":
            failures.append(f"草稿条并发后状态={row.get('status')}，期望保持草稿")
        if not (row.get("reject_reason") or "【签发拒因】" in (row.get("note") or "")):
            failures.append("拒因未留在封袋条 reject_reason/note")
        sealed = [r for r in d_rows if r.get("status") in ("已签发", "已封")]
        if sealed:
            failures.append("草稿样本出现已封签行，正式列上涨")
        log(f"[draft] 收口核对：status={row.get('status')} reject_reason={row.get('reject_reason') or '（见note标记）'} "
            f"正式行={len(sealed)} 封袋条={len(d_rows)}")

    # ---- 场景 2：可签样双端抢签，恰好一成一冲突，签簿一行 ----
    ready_no = f"RW-RACE-READY-{tag}"
    ready = create_pack(base, token, ready_no, "已完成", "并发脚本·正式抢签样")
    log(f"[ready] 建好可签封袋 id={ready['id']} pack_no={ready_no} status=已完成")
    rres = race_sign(base, token, ready["id"])
    log(f"[ready] 双请求响应：{[(st, (d.get('code') or d.get('error') or '')) for st, d in rres]}")
    r_statuses = [st for st, _ in rres]
    wins = [st for st in r_statuses if 200 <= st < 300]
    conflicts = [st for st in r_statuses if st in (409, 400)]
    if len(wins) != 1:
        failures.append(f"可签样抢签成功数={len(wins)}（statuses={r_statuses}），期望恰好 1")
    if len(conflicts) != 1:
        failures.append(f"可签样抢签冲突数={len(conflicts)}（statuses={r_statuses}），期望落败端 409/400")

    items = list_packs(base, token)
    r_rows = [r for r in items if r.get("pack_no") == ready_no]
    if len(r_rows) != 1 or r_rows[0].get("status") != "已签发":
        failures.append(f"可签样收口行异常：{[(r.get('id'), r.get('status')) for r in r_rows]}")
    else:
        log(f"[ready] 收口核对：唯一封袋行 id={r_rows[0]['id']} status={r_rows[0]['status']} "
            f"seal_no/签簿见 split")

    split = split_view(base, token)
    ledger_hits = [l for l in split.get("ledger", []) if l.get("pack_id") == ready["id"]]
    if len(ledger_hits) != 1:
        failures.append(f"正式签簿 pack_id={ready['id']} 行数={len(ledger_hits)}，期望恰好 1（双写）")
    else:
        log(f"[ready] 签簿唯一行：seal_no={ledger_hits[0].get('seal_no')} "
            f"draft_fp={ledger_hits[0].get('draft_fingerprint')} status={ledger_hits[0].get('status')}")

    # ---- 汇总 ----
    log("")
    if failures:
        for f in failures:
            log(f"[FAIL] {f}")
        log("RESULT: FAIL —— 草稿禁冒充/并发只成一份的 invariant 被打破")
        return 1
    log("全部 invariant 守住：草稿双抢双拒且正式零增、拒因留条；可签双抢一成一冲突、签簿唯一。")
    log("RESULT: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
