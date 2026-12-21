# -*- coding: utf-8 -*-
"""
页面 AI 助手（@基建平台巡检）的后端封装：把聊天工具调用转换为 requirements / 引擎操作。

约定（页面巡检方案 17 节）：
  - case 名称即目标：「模块--页面--操作」，如「订单管理--合同管理--新建合同」
  - requirements：page_patrol/requirements/<名称>.md，只保存页面路径、数据与写入边界约定，经确认后保存
  - 预期计划：page_patrol/plans/<名称>.json，保存步骤定义与已探索节点
  - 写入边界确认：只能在用户明确确认后调用 confirm_write（由聊天工具的 user_confirmed 参数体现）
本模块不做页面操作；浏览器相关只经 engine 调用。
"""
import json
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
    parts = name.split('--')
    if (not _NAME_RE.match(name) or re.search(r'[/\\\x00]', name) or
            any(part in ('.', '..') for part in parts)):
        raise ValueError(f'名称必须是「模块--页面--操作」三段且不能包含路径字符，当前：{name!r}')
    return name


def _paths(name):
    return os.path.join(REQUIREMENTS_DIR, f'{name}.md'), os.path.join(PLANS_DIR, f'{name}.json')


def save_requirements(name, content, overwrite=False, user_reply='', auto=False):
    """保存 requirements。

    ``auto`` 仅供工作台内部流程在用户已确认探索/拆解后调用；普通调用仍必须提供用户确认文本。
    - 同名 requirements 已存在：overwrite=False 时拒绝；True 时覆盖，并在返回值中标记 overwritten。
    - 同名预期 JSON 未完成（status 非 ready）：清掉，让新草稿从头开始，返回 cleared_plan=True。
    - 同名预期 JSON 已完成（ready）：拒绝保存，避免与新草稿内容不一致，需用户明确处理。
    """
    name = check_name(name)
    if not auto and (user_reply or '').strip().lower() not in _CONFIRM_TEXTS:
        raise ValueError('未收到用户「确认」，草稿未保存；请先输出完整草稿，等待用户回复「确认」')
    numbered_steps = any(
        re.search(r'(?m)^\s*\d+[\.、]\s+\S', engine._section(content, section))
        for section in ('操作步骤', '页面进入')
    )
    if numbered_steps:
        raise ValueError('requirements 只记录页面路径与数据/写入约定，不记录操作步骤；步骤请保存到预期计划')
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
        page, _ = engine.parse_spec(tmp, allow_empty=True)  # requirements 只校验页面路径与约定，步骤存入预期计划
        if not page:
            raise ValueError('requirements 缺少「## 页面路径」')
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
    """执行引擎函数；进度回调默认收到格式化文本，raw_progress 时收到原始事件字典。"""
    lines = []

    def log(text):
        lines.append(text)

    def on_event(ev):
        text = format_event(ev)
        lines.append(text)
        if progress:
            progress(ev if raw_progress else text)
    code, msg = fn(*args, log=log, progress=on_event, **kwargs)
    return {'code': code, 'message': msg, 'log': lines}


def explore(name, inputs=None, headless=True, progress=None, raw_progress=False, hint_images=None,
            plan_path=None, spec_path=None, confirm_boundary=None):
    name = check_name(name)
    default_spec, default_plan = _paths(name)
    spec_path = spec_path or default_spec
    plan_path = plan_path or default_plan
    if not os.path.isfile(spec_path):
        raise ValueError(f'未找到 requirements：{spec_path}')
    kwargs = {'inputs': inputs or {}, 'headless': headless, 'hint_images': hint_images,
              'progress': progress, 'raw_progress': raw_progress}
    if confirm_boundary is not None:
        kwargs['confirm_boundary'] = bool(confirm_boundary)
    return _run(engine.explore, name, spec_path, plan_path, **kwargs)


