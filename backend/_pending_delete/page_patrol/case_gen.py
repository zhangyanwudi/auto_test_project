# -*- coding: utf-8 -*-
"""
把已 ready 的预期操作 JSON 生成为巡检脚本（产物与人工手写 case 的格式一致）。

生成产物（名称「模块--页面--操作」）：
  - page_patrol/examples/<模块>.example.json：模块 JSON，结构与人工文件相同
    （pages.<页面> = anchor / enter / actions / verify / goals / children / filters / operations，
      operations.<操作> = kind / inputs / enter / data / steps / verify / verify_row）；
  - page_patrol/cases/<名称>.py：case 文件，提供 CASE_NAME / JSON_PATH_IN_EXAMPLES / TARGET / SAVE_ENABLED / build(data)。

规则：
  - 步骤动作取自方法库中被节点引用的方法（即回放真正使用的 spec），不重新推断；
  - 开头连续的导航点击（kind=nav）→ 页面 enter.actions；其余 → 操作 steps；
  - 方法 spec 里的 ${inputs.X} 原样保留，并把 X 收集到操作 inputs（回放时由 run.inputs 提供）；
  - 录入类动作（type / select / pick_date / table_*）的字面值挪进 operations.<操作>.data，步骤里引用 ${data.<键>}；
  - 写入边界（点击且目标含「提交」「保存」）保留在 steps 中，不做标记；case 的 build() 在 SAVE_ENABLED=False 时按文字摘除；
  - verify / verify_row 需要人工补充（回放后的页面校验规则无法从探索结果推断）；
  - 已存在的模块 JSON 合并写入：人工维护的 filters、data、verify、verify_row 及其他页面保留，不被覆盖；
  - 已存在的 case 文件不覆盖，除非 overwrite=True。
"""
import json
import os
import re

from page_patrol import engine, store
from page_patrol.assistant import check_name

PATROL_DIR = os.path.dirname(os.path.abspath(__file__))

# 录入类动作：字面值进入 data，步骤改为 ${data.<键>}
VALUE_ACTIONS = ('type', 'select', 'pick_date', 'table_select', 'table_type', 'table_upload')
# 合并模块 JSON 时保留的人工字段
_KEEP_PAGE_KEYS = ('anchor', 'filters', 'verify', 'children')
_KEEP_OP_KEYS = ('verify', 'verify_row', 'kind')


def _data_key(base, seq, used):
    key = re.sub(r'[\s.${}\[\]|「」"\']', '_', str(base or '')).strip('_') or f'步骤{seq}'
    if key in used:
        key = f'{key}_{seq}'
    used.add(key)
    return key


def _find_method(node, lib, scene_lib):
    if node.get('scope') == 'scene' and scene_lib is not None:
        sc = store.find_scene(scene_lib, node.get('scene_id'))
        if sc:
            m = store.find_method(sc, node['method_id'])
            if m:
                return m
    m = store.find_method(lib, node['method_id'])
    if m is None:
        raise ValueError(f'节点 {node["seq"]} 引用的方法 {node["method_id"]} 不在方法库中')
    return m


def _input_names(steps):
    """步骤里引用的 ${inputs.X} 参数名（去重，保持出现顺序）。"""
    out = []
    for s in steps:
        for v in s.values():
            if isinstance(v, str):
                for name in re.findall(r'\$\{inputs\.([^}]+)\}', v):
                    if name not in out:
                        out.append(name)
    return out


def _node_steps(nodes, lib, scene_lib):
    """节点 → (导航动作列表, 操作步骤列表, data)。"""
    lead = []
    for n in nodes:
        if n.get('kind') == 'nav' and n['action'] == 'click':
            lead.append(n)
        else:
            break
    rest = nodes[len(lead):]

    enter = []
    for n in lead:
        m = _find_method(n, lib, scene_lib)
        enter.append({'action': m['action'], **{k: v for k, v in m['spec'].items() if k != 'action'}})

    data, used, steps = {}, set(), []
    for n in rest:
        m = _find_method(n, lib, scene_lib)
        step = {'action': m['action'], **{k: v for k, v in m['spec'].items() if k != 'action'}}
        if m['action'] in VALUE_ACTIONS:
            v = step.get('value')
            if isinstance(v, str) and v.strip() and '${' not in v:
                if m['action'].startswith('table_'):
                    base = f"{step.get('column', '')}_{int(step.get('row', 0)) + 1}"
                else:
                    base = step.get('label') or step.get('column') or n['target']
                key = _data_key(base, n['seq'], used)
                data[key] = v
                step['value'] = f'${{data.{key}}}'
        steps.append(step)
    verify, verify_row = _derive_verify(steps, data)
    return enter, steps, data, verify, verify_row


