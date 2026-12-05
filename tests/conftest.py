# -*- coding: utf-8 -*-
"""pytest 引导：把 backend/ 放进 sys.path，并给后端一个可写的默认数据目录。

各 CR 切口红档（tests/test_cr_f08_dr_*.py）自带 tmp_path 隔离与 db 重指，
本文件只保证无论从仓库根、backend/ 还是单文件调用 pytest，
`import db / seed / services.* / http_core` 都能解析。
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"

if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

# 后端 db.DATA 在首次 import db 时按环境变量绑定；给一个会话级可写默认值，
# 避免原始 test_seed/test_main_chain 在无 COFFROAST_DATA 时落到不可写的 /data。
os.environ.setdefault("COFFROAST_DATA", tempfile.mkdtemp(prefix="coffroast-pytest-"))
os.environ.setdefault("LAB_FRONTEND", str(FRONTEND))
