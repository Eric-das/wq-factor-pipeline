# -*- coding: utf-8 -*-
"""目录只读 connector。

数据目录(研究环境 / 数据集 / 字段元数据)全量入库到 PostgreSQL(schema wq),
本模块只 SELECT, 不写库。

配置: 项目根 .env 的 DB_HOST / DB_PORT / DB_NAME / DB_USER / DB_PASSWORD
(解析方式同 brain_platform/auth.py, 不依赖 dotenv)。
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

ROOT = Path(__file__).resolve().parent.parent

_engine: Engine | None = None


def _load_db_config() -> dict[str, str]:
    envf = ROOT / ".env"
    if not envf.exists():
        raise FileNotFoundError(f"缺 {envf}: 需要 DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD")
    kv = {}
    for line in envf.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            kv[k.strip()] = v.strip()
    missing = [k for k in ("DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD")
               if not kv.get(k)]
    if missing:
        raise RuntimeError(f".env 缺变量: {missing}")
    return kv


def get_engine() -> Engine:
    """惰性单例;pool_pre_ping 防 PG 重启后的死连接。"""
    global _engine
    if _engine is None:
        kv = _load_db_config()
        _engine = create_engine(
            "postgresql+psycopg://",
            connect_args={
                "host": kv["DB_HOST"], "port": int(kv["DB_PORT"]),
                "dbname": kv["DB_NAME"], "user": kv["DB_USER"],
                "password": kv["DB_PASSWORD"],
            },
            pool_pre_ping=True,
        )
    return _engine


def find_fields(keywords: list[str], region: str, field_types: list[str] | None = None,
                min_coverage: float = 0.0, max_alphas: int | None = None,
                search_desc: bool = True, search_id: bool = True,
                limit: int = 200) -> pd.DataFrame:
    """按假设关键词在某 region 查候选字段,按拥挤度(alphas)降序。

    一个字段跨多个 universe/delay 时聚合取 MAX。
    读法:冷门(低 alphas)+ 高 coverage + MATRIX = 甜点。
    """
    params: dict = {"region": region, "min_cov": float(min_coverage)}
    clauses = []
    for i, kw in enumerate(keywords):
        p = f"kw{i}"
        params[p] = f"%{kw.lower()}%"
        parts = []
        if search_desc:
            parts.append(f"lower(f.raw_metadata->>'description') LIKE :{p}")
        if search_id:
            parts.append(f"lower(f.field_id) LIKE :{p}")
        clauses.append("(" + " OR ".join(parts) + ")")
    kw_sql = "(" + " OR ".join(clauses) + ")" if clauses else "TRUE"
    type_sql = ""
    if field_types:
        ins = ",".join(f"'{t}'" for t in field_types)
        type_sql = f"AND f.field_type IN ({ins})"
    having_alpha = ""
    if max_alphas is not None:
        params["max_alphas"] = int(max_alphas)
        having_alpha = "AND max((f.raw_metadata->>'alphaCount')::int) <= :max_alphas"
    q = text(f"""
        SELECT f.dataset_id, f.field_id,
               max(f.field_type)                                            AS type,
               round(max((f.raw_metadata->>'coverage')::float)::numeric, 3) AS coverage,
               max((f.raw_metadata->>'alphaCount')::int)                    AS alphas,
               max((f.raw_metadata->>'userCount')::int)                     AS users,
               max(f.raw_metadata->>'dateCreated')                          AS created,
               round(max((f.raw_metadata->>'pyramidMultiplier')::float)::numeric, 2) AS pyramid,
               max(f.raw_metadata->>'description')                          AS description
        FROM wq.fields f JOIN wq.research_environments e USING (environment_id)
        WHERE e.region = :region AND {kw_sql} {type_sql}
        GROUP BY f.dataset_id, f.field_id
        HAVING max((f.raw_metadata->>'coverage')::float) >= :min_cov {having_alpha}
        ORDER BY alphas DESC NULLS LAST, coverage DESC
        LIMIT {int(limit)}
    """)
    return pd.read_sql(q, get_engine(), params=params)


def field_scopes(field_id: str, region: str | None = None) -> pd.DataFrame:
    """一个字段在哪些 (region, delay, universe) 可用 —— 用来定 sim settings。

    注意入库时做过采集优化:每个 region+delay+dataset 组只入库了 declared
    fieldCount 最大的 universe;字段清单是全的,但"字段 × universe"矩阵不全。
    没查到某 universe ≠ 字段在该 universe 不存在,定盘口前以平台实测为准。
    """
    params: dict = {"fid": field_id}
    region_sql = ""
    if region:
        params["region"] = region
        region_sql = "AND e.region = :region"
    q = text(f"""
        SELECT e.region, e.delay, e.universe, f.dataset_id, f.field_type AS type,
               round((f.raw_metadata->>'coverage')::float::numeric, 3) AS coverage,
               (f.raw_metadata->>'alphaCount')::int                    AS alphas,
               (f.raw_metadata->>'userCount')::int                     AS users
        FROM wq.fields f JOIN wq.research_environments e USING (environment_id)
        WHERE f.field_id = :fid {region_sql}
        ORDER BY e.region, e.delay, e.universe
    """)
    return pd.read_sql(q, get_engine(), params=params)