def _derive_verify(steps, data):
    """从步骤里推导回放后的校验文字。

    规则（人工 case 的做法：保存/提交后，本次录入的唯一值应出现在页面上）：
      - 只在含写入边界（提交/保存）的流程里推导，纯查询流程不设置；
      - 取步骤引用到的 data 值，跳过空值与含 {{ts}} 的值（回放时 fill_values 不替换 {{ts}}，会导致必然失败）；
      - 优先取带 {{user_name}} 的值（本次唯一标识），没有则取最后一个；
      - verify 与 verify_row 用同一个值：verify 校验页面正文出现，verify_row 校验列表行内精确匹配。
    """
    if not any(engine.is_boundary({'action': s['action'], 'target': s.get('label') or ''}) for s in steps):
        return None, None
    usable = []
    for s in steps:
        v = s.get('value')
        if not (isinstance(v, str) and v.startswith('${data.') and v.endswith('}')):
            continue
        lit = data.get(v[len('${data.'):-1])
        if not isinstance(lit, str) or not lit.strip() or '{{ts}}' in lit:
            continue
        usable.append(lit)
    if not usable:
        return None, None
    marked = [u for u in usable if '{{user_name}}' in u]
    value = marked[-1] if marked else usable[-1]
    return value, value


def build_module_json(name, nodes, lib, scene_lib):
    module, page, op = name.split('--')
    enter, steps, data, verify, verify_row = _node_steps(nodes, lib, scene_lib)
    return {
        'module': module,
        'pages': {
            page: {
                'anchor': None,
                'enter': {'from': '首页', 'actions': enter},
                'actions': [],
                'verify': None,
                'goals': [f'{module}--{page}'],
                'children': [],
                'operations': {
                    op: {'kind': 'write', 'inputs': _input_names(steps), 'enter': [], 'data': data,
                         'steps': steps, 'verify': verify, 'verify_row': verify_row},
                },
            }
        },
    }


def merge_module_json(new_data, old_data):
    """把新生成的页面/操作合并进已有模块 JSON：人工维护的字段与其它页面保留。"""
    if not old_data:
        return new_data
    merged = dict(old_data)
    merged['module'] = new_data['module']
    pages = dict(old_data.get('pages') or {})
    for page_name, new_page in new_data['pages'].items():
        old_page = pages.get(page_name) or {}
        page = {**new_page, **{k: old_page[k] for k in _KEEP_PAGE_KEYS if k in old_page}}
        # 进入来源页面（enter.from）由人工维护：它是页面进入链的上一页，探索无法推断
        old_from = (old_page.get('enter') or {}).get('from')
        if old_from:
            page['enter'] = {**new_page.get('enter', {}), 'from': old_from}
        # 新页面只列出本次生成的操作之外，保留人工新增的操作
        ops = dict(old_page.get('operations') or {})
        for op_name, new_op in new_page['operations'].items():
            old_op = ops.get(op_name) or {}
            op = {**new_op, **{k: old_op[k] for k in _KEEP_OP_KEYS if k in old_op}}
            # data 以人工已有为准（人工可直接改数据），新键补进来
            op['data'] = {**(new_op.get('data') or {}), **(old_op.get('data') or {})}
            ops[op_name] = op
        page['operations'] = ops
        pages[page_name] = page
    merged['pages'] = pages
    return merged


