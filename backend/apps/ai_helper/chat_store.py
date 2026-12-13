# -*- coding: utf-8 -*-
"""聊天公共层：消息结构、上下文截取、上下文转换。

AI 助手与 AI 探索工作台共用这一份实现，避免两套逻辑各写一遍：
  - 消息统一为 {'role': 'system'|'user'|'assistant', 'content': str, 'ts': int}
  - 截取一律「从最新一条往前」累计，超出即丢最早的
  - 提交给网关前用 to_context() 去掉 ts 等只用于展示的字段

后续新增聊天窗口时直接复用，不要另写一套截断或消息结构。
"""
import json
import logging
import time

logger = logging.getLogger(__name__)

ROLES = ('system', 'user', 'assistant')

# 默认上限：所有聊天窗口共用同一套参数（50 条 / 50000 字）
DEFAULT_MAX_MESSAGES = 50
DEFAULT_MAX_CHARS = 50000


def now_ms():
    return int(time.time() * 1000)


def make_message(role, content, ts=None):
    """构造一条标准消息。"""
    return {'role': role if role in ROLES else 'user',
            'content': content or '',
            'ts': ts if ts is not None else now_ms()}


def trim_messages(messages, max_messages=DEFAULT_MAX_MESSAGES, max_chars=DEFAULT_MAX_CHARS):
    """从最新一条往前截取：先按条数，再按字符总量。最新的必定保留。

    system 消息不参与截断时，请先用 split_system() 分出再单独传回。
    """
    kept = list(messages or [])[-int(max_messages):]
    total, out = 0, []
    for m in reversed(kept):
        size = len(m.get('content') or '')
        if out and total + size > max_chars:
            break
        out.append(m)
        total += size
    out.reverse()
    return out


def split_system(messages):
    """分出开头的 system 消息与其余消息，返回 (system 列表, 其余列表)。"""
    head = []
    rest = list(messages or [])
    while rest and rest[0].get('role') == 'system':
        head.append(rest.pop(0))
    return head, rest


def trim_context(messages, max_messages=DEFAULT_MAX_MESSAGES, max_chars=DEFAULT_MAX_CHARS):
    """截断上下文：开头的 system 消息原样保留，其余按 trim_messages 规则截取。"""
    head, rest = split_system(messages)
    before = len(rest)
    rest = trim_messages(rest, max_messages=max_messages, max_chars=max_chars)
    if len(rest) != before:
        logger.info('聊天上下文截断 %d → %d 条', before, len(rest))
    return head + rest


def to_context(messages):
    """转成提交给网关的消息：只保留 role/content，去掉 ts 等展示字段。"""
    return [{'role': m['role'], 'content': m['content']}
            for m in messages or []
            if m.get('role') in ('user', 'assistant')
            and (m.get('content') or '').strip()]


def load_json_list(raw):
    """把数据库里存的 JSON 数组读成消息列表；解析失败返回空列表。"""
    try:
        items = json.loads(raw or '[]')
    except ValueError:
        return []
    return items if isinstance(items, list) else []


def dump_json_list(messages):
    return json.dumps(messages or [], ensure_ascii=False)
