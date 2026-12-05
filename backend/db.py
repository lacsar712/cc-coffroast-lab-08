# -*- coding: utf-8 -*-
from __future__ import annotations
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DATA = Path(os.environ.get("COFFROAST_DATA") or "/data")
DB_PATH = DATA / "coffroast.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS green_bean(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  bean_lot TEXT NOT NULL,
  origin TEXT NOT NULL,
  kg REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS roast_batch(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  batch_no TEXT NOT NULL,
  bean_lot TEXT NOT NULL,
  charge_kg REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS roast_curve(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  curve_no TEXT NOT NULL,
  batch_no TEXT NOT NULL,
  ramp_c REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS first_crack(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  crack_no TEXT NOT NULL,
  batch_no TEXT NOT NULL,
  crack_c REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS bean_cool(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cool_no TEXT NOT NULL,
  batch_no TEXT NOT NULL,
  exit_c REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS cup_color(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cup_no TEXT NOT NULL,
  batch_no TEXT NOT NULL,
  agtron REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS moisture_recheck(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  moist_no TEXT NOT NULL,
  batch_no TEXT NOT NULL,
  pct REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS pack_seal(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pack_no TEXT NOT NULL,
  batch_no TEXT NOT NULL,
  bag_code TEXT NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT,
  reject_reason TEXT,
  signed_at TEXT,
  sign_actor TEXT
);
-- 正式封签轨（正式集合）：一条封袋样至多一行正式封签，UNIQUE(pack_id) 是
-- 同窗双抢签发时的数据库级兜底，配合 packs_svc 的 BEGIN IMMEDIATE 互斥。
CREATE TABLE IF NOT EXISTS pack_sign_ledger(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pack_id INTEGER NOT NULL UNIQUE,
  pack_no TEXT NOT NULL,
  batch_no TEXT NOT NULL,
  bag_code TEXT NOT NULL,
  seal_no TEXT UNIQUE,
  draft_fingerprint TEXT,
  status TEXT NOT NULL,
  actor TEXT,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password TEXT NOT NULL,
  role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  table_name TEXT, row_id INTEGER, action TEXT, detail TEXT, actor TEXT, created_at TEXT
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        # 轻量迁移：旧库的 pack_seal 没有签发拒因/封签时间列时补齐。
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(pack_seal)").fetchall()}
        for name, ddl in (
            ("reject_reason", "TEXT"),
            ("signed_at", "TEXT"),
            ("sign_actor", "TEXT"),
        ):
            if name not in cols:
                conn.execute(f"ALTER TABLE pack_seal ADD COLUMN {name} {ddl}")
        conn.commit()


def audit(table: str, row_id: int, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
            (table, row_id, action, detail, actor, now_iso()),
        )
        conn.commit()
