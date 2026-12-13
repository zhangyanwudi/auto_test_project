# -*- coding: utf-8 -*-
"""把人工维护的模块 JSON（examples/<模块>.example.json）转成工作台产物。

用途：让导入的手工 case 与 AI 探索工作台产出的 case 形态一致——
  requirements/<名称>.md、plans/<名称>.json（状态 ready）、library/<模块>/<页面>.json，
之后即可走 engine.replay 执行、engine.explore 修复。

关键处理：`repeat` 在生成阶段按 `data[over]` 展开成具体步骤（含 except_last 语义），
`${data.X}` / `${item.X}` / `${index}` 在生成时解析为字面值，`${inputs.X}` 与
`{{user_name}}` 保留给回放期替换。这样引擎侧无需处理循环。
"""
import json
import os
import re

from page_patrol import engine, store

PATROL_DIR = os.path.dirname(os.path.abspath(__file__))
REQUIREMENTS_DIR = os.path.join(PATROL_DIR, 'requirements')
PLANS_DIR = os.path.join(PATROL_DIR, 'plans')


def _lookup(obj, path):
    """按点号路径取值，支持列表下标：products.0.类型。"""
    cur = obj
    for part in str(path).split('.'):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit():
            idx = int(part)
            cur = cur[idx] if 0 <= idx < len(cur) else None
        else:
            return None
    return cur


def _resolve(value, data, item=None, index=None):
    """解析 ${data.X} / ${item.X} / ${index}；${inputs.X} 与 {{...}} 原样保留。"""
    if not isinstance(value, str):
        return value
    m = re.fullmatch(r'\$\{data\.([^}]+)\}', value)
    if m:
        got = _lookup(data, m.group(1))
        return value if got is None else got
    m = re.fullmatch(r'\$\{item\.([^}]+)\}', value)
    if m:
        got = _lookup(item, m.group(1))
        return value if got is None else got
    if value == '${index}':
        return index
    return value


def expand_steps(steps, data):
    """展开 repeat，返回具体动作列表。"""
    out = []

    def walk(seq, item=None, index=None, count=None):
        for raw in seq or []:
            step = dict(raw)
            if step.get('action') == 'repeat':
                items = _lookup(data, step.get('over') or '')
                if not isinstance(items, list):
                    raise ValueError(f'循环数据「{step.get("over")}」不存在或不是数组')
                for i, it in enumerate(items):
                    walk(step.get('steps') or [], it, i, len(items))
                continue
            if step.get('except_last') and index is not None and index == count - 1:
                continue
            step.pop('except_last', None)
            for k, v in list(step.items()):
                step[k] = _resolve(v, data, item, index)
            out.append(step)

    walk(steps)
    return out


_DESC = {
    'click': '点击', 'click_row': '点击行内', 'click_css': '点击', 'type': '录入',
    'select': '选择', 'upload': '上传', 'recognize': '识别', 'wait_filled': '等待填写',
    'pick_date': '选择日期', 'scroll': '滚动', 'press': '按键', 'wait': '等待',
    'select_first': '选择第一项', 'table_select': '选择', 'table_type': '录入', 'table_upload': '上传',
    'hover': '悬停', 'click_force': '点击', 'click_role': '点击', 'type_following': '录入',
    'click_dispatch': '点击', 'assert_row': '校验', 'while_row': '循环处理',
}


def describe(step):
    """生成 requirements 的一行（不含 {{ }} 与 ${ }，避免引擎占位符校验报错）。"""
    act = step.get('action') or ''
    name = step.get('label') or step.get('column') or step.get('selector') or step.get('name') or ''
    verb = _DESC.get(act, act)
    if act == 'wait':
        return '等待页面响应'
    if act == 'assert_row':
        col = (step.get('row_by') or {}).get('column') or name
        return f'校验记录「{col}」对应的{step.get("column") or "字段"}为预期值'
    if act == 'while_row':
        col = (step.get('row_by') or {}).get('column') or name
        return f'循环处理「{col}」对应的记录直到不再出现'
    return f'{verb}「{name}」' if name else verb


