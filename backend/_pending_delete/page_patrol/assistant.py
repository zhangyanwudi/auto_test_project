# -*- coding: utf-8 -*-
"""
页面 AI 助手（@基建平台巡检）的后端封装：把聊天工具调用转换为 requirements / 引擎操作。

约定（页面巡检方案 17 节）：
  - case 名称即目标：「模块--页面--操作」，如「订单管理--合同管理--新建合同」
  - requirements：page_patrol/requirements/<名称>.md，只能由用户确认后保存
  - 预期操作 JSON：page_patrol/plans/<名称>.json
  - 写入边界确认：只能在用户明确确认后调用 confirm_write（由聊天工具的 user_confirmed 参数体现）
本模块不做页面操作；浏览器相关只经 engine 调用。
"""
import os
import re

from page_patrol import engine, store

PATROL_DIR = os.path.dirname(os.path.abspath(__file__))
REQUIREMENTS_DIR = os.path.join(PATROL_DIR, 'requirements')
PLANS_DIR = store.PLANS_DIR
_NAME_RE = re.compile(r'^[^\s\-]+(?:--[^\s\-]+){2}$')
_CONFIRM_TEXTS = ('确认', '是', '同意', 'yes', 'y', '确认写入')


def check_name(name):
    """名称必须是「模块--页面--操作」三段。不合法抛 ValueError。"""
    name = (name or '').strip()
    if not _NAME_RE.match(name):
        raise ValueError(f'名称必须是「模块--页面--操作」三段，当前：{name!r}')
    return name


def _paths(name):
    return os.path.join(REQUIREMENTS_DIR, f'{name}.md'), os.path.join(PLANS_DIR, f'{name}.json')


def save_requirements(name, content, overwrite=False, user_reply='', auto=False):
    """保存 requirements（用户确认后调用）。

    - 同名 requirements 已存在：overwrite=False 时拒绝；True 时覆盖，并在返回值中标记 overwritten。
    - 同名预期 JSON 未完成（status 非 ready）：清掉，让新草稿从头开始，返回 cleared_plan=True。
    - 同名预期 JSON 已完成（ready）：拒绝保存，避免与新草稿内容不一致，需用户明确处理。
    """
    name = check_name(name)
    # auto=True 仅用于「@基建平台巡检 <描述>」路径：用户已在指令中给出描述，草稿由 AI 生成后直接保存并探索，
    # 不经过「确认」。其余路径仍必须用户明确回复「确认」。
    if not auto and (user_reply or '').strip().lower() not in _CONFIRM_TEXTS:
        raise ValueError('未收到用户「确认」，草稿未保存；请先输出完整草稿，等待用户回复「确认」')
    bad = engine.check_draft_sentences(content)
    if bad:
        raise ValueError('草稿含不支持的句式（需符合页面巡检方案 8.1）：' + '；'.join(bad[:5]))
    spec_path, plan_path = _paths(name)
    overwritten = os.path.exists(spec_path)
    if overwritten and not overwrite:
        raise ValueError(f'requirements 已存在：{name}.md（如需覆盖请确认后传 overwrite）')
    cleared_plan = False
    if os.path.isfile(plan_path):
        plan = store.load_plan(plan_path)
        if plan.get('status') == 'ready':
            raise ValueError(f'预期 JSON 已完成（ready）：{name}.json，与新草稿可能不一致，请先人工确认是否删除该文件')
        os.remove(plan_path)
        cleared_plan = True
    os.makedirs(REQUIREMENTS_DIR, exist_ok=True)
    tmp = spec_path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(content)
    try:
        engine.parse_spec(tmp)  # 解析校验：页面路径、编号步骤
    except Exception:
        os.remove(tmp)
        raise
    os.replace(tmp, spec_path)
    return {'path': spec_path, 'overwritten': overwritten, 'cleared_plan': cleared_plan}


STATUS_ICON = {'ok': '✅', 'failed': '❌', 'boundary': '⏸'}


