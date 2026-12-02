# -*- coding: utf-8 -*-
"""认证与会话管理。

凭据查找顺序(找到即用):
  1. 环境变量 WQF_CREDENTIALS 指向的 JSON 文件 {"email":..., "password":...}
  2. 本项目根目录 brain_credentials.txt(同格式, 已被 .gitignore 排除)
  3. 本项目根目录 .env 中的 WQ_USERNAME / WQ_PASSWORD
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import requests

API_BASE = "https://api.worldquantbrain.com"
ROOT = Path(__file__).resolve().parent.parent


def load_credentials() -> tuple[str, str]:
    env_path = os.environ.get("WQF_CREDENTIALS")
    candidates = [Path(env_path)] if env_path else []
    candidates += [ROOT / "brain_credentials.txt"]
    for p in candidates:
        if p.exists():
            c = json.loads(p.read_text(encoding="utf-8"))
            return c["email"], c["password"]
    envf = ROOT / ".env"
    if envf.exists():
        kv = {}
        for line in envf.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                kv[k.strip()] = v.strip()
        if "WQ_USERNAME" in kv and "WQ_PASSWORD" in kv:
            return kv["WQ_USERNAME"], kv["WQ_PASSWORD"]
    raise FileNotFoundError(
        "未找到凭据: 设置 WQF_CREDENTIALS, 或在项目根放 brain_credentials.txt / .env"
    )


def login(session: requests.Session | None = None) -> requests.Session:
    """认证并返回带 cookie 的 Session。凭据只用不打印。"""
    s = session or requests.Session()
    email, password = load_credentials()
    r = s.post(f"{API_BASE}/authentication", auth=(email, password), timeout=30)
    r.raise_for_status()
    return s