def replay(name, inputs=None, headless=True, progress=None, raw_progress=False, plan_path=None):
    name = check_name(name)
    _, default_plan = _paths(name)
    plan_path = plan_path or default_plan
    if not os.path.isfile(plan_path):
        raise ValueError(f'未找到预期 JSON：{plan_path}，请先执行探索')
    return _run(engine.replay, plan_path, inputs=inputs or {}, headless=headless,
                progress=progress, raw_progress=raw_progress)


_GENERATED_CASE_MARKER = '# Generated by page_patrol.assistant.gen_case; edits may be replaced.'
_INPUT_REF = re.compile(r'\$\{inputs\.([^}]+)\}')


def _set_data_path(data, dotted_key, value):
    """在模块操作 data 中按点分隔路径填默认值，不覆盖已有人工数据。"""
    parts = [part for part in str(dotted_key).split('.') if part]
    if not parts:
        return
    current = data
    for part in parts[:-1]:
        existing = current.get(part)
        if existing is None:
            existing = {}
            current[part] = existing
        if not isinstance(existing, dict):
            raise ValueError(f'用例数据字段冲突：{dotted_key}')
        current = existing
    current.setdefault(parts[-1], value)


def _convert_plan_action(node, method, operation_data):
    """将方法库动作转成模块 JSON 动作，并将 inputs 引用落到可编辑的 data。"""
    from page_patrol import validate_module

    action_name = method.get('action')
    if action_name not in validate_module.ACTION_NAMES:
        raise ValueError(f'节点 {node.get("seq")} 的动作不支持生成模块用例：{action_name}')
    action = {'action': action_name}
    spec = dict(method.get('spec') or {})
    if isinstance(node.get('params'), dict):
        spec.update(node['params'])
    for key in ('row', 'column', 'value'):
        if key in node:
            spec[key] = node[key]
    allowed = validate_module.ACTION_KEYS - {'action'}
    for key, value in spec.items():
        if key not in allowed:
            continue
        if isinstance(value, str):
            def _data_ref(match):
                field = match.group(1)
                _set_data_path(operation_data, field, '')
                return '${data.' + field + '}'
            value = _INPUT_REF.sub(_data_ref, value)
            value = value.replace('{{ts}}', '{{user_name}}')
        action[key] = value
    if action_name in ('click', 'type', 'upload', 'select', 'click_row', 'recognize', 'wait_filled',
                       'select_first', 'table_select', 'table_type', 'table_upload', 'pick_date'):
        action.setdefault('label', node.get('target') or '')
    return action


def _case_script(name, module, page, operation, example_rel_path, boundary_labels):
    return '\n'.join([
        '# -*- coding: utf-8 -*-',
        _GENERATED_CASE_MARKER,
        '"""由 AI 巡检工作台生成的用例入口；默认不执行保存/提交边界。"""',
        'import copy',
        '',
        f'CASE_NAME = {name!r}',
        f'JSON_PATH_IN_EXAMPLES = {example_rel_path!r}',
        f'TARGET = {name!r}',
        f'PAGE = {page!r}',
        f'OPERATION = {operation!r}',
        'SAVE_ENABLED = False',
        f'BOUNDARY_LABELS = {boundary_labels!r}',
        '',
        'def build(data, **inputs):',
        '    data = copy.deepcopy(data)',
        "    data['run'] = {'target': TARGET, 'inputs': dict(inputs.get('inputs') or {}), 'filters': {}}",
        "    operation = data['pages'][PAGE]['operations'][OPERATION]",
        '    if not SAVE_ENABLED:',
        "        operation['kind'] = 'read'",
        "        steps = operation.get('steps', [])",
        "        boundary = next((i for i, step in enumerate(steps)",
        "                         if step.get('action') == 'click' and",
        "                         step.get('label') in BOUNDARY_LABELS), None)",
        "        operation['steps'] = steps[:boundary] if boundary is not None else steps",
        "        operation['verify'] = None",
        "        operation.pop('verify_row', None)",
        '    return data',
        '',
    ])