def _split_name(name):
    """名称支持「模块--页面--操作」或「模块--操作」（页面与操作同名）。"""
    segs = [s for s in name.split('--') if s]
    if len(segs) == 3:
        return segs[0], segs[1], segs[2]
    if len(segs) == 2:
        return segs[0], segs[1], segs[1]
    raise ValueError(f'名称至少需要两段：{name}')


def convert(name, module_json_path, page, operation, merge_library=True):
    """执行转换，返回 {requirements, plan, library, steps}。"""
    name = name.strip()
    module, page_name, op = _split_name(name)
    if page_name != page:
        raise ValueError(f'名称中的页面「{page_name}」与参数「{page}」不一致')

    with open(module_json_path, encoding='utf-8') as f:
        doc = json.load(f)
    pg = (doc.get('pages') or {}).get(page) or {}
    op_obj = (pg.get('operations') or {}).get(operation)
    if not op_obj:
        raise ValueError(f'模块 JSON 中找不到操作：{page}.{operation}')

    data = op_obj.get('data') or {}
    enter = (pg.get('enter') or {}).get('actions') or []
    actions = list(enter) + expand_steps(op_obj.get('steps') or [], data)

    # 方法库：保留已有方法，追加本次生成的
    lib_path = os.path.join(PATROL_DIR, 'library', module, f'{page}.json')
    lib = store.load_library(module, page) if os.path.isfile(lib_path) else {'page': page, 'module': module, 'methods': []}
    existing = {json.dumps([m.get('action'), m.get('spec')], ensure_ascii=False, sort_keys=True): m for m in lib['methods']}
    next_id = max([int(m['id'].split('_')[-1]) for m in lib['methods'] if m['id'].startswith('m_')] + [0]) + 1

    nodes, lines = [], []
    for i, step in enumerate(actions, 1):
        action = step.get('action')
        spec = {k: v for k, v in step.items() if k != 'action'}
        key = json.dumps([action, spec], ensure_ascii=False, sort_keys=True)
        method = existing.get(key)
        if method is None:
            method = {
                'id': f'm_{next_id:04d}', 'target': step.get('label') or step.get('column') or action,
                'action': action, 'spec': spec, 'anchor': {}, 'verify': {}, 'source': 'manual',
                'status': 'active', 'stats': {'success': 0, 'fail': 0, 'consec_locate_fail': 0, 'last_used': None},
            }
            existing[key] = method
            lib['methods'].append(method)
            next_id += 1

        nodes.append({
            'seq': i, 'kind': 'nav' if step in enter else 'op', 'page': f'{module}--{page_name}',
            'target': method['target'], 'action': action, 'method_id': method['id'],
            'params': {}, 'scope': 'page',
        })
        lines.append(f'{i}. {describe(step)}')

    # 进入动作在末尾加（导航）标记，供引擎识别为导航步骤
    nav_count = len(enter)
    lines = [f'{i}. {describe(s)}' + ('（导航）' if i <= nav_count else '') for i, s in enumerate(actions, 1)]

    spec_text = (f'# {name}\n\n## 页面路径\n{module}--{page_name}\n\n'
                 f'## 操作步骤（自然语言）\n' + '\n'.join(lines) + '\n\n'
                 '## 数据约定\n| 字段 | 来源 | 值 |\n|---|---|---|\n| 写入边界 | 默认 | 不执行 |\n')

    os.makedirs(REQUIREMENTS_DIR, exist_ok=True)
    req_path = os.path.join(REQUIREMENTS_DIR, f'{name}.md')
    with open(req_path, 'w', encoding='utf-8') as f:
        f.write(spec_text)

    store.save_library(module, page, lib)

    plan = {
        'goal': name, 'built_at': store.now_str(), 'nodes': nodes, 'status': 'ready',
        'write_confirmed': False,
        'spec': req_path, 'library': {'module': module, 'page': page},
    }
    plan_path = store.save_plan(os.path.join(PLANS_DIR, f'{name}.json'), plan)
    return {'requirements': req_path, 'plan': plan_path, 'library': lib_path, 'steps': len(nodes)}
