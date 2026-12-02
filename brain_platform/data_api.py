# -*- coding: utf-8 -*-
"""数据目录 API: /data-sets 与 /data-fields 的分页拉取。

单一事实源: 目录拉取只有这一套实现, 防两套实现漂移。
get_func 统一为 callable(url) -> Response, 这样裸 session.get 和限速客户端的
client.get 都能直接塞进来。
"""
from __future__ import annotations

from typing import Callable

API_BASE = "https://api.worldquantbrain.com"


def _paginate(get_func: Callable, query_tpl: str, page_size: int) -> list[dict]:
    first = get_func(query_tpl.format(offset=0))
    if first.status_code != 200:
        raise RuntimeError(f"目录拉取失败: HTTP {first.status_code} {first.text[:200]}")
    payload = first.json()
    results = list(payload.get("results", []))
    for offset in range(page_size, payload.get("count", 0), page_size):
        r = get_func(query_tpl.format(offset=offset))
        if r.status_code == 200:
            results.extend(r.json().get("results", []))
    return results


def fetch_datasets(get_func: Callable, settings: dict, *,
                   base_url: str = API_BASE, page_size: int = 50) -> list[dict]:
    """拉取一个研究环境(region+delay+universe)下的全部数据集元数据。"""
    tpl = (
        f"{base_url}/data-sets?"
        f"instrumentType={settings['instrumentType']}&region={settings['region']}"
        f"&delay={settings['delay']}&universe={settings['universe']}"
        f"&limit={page_size}&offset={{offset}}"
    )
    return _paginate(get_func, tpl, page_size)


def fetch_data_fields(get_func: Callable, dataset_id: str, settings: dict, *,
                      base_url: str = API_BASE, page_size: int = 50) -> list[dict]:
    """拉取一个数据集在给定研究环境下的全部字段元数据。"""
    tpl = (
        f"{base_url}/data-fields?"
        f"instrumentType={settings['instrumentType']}&region={settings['region']}"
        f"&delay={settings['delay']}&universe={settings['universe']}"
        f"&dataset.id={dataset_id}&limit={page_size}&offset={{offset}}"
    )
    return _paginate(get_func, tpl, page_size)