CASE_TEMPLATE = '''# -*- coding: utf-8 -*-
"""
Case：__TITLE__

流程（由 AI 探索记录，逐步回放）：
__FLOW__

数据：page_patrol/examples/__MODULE__.example.json 的 operations.__OP__.data，可直接修改
（步骤里以 ${data.X} 引用）。本次生成的数据键：__DATA_KEYS__。

命令（在 backend 目录下）：
  ./debug_task.sh page_patrol_task.py case --case __FILE__ --dry-run   # 只校验计划，不开浏览器
  ./debug_task.sh page_patrol_task.py case --case __FILE__             # 执行

校验：__VERIFY_NOTE__
"""
import copy

# 保存开关：默认 False，不执行写入边界（提交/保存）。人工确认表单操作无误后改为 True。
SAVE_ENABLED = False

CASE_NAME = '__NAME__'
JSON_PATH_IN_EXAMPLES = 'examples/__MODULE__.example.json'
TARGET = '__NAME__'
PAGE = '__PAGE__'
OPERATION = '__OP__'
BOUNDARY_LABELS = __BOUNDARY_LABELS__  # 写入边界步骤的文字（点击含这些文字的按钮）

# 步骤里引用的 ${inputs.X}：运行参数缺失时从共享节点读取（如前置 case 写入的达人昵称）
INPUT_NAMES = __INPUT_NAMES__
CACHE_NAME = 'kol_sys'  # 缓存文件：CACHE_DIR/kol_sys.json
CACHE_KEY = 'kol_sys'
# 描述里的字段名 → 缓存键（与人工 case 写入 kol_sys.json 的键保持一致）
CACHE_FIELD_KEYS = {'达人昵称': 'nickname', '达人名称': 'nickname', '昵称': 'nickname'}


def _resolve_inputs(supplied=None):
    """运行参数：传入值优先，其余从共享节点读取；都取不到就交给回放时报缺失。"""
    supplied = dict(supplied or {})
    missing = [n for n in INPUT_NAMES if n not in supplied]
    if not missing:
        return supplied
    try:
        from base_utils.persist_base import PersistBase
        from page_patrol.patrol_core import CACHE_DIR
        cached = PersistBase(CACHE_NAME, persist_dir=CACHE_DIR).get(CACHE_KEY) or {}
    except Exception:  # noqa: BLE001 - 缓存不可用时按无缓存处理
        cached = {}
    for name in missing:
        key = CACHE_FIELD_KEYS.get(name, name)
        if key in cached:
            supplied[name] = cached[key]
        elif name in cached:
            supplied[name] = cached[name]
    return supplied


def build(data, **inputs):
    """返回本次执行用的 JSON 副本：补上 run 参数，并按 SAVE_ENABLED 处理写入边界步骤。"""
    data = copy.deepcopy(data)
    data['run'] = {'target': TARGET, 'inputs': _resolve_inputs(inputs), 'filters': {}}
    op = data['pages'][PAGE]['operations'][OPERATION]
    if not SAVE_ENABLED:
        # 关闭写入：去掉提交/保存步骤与其后的页面校验，只操作表单，不写入数据
        op['steps'] = [s for s in op['steps']
                       if not (s.get('action') == 'click' and s.get('label') in BOUNDARY_LABELS)]
        op['verify'] = None
        op['verify_row'] = None
    return data


def expected(**kwargs):
    """回放后应出现的校验值（探索时推导，可按业务改写）。"""
    return __VERIFY__


__POST_CHECK__
'''


def _pick_id_key(keys):
    """从请求体字段里挑唯一标识字段：优先 *_id / id，其次含 order/apply 的 id。"""
    for k in keys:
        if k.endswith('_id') or k == 'id':
            return k
    for k in keys:
        if k.endswith('id') and ('order' in k or 'apply' in k or 'id' in k):
            return k
    return ''


def _post_check_block(plan):
    """按回放时捕获的写入接口生成断言脚手架。

    plan['boundary_capture'] 由 engine.replay 在「已确认执行边界」后写入，形如
    [{'label': '提交审核', 'path': '/kol/api/orders/approval/create', 'method': 'POST',
      'keys': ['order_id', 'products.0.类型']}]。
    没有捕获时给出通用注释，行为与此前一致。
    """
    capture = plan.get('boundary_capture') or []
    if not capture:
        return '\n'.join([
            '# ── 可选的业务校验 ────────────────────────────────────────────────────',
            '# 未捕获到写入接口（探索/验证阶段未执行提交）。需要页面级断言时在此实现，',
            '# 并在 SAVE_ENABLED=True 后生效：',
            '#',
            '# def make_post_check(data, *expected):',
            '#     def _check(page, captured=None):',
            '#         ...',
            "#         return True, '校验通过', payload",
            '#     return _check',
            '#',
            '# 需要从接口响应里取值时定义：',
            "# RESPONSE_WATCH = {'提交审核': '/kol/api/orders/approval/create'}",
        ])

    first = capture[0]
    watch_body = '\n'.join(f'    {it["label"]!r}: {it["path"]!r},' for it in capture)
    key_lines = '\n'.join(
        f'#   {it["label"]}（{it["method"]} {it["path"]}）请求体字段：'
        + ('、'.join(it['keys']) or '（无法解析）')
        for it in capture
    )
    id_key = _pick_id_key(first['keys'])
    check_name = 'submit_check'
    return '\n'.join([
        '# ── 业务断言（由回放捕获生成）──────────────────────────────────────',
        '# 接口与字段来自回放时真实提交的请求体，可直接使用；',
        '# 期望值（如状态应为「提审阶段」）仍需按需求填写。',
        '#',
        key_lines,
        '#',
        'RESPONSE_WATCH = {',
        watch_body,
        '}',
        '',
        f'ID_FIELD = {id_key!r}  # 请求体中的唯一标识字段（自动识别，可改）',
        '',
        'def make_post_check(data, *expected):',
        '    """提交后校验；captured 形如 {标签: {\'request\': dict, \'response\': dict}}。',
        '',
        '    TODO 按需求补充断言：用 ID_FIELD 的值回到列表页筛选，核对状态、类型等列。',
        '    返回 (ok, message, payload)。',
        '    """',
        '    def _check(page, captured=None):',
        f'        body = ((captured or {{}}).get({first["label"]!r}) or {{}}).get(\'request\') or {{}}',
        "        item_id = str(body.get(ID_FIELD) or '').strip() if ID_FIELD else ''",
        '        if ID_FIELD and not item_id:',
        "            return False, f'未从请求体取到 {ID_FIELD}', None",
        '        # TODO: 用 item_id 回到列表页筛选，断言状态等字段后返回 (True, ..., payload)',
        "        return True, f'提交请求已捕获（{ID_FIELD}={item_id}）', None",
        '    return _check',
    ])


