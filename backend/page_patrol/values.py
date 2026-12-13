# -*- coding: utf-8 -*-
"""
步骤值的结构化解析（页面巡检方案 5.2）。

步骤里的数据只有三种来源，全部用结构化字段表示，不做字符串里的 {{}} 替换：

  {"kind": "literal", "text": "auto_2026"}                      固定值
  {"kind": "run", "name": "ts"}                                 运行变量（ts / user_name）
  {"kind": "cache", "file": "kol_sys", "key": "nickname"}       读缓存

一次运行的上下文 RunContext 只生成一次 ts / user_name，所有步骤共用。
缓存读写统一经过本模块，文件位置与缓存目录与写入方一致。
"""
import json
import os
from datetime import datetime, timedelta, timezone

KINDS = ('literal', 'run', 'cache', 'concat')
RUN_NAMES = ('ts', 'user_name')
# 与 patrol_core.CACHE_DIR 同源：backend/data/page_patrol_cache（统一缓存目录，页面巡检方案 5.2）
CACHE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'data', 'page_patrol_cache')


class ValueError_(ValueError):
    """值结构或取值失败（区别于普通 ValueError，便于上层报告为「步骤数据有误」）。"""


def make_ts():
    """时间戳 yyyyMMddHHmmss（UTC+8）。"""
    return datetime.now(timezone(timedelta(hours=8))).strftime('%Y%m%d%H%M%S')


class RunContext:
    """一次运行的变量上下文：ts / user_name 只生成一次，全程共用。"""

    def __init__(self, user_name='', ts=None):
        self.ts = ts or make_ts()
        self.user_name = user_name or ''

    def run_var(self, name):
        if name == 'ts':
            return self.ts
        if name == 'user_name':
            return self.user_name
        raise ValueError_(f'未知的运行变量：{name}（只支持 {"、".join(RUN_NAMES)}）')


def validate_value(v, where=''):
    """校验一个值结构是否合法。不合法抛 ValueError_。"""
    if not isinstance(v, dict) or v.get('kind') not in KINDS:
        raise ValueError_(f'{where}值结构不合法：需要 {{"kind": literal|run|cache, ...}}')
    kind = v['kind']
    if kind == 'literal' and not isinstance(v.get('text'), str):
        raise ValueError_(f'{where}literal 缺少 text')
    if kind == 'run' and v.get('name') not in RUN_NAMES:
        raise ValueError_(f'{where}run 的 name 只能是 {"、".join(RUN_NAMES)}')
    if kind == 'cache' and (not v.get('file') or not v.get('key')):
        raise ValueError_(f'{where}cache 缺少 file 或 key')
    if kind == 'concat':
        parts = v.get('parts')
        if not isinstance(parts, list) or not parts:
            raise ValueError_(f'{where}concat 需要非空 parts 数组')
        for p in parts:
            validate_value(p, where=where)
    return v


def cache_path(file_name):
    return os.path.join(CACHE_DIR, f'{file_name}.json')


def read_cache(file_name, key, group=None):
    """读缓存节点。结构：文件 → 分组 → 节点（与 data/page_patrol_cache/*.json 一致）。

    group 为分组名（如 kol_sys）；缺省时节点直接位于文件顶层。
    文件、分组或节点不存在都抛 ValueError_（不静默为空）。
    """
    path = cache_path(file_name)
    if not os.path.isfile(path):
        raise ValueError_(f'缓存文件不存在：{file_name}.json（需要先由上游用例写入）')
    with open(path, encoding='utf-8') as f:
        data = json.load(f)
    container = data
    if group is not None:
        if group not in data:
            raise ValueError_(f'缓存文件 {file_name}.json 中没有分组「{group}」')
        container = data[group]
    if key not in container:
        raise ValueError_(f'缓存 {file_name}.json 的「{group or "顶层"}」中没有节点「{key}」')
    return container[key]


def write_cache(file_name, key, value, group=None):
    """写缓存节点：文件 → 分组 → 节点。读出整份、只改该节点、原子写回，其它分组与节点保持不变。"""
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = cache_path(file_name)
    data = {}
    if os.path.isfile(path):
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    if group is None:
        data[key] = value
    else:
        bucket = data.get(group)
        if not isinstance(bucket, dict):
            bucket = {}
            data[group] = bucket
        bucket[key] = value
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return path


def resolve(v, ctx):
    """把一个值结构解析为具体字符串。cache 节点的值会被转为字符串。"""
    validate_value(v)
    kind = v['kind']
    if kind == 'literal':
        return v['text']
    if kind == 'run':
        return ctx.run_var(v['name'])
    if kind == 'concat':
        return ''.join(resolve(p, ctx) for p in v['parts'])
    return str(read_cache(v['file'], v['key'], group=v.get('group')))


def value_of_step(step):
    """步骤的值结构（无值返回 None）。"""
    v = step.get('value')
    return validate_value(v, where=f'步骤 {step.get("seq")} ') if v is not None else None