def gen_case(name, overwrite=False):
    """从已探索计划生成 cases/<goal>.py 与 examples/<goal>.example.json。

    每个用例独占一个同名 JSON；生成或更新时不读取、合并其它用例的数据文件。
    如果同名脚本是人工维护的，只在它已指向相同用例 JSON 和 target 时保留；不覆盖不兼容脚本。
    """
    name = check_name(name)
    module, page, operation_name = name.split('--')
    spec_path, plan_path = _paths(name)
    if not os.path.isfile(spec_path) or not os.path.isfile(plan_path):
        raise ValueError(f'生成用例需要完整的需求文件与计划：{name}')
    plan = store.load_plan(plan_path)
    if plan.get('goal') != name:
        raise ValueError('计划目标与用例名称不一致，不能生成用例')
    _, spec_steps = engine.parse_plan_steps(spec_path, plan, allow_empty=True)
    if not spec_steps:
        raise ValueError('计划没有可生成用例的操作步骤')
    nodes = sorted(plan.get('nodes') or [], key=lambda item: item.get('seq', 0))
    if len(nodes) < len(spec_steps):
        raise ValueError(f'计划未完成（{len(nodes)}/{len(spec_steps)} 步），不能生成用例')

    lib_meta = plan.get('library') or {'module': module, 'page': page}
    lib = store.load_library(lib_meta.get('module', module), lib_meta.get('page', page))
    scene_lib = store.load_scenes(lib_meta.get('module', module))
    operation_data = {
        key: value.replace('{{ts}}', '{{user_name}}') if isinstance(value, str) else value
        for key, value in engine.spec_data(spec_path).items()
        if key != engine.WRITE_BOUNDARY_KEY
    }
    nav_actions, op_actions = [], []
    boundary_labels = []
    for node in nodes:
        method = engine.find_node_method(node, lib, scene_lib)
        if method is None or method.get('status') != 'active':
            raise ValueError(f'节点 {node.get("seq")} 引用的方法缺失或已停用，不能生成用例')
        converted = _convert_plan_action(node, method, operation_data)
        if node.get('kind') == 'nav':
            nav_actions.append(converted)
        else:
            op_actions.append(converted)
        if engine.is_boundary(node):
            boundary_labels.append(converted.get('label') or node.get('target') or '')

    if not op_actions:
        raise ValueError('计划没有可生成的页面操作步骤')
    if any(word in operation_name for word in ('删除', '移除', '销毁')):
        raise ValueError('删除/移除类操作不支持自动生成，请人工编写并单独审批')

    example_path = os.path.join(PATROL_DIR, 'examples', f'{name}.example.json')
    case_path = os.path.join(PATROL_DIR, 'cases', f'{name}.py')
    example_rel_path = f'examples/{name}.example.json'
    if os.path.isfile(example_path):
        with open(example_path, encoding='utf-8') as f:
            module_json = json.load(f)
        if module_json.get('module') != module or not isinstance(module_json.get('pages'), dict):
            raise ValueError(f'已有模块 JSON 与目标模块不符：{example_path}')
    else:
        module_json = {'module': module, 'pages': {}}

    root_page = module_json['pages'].setdefault(module, {
        'anchor': None, 'enter': {'from': '首页', 'actions': []}, 'actions': [],
        'verify': None, 'goals': [module], 'children': [],
    })
    root_page.setdefault('children', [])
    if page != module and page not in root_page['children']:
        root_page['children'].append(page)
    leaf = module_json['pages'].setdefault(page, {
        'anchor': None, 'enter': {'from': module, 'actions': []}, 'actions': [],
        'verify': None, 'goals': [f'{module}--{page}'], 'children': [],
    })
    leaf.setdefault('enter', {'from': module, 'actions': []})
    leaf['enter']['from'] = module
    if nav_actions:
        leaf['enter']['actions'] = nav_actions
    leaf.setdefault('goals', [])
    goal_page = f'{module}--{page}'
    if goal_page not in leaf['goals']:
        leaf['goals'].append(goal_page)
    leaf.setdefault('operations', {})
    old_operation = leaf['operations'].get(operation_name) or {}
    old_data = old_operation.get('data') if isinstance(old_operation.get('data'), dict) else {}
    merged_data = dict(operation_data)
    merged_data.update(old_data)  # 保留用户此前维护的操作数据
    # 从已有 data 再次填补计划里引用但未在需求表提供的字段。
    for action in op_actions:
        for key in ('value', 'row', 'column'):
            value = action.get(key)
            if isinstance(value, str):
                for ref in re.findall(r'\$\{data\.([^}]+)\}', value):
                    _set_data_path(merged_data, ref, '')
    has_marker = '{{user_name}}' in json.dumps({'data': merged_data, 'steps': op_actions}, ensure_ascii=False)
    is_write = bool(boundary_labels)
    if is_write and not has_marker:
        raise ValueError('写入用例需要至少一个值使用 {{ts}} 或 {{user_name}}，以便唯一标识并校验本次数据')
    leaf['operations'][operation_name] = {
        'kind': 'write' if is_write else 'read',
        'inputs': [],
        'enter': [],
        'steps': op_actions,
        'verify': '{{user_name}}' if is_write else None,
        'data': merged_data,
    }

    from page_patrol import validate_module
    cases_dir = os.path.join(PATROL_DIR, 'cases')
    examples_dir = os.path.join(PATROL_DIR, 'examples')
    os.makedirs(cases_dir, exist_ok=True)
    os.makedirs(examples_dir, exist_ok=True)
    example_tmp = example_path + '.tmp'
    case_tmp = case_path + '.tmp'
    with open(example_tmp, 'w', encoding='utf-8') as f:
        json.dump(module_json, f, ensure_ascii=False, indent=2)
    report = validate_module.validate_file(example_tmp)
    if report.errors:
        os.remove(example_tmp)
        raise ValueError('生成的模块 JSON 未通过校验：' + '；'.join(report.errors[:8]))

    script = _case_script(name, module, page, operation_name, example_rel_path, boundary_labels)
    write_case = True
    if os.path.isfile(case_path):
        with open(case_path, encoding='utf-8') as f:
            old_script = f.read()
        if _GENERATED_CASE_MARKER not in old_script:
            expected_json = re.search(r"JSON_PATH_IN_EXAMPLES\s*=\s*['\"]([^'\"]+)", old_script)
            expected_target = re.search(r"TARGET\s*=\s*['\"]([^'\"]+)", old_script)
            if not expected_json or expected_json.group(1) != example_rel_path or \
                    not expected_target or expected_target.group(1) != name:
                os.remove(example_tmp)
                raise ValueError(f'同名人工用例脚本指向其他目标，已拒绝覆盖：{case_path}')
            write_case = False
        elif not overwrite:
            write_case = False
    if write_case:
        with open(case_tmp, 'w', encoding='utf-8') as f:
            f.write(script)
    try:
        os.replace(example_tmp, example_path)
        if write_case:
            os.replace(case_tmp, case_path)
    finally:
        for tmp_path in (example_tmp, case_tmp):
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
    return {'case_path': case_path, 'example_path': example_path, 'name': name}


def is_confirm_reply(user_reply):
    """判断用户是否明确确认执行写入边界。"""
    return (user_reply or '').strip().lower() in _CONFIRM_TEXTS


def confirm_write(name, user_reply, revoke=False):
    """写入边界确认。user_reply 必须是用户本人的确认文字（如「确认」），否则拒绝。"""
    name = check_name(name)
    _, plan_path = _paths(name)
    if not os.path.isfile(plan_path):
        raise ValueError(f'未找到预期 JSON：{name}.json')
    if not revoke and not is_confirm_reply(user_reply):
        raise ValueError('未收到用户明确确认，写入边界未确认')
    plan = engine.confirm_write(plan_path, revoke=revoke)
    return {'write_confirmed': plan.get('write_confirmed'), 'pending_boundary': plan.get('pending_boundary')}