def gen_case(name, overwrite=False, root=None):
    """从 ready 预期 JSON 生成 case 与模块 JSON。返回生成结果字典；不合法抛 ValueError。"""
    root = root or PATROL_DIR
    name = check_name(name)
    module, page, op = name.split('--')
    plan_path = os.path.join(root, 'plans', f'{name}.json')
    spec_path = os.path.join(root, 'requirements', f'{name}.md')
    case_path = os.path.join(root, 'cases', f'{name}.py')
    json_path = os.path.join(root, 'examples', f'{module}.example.json')

    if not os.path.isfile(plan_path):
        raise ValueError(f'未找到预期 JSON：{name}.json，请先探索')
    plan = store.load_plan(plan_path)
    if plan.get('status') != 'ready':
        raise ValueError(f'预期 JSON 未就绪（状态 {plan.get("status")}），请先完成探索或回放，再生成脚本')
    _, steps = engine.parse_spec(plan['spec'] if os.path.isfile(plan.get('spec') or '') else spec_path)
    if len(plan['nodes']) != len(steps):
        raise ValueError(f'预期 JSON 节点数 {len(plan["nodes"])} 与草稿步骤数 {len(steps)} 不一致，请重新探索')
    if os.path.exists(case_path) and not overwrite:
        raise ValueError(f'脚本已存在：cases/{name}.py（如需覆盖请确认后重新生成）')

    lib = store.load_library(module, page, base=os.path.join(root, 'library'))
    scene_lib = store.load_scenes(module, base=os.path.join(root, 'library'))
    nodes = sorted(plan['nodes'], key=lambda n: n['seq'])
    generated = build_module_json(name, nodes, lib, scene_lib)

    old = None
    if os.path.isfile(json_path):
        try:
            with open(json_path, encoding='utf-8') as f:
                old = json.load(f)
        except ValueError:
            old = None
    module_json = merge_module_json(generated, old)
    op_data = module_json['pages'][page]['operations'][op]

    os.makedirs(os.path.dirname(json_path), exist_ok=True)
    tmp = json_path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(module_json, f, ensure_ascii=False, indent=2)
    os.replace(tmp, json_path)

    boundary_labels = [n['target'] for n in nodes
                       if n['action'] == 'click' and engine.is_boundary({'action': n['action'], 'target': n['target']})]
    flow = '\n'.join(f'  {i}. {s.get("text") or s.get("display") or ""}'
                     for i, s in enumerate(steps, 1)) or '  （无步骤）'
    verify_value = op_data.get('verify') or op_data.get('verify_row')
    captured = plan.get('boundary_capture') or []
    if verify_value and captured:
        verify_note = (f'含写入边界，回放后校验页面出现「{verify_value}」；'
                       f'已捕获 {len(captured)} 个写入接口，业务断言见文件末尾。')
    elif verify_value:
        verify_note = f'含写入边界，回放后校验页面出现「{verify_value}」；补充业务断言见文件末尾注释。'
    else:
        verify_note = '本流程未推导出页面校验值（无写入边界或录入值不唯一），可按需补充 verify / verify_row。'
    text = (CASE_TEMPLATE
            .replace('__TITLE__', f'{module} → {op}')
            .replace('__FLOW__', flow)
            .replace('__MODULE__', module)
            .replace('__OP__', op)
            .replace('__PAGE__', page)
            .replace('__NAME__', name)
            .replace('__FILE__', f'{name}.py')
            .replace('__DATA_KEYS__', '、'.join(sorted((op_data.get('data') or {}).keys())) or '（无）')
            .replace('__VERIFY_NOTE__', verify_note)
            .replace('__BOUNDARY_LABELS__', repr(boundary_labels))
            .replace('__INPUT_NAMES__', repr(op_data.get('inputs') or []))
            .replace('__VERIFY__', repr(verify_value))
            .replace('__POST_CHECK__', _post_check_block(plan)))
    os.makedirs(os.path.dirname(case_path), exist_ok=True)
    with open(case_path, 'w', encoding='utf-8') as f:
        f.write(text)

    return {
        'case_path': case_path,
        'json_path': json_path,
        'steps': len(op_data['steps']),
        'boundary_steps': len(boundary_labels),
        'data_keys': sorted((op_data.get('data') or {}).keys()),
        'inputs': op_data.get('inputs') or [],
    }