def format_event(ev):
    """把步骤事件转为一行文字：序号、原文（已替换值）、状态、复用/AI 来源。"""
    head = f"{ev['seq']}. {ev['text']}"
    if ev['status'] == 'ok':
        src = f"{ev['source']}：方法 {ev['method_id']}" if ev.get('method_id') else ev.get('source', '')
        extra = f"（{ev['detail']}）" if ev.get('detail') else ''
        return f"{head} ✅ {src}{extra}"
    if ev['status'] == 'failed':
        return f"{head} ❌ {ev.get('detail', '')}"
    if ev['status'] == 'boundary':
        return f"{head} ⏸ 写入边界，待确认（未执行）"
    return f"{head}"


def _run(fn, *args, progress=None, raw_progress=False, **kwargs):
    """执行引擎函数。progress 每步调用一次；默认传格式化文本（聊天展示），
    raw_progress=True 时传原始事件 dict（工作台需要状态与步骤字段）。"""
    lines = []

    def log(text):
        lines.append(text)

    def on_event(ev):
        # 引擎既会传步骤事件 dict，也会传纯文字提示（如「步骤 N 已完成，下一步…」）
        if isinstance(ev, str):
            lines.append(ev)
            if progress:
                progress({'type': 'stage', 'text': ev} if raw_progress else ev)
            return
        text = format_event(ev)
        lines.append(text)
        if progress:
            progress(ev if raw_progress else text)
    code, msg = fn(*args, log=log, progress=on_event, **kwargs)
    return {'code': code, 'message': msg, 'log': lines}



def explore(name, inputs=None, headless=True, progress=None, raw_progress=False, hint_images=None,
            start_url=None, plan_path=None, spec_path=None):
    """探索。plan_path/spec_path 用于修复：传临时计划路径，不覆盖正式预期 JSON。"""
    name = check_name(name)
    default_spec, default_plan = _paths(name)
    spec_path = spec_path or default_spec
    plan_path = plan_path or default_plan
    if not os.path.isfile(spec_path):
        raise ValueError(f'未找到 requirements：{os.path.basename(spec_path)}，请先保存')
    return _run(engine.explore, name, spec_path, plan_path, inputs=inputs or {}, headless=headless,
                progress=progress, raw_progress=raw_progress, hint_images=hint_images, start_url=start_url)


def replay(name, inputs=None, headless=True, progress=None, raw_progress=False, plan_path=None):
    """回放。plan_path 用于修复：回放临时计划而不是正式预期 JSON。"""
    name = check_name(name)
    _, default_plan = _paths(name)
    plan_path = plan_path or default_plan
    if not os.path.isfile(plan_path):
        raise ValueError(f'未找到预期 JSON：{os.path.basename(plan_path)}，请先执行探索')
    return _run(engine.replay, plan_path, inputs=inputs or {}, headless=headless, progress=progress,
                raw_progress=raw_progress)


def gen_case(name, overwrite=False):
    """把 ready 的预期 JSON 生成为巡检脚本（page_patrol/cases/<名称>.py）与模块 JSON（examples/<名称>.json）。"""
    from page_patrol import case_gen
    return case_gen.gen_case(name, overwrite=overwrite)


def confirm_write(name, user_reply, revoke=False):
    """写入边界确认。user_reply 必须是用户本人的确认文字（如「确认」），否则拒绝。"""
    name = check_name(name)
    _, plan_path = _paths(name)
    if not os.path.isfile(plan_path):
        raise ValueError(f'未找到预期 JSON：{name}.json')
    if not revoke and (user_reply or '').strip().lower() not in _CONFIRM_TEXTS:
        raise ValueError('未收到用户明确确认，写入边界未确认')
    plan = engine.confirm_write(plan_path, revoke=revoke)
    return {'write_confirmed': plan.get('write_confirmed'), 'pending_boundary': plan.get('pending_boundary')}
