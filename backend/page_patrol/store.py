# -*- coding: utf-8 -*-
"""
页面巡检「方法库 + 预期操作 JSON」的纯逻辑层（不启动浏览器、不调用 AI）。

约定来源：page_patrol/docs/页面巡检方案.md（第 5–11 节）。
本模块负责：
  - 方法库读写（page_patrol/library/<模块>/<页面>.json）
  - 元素目标规范化、候选检索与排序
  - 复用结果统计、连续定位失败自动停用
  - AI 探索结果晋升入库（去重）
  - AI 输出的白名单校验
  - 预期操作 JSON 读写、节点不生效后的「标记 broken → 删除失败节点及后续节点」
  - 无进展检测
"""
import copy
import json
import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone

from page_patrol.validate_module import ACTION_KEYS, ACTION_NAMES

PATROL_DIR = os.path.dirname(os.path.abspath(__file__))
LIBRARY_DIR = os.path.join(PATROL_DIR, 'library')
PLANS_DIR = os.path.join(PATROL_DIR, 'plans')

MAX_CANDIDATES = 3          # 每个元素目标最多尝试的已固定方法数
MAX_AI_ACTIONS = 15         # 单次 AI 探索会话允许的动作数
AUTO_DISABLE_FAILS = 3      # 连续定位失败次数
AUTO_DISABLE_RATE = 0.30    # 且成功率低于该值才停用
FAIL_KINDS = ('locate', 'verify', 'env', 'post_check')
ALLOWED_SOURCES = ('manual', 'ai_explore')
ALLOWED_STATUS = ('active', 'disabled')
ALLOWED_NODE_STATUS = ('draft', 'ready', 'broken', 'awaiting_confirm')
FORBIDDEN_ACTIONS = ('evaluate',)
_TYPE_SUFFIX = re.compile(r'(按钮|下拉框|输入框|文本框|单选框|复选框|菜单|表单|链接|标签页|选项卡)$')


def now_str():
    """UTC+8 时间字符串，与 format_datetime_utc8 的输出格式一致。"""
    return datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S')


# ---------- 元素目标规范化与匹配 ----------

def normalize_target(text):
    """去空格、全角转半角、去掉「按钮」「下拉框」等类型后缀，用于匹配。"""
    s = unicodedata.normalize('NFKC', str(text or ''))
    s = re.sub(r'\s+', '', s).replace('「', '').replace('」', '').replace('"', '').replace("'", '')
    s = _TYPE_SUFFIX.sub('', s)
    return s


# ---------- 方法库 ----------

def library_path(module, page, base=None):
    return os.path.join(base or LIBRARY_DIR, module, f'{page}.json')


def load_library(module, page, base=None):
    path = library_path(module, page, base)
    if not os.path.isfile(path):
        return {'page': page, 'module': module, 'methods': []}
    with open(path, encoding='utf-8') as f:
        lib = json.load(f)
    for m in lib.get('methods', []):
        validate_method(m)
    return lib


def save_library(module, page, lib, base=None):
    path = library_path(module, page, base)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(lib, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return path


def find_method(lib, method_id):
    for m in lib.get('methods', []):
        if m['id'] == method_id:
            return m
    return None


def validate_method(m):
    """方法结构校验，不合法抛 ValueError。"""
    for key in ('id', 'target', 'action', 'spec', 'source', 'status', 'stats'):
        if key not in m:
            raise ValueError(f'方法缺少字段：{key}（{m.get("id")}）')
    if m['action'] not in ACTION_NAMES or m['action'] in FORBIDDEN_ACTIONS:
        raise ValueError(f'方法动作非法：{m["action"]}（{m["id"]}）')
    if m['source'] not in ALLOWED_SOURCES:
        raise ValueError(f'方法来源非法：{m["source"]}（{m["id"]}）')
    if m['status'] not in ALLOWED_STATUS:
        raise ValueError(f'方法状态非法：{m["status"]}（{m["id"]}）')
    return True


def next_method_id(lib):
    nums = [int(m['id'][2:]) for m in lib.get('methods', []) if re.fullmatch(r'm_\d+', m['id'])]
    return f'm_{(max(nums) + 1 if nums else 1):04d}'


def _rate(stats):
    total = stats.get('success', 0) + stats.get('fail', 0)
    return stats.get('success', 0) / total if total else 0.0


def candidates(lib, target, action):
    """按（规范化元素目标，动作）取 active 候选，按成功率、最近使用排序，最多 MAX_CANDIDATES 个。"""
    key = normalize_target(target)
    hits = [m for m in lib.get('methods', [])
            if m['status'] == 'active' and m['action'] == action and normalize_target(m['target']) == key]
    hits.sort(key=lambda m: (_rate(m['stats']), m['stats'].get('last_used') or ''), reverse=True)
    return hits[:MAX_CANDIDATES]


def record_result(lib, method_id, ok, kind=None, when=None):
    """记录一次使用结果。kind 为 locate 的失败计入连续定位失败；verify 等不计入停用。

    返回 'disabled' 表示本次触发了自动停用，否则返回 None。
    """
    m = find_method(lib, method_id)
    if m is None:
        raise KeyError(method_id)
    st = m['stats']
    st.setdefault('success', 0)
    st.setdefault('fail', 0)
    st.setdefault('consec_locate_fail', 0)
    st['last_used'] = when or now_str()
    if ok:
        st['success'] += 1
        st['consec_locate_fail'] = 0
        return None
    st['fail'] += 1
    if kind == 'locate':
        st['consec_locate_fail'] += 1
        if st['consec_locate_fail'] >= AUTO_DISABLE_FAILS and _rate(st) < AUTO_DISABLE_RATE:
            m['status'] = 'disabled'
            return 'disabled'
    return None


def promote(lib, target, action, spec, anchor=None, verify=None):
    """晋升 AI 探索成功的方法。同一规范化目标、动作、spec 已存在则不重复入库，返回已有方法。"""
    key = normalize_target(target)
    for m in lib.get('methods', []):
        if normalize_target(m['target']) == key and m['action'] == action and m['spec'] == spec:
            if m['status'] == 'disabled':
                m['status'] = 'active'
            return m, False
    m = {
        'id': next_method_id(lib),
        'target': target,
        'action': action,
        'spec': spec,
        'anchor': anchor or {},
        'verify': verify or {},
        'source': 'ai_explore',
        'status': 'active',
        'stats': {'success': 0, 'fail': 0, 'consec_locate_fail': 0, 'last_used': None},
        'created': now_str(),
    }
    validate_method(m)
    lib.setdefault('methods', []).append(m)
    return m, True


def prune(lib, method_id):
    """人工停用（不删除）。"""
    m = find_method(lib, method_id)
    if m is None:
        raise KeyError(method_id)
    m['status'] = 'disabled'
    return m


# ---------- AI 输出白名单校验 ----------

_PARAM_REF = re.compile(r'^\$\{(inputs|data)\.[^}]+\}$')


def validate_ai_decision(obj, allowed_inputs=(), allowed_data=(), allowed_fields=None):
    """校验 AI 返回的 JSON（页面巡检方案 6.2、6.3）。返回规范化后的 dict，不合法抛 ValueError。"""
    if not isinstance(obj, dict):
        raise ValueError('AI 输出必须是 JSON 对象')
    extra = set(obj) - {'reason', 'actions', 'give_up'}
    if extra:
        raise ValueError(f'AI 输出含未知字段：{"、".join(sorted(extra))}')
    reason = obj.get('reason')
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError('AI 输出缺少 reason')
    give_up = obj.get('give_up', False)
    if not isinstance(give_up, bool):
        raise ValueError('give_up 必须是布尔值')
    actions = obj.get('actions', [])
    if not isinstance(actions, list):
        raise ValueError('actions 必须是数组')
    if give_up and actions:
        raise ValueError('give_up 为 true 时 actions 必须为空')
    if len(actions) > MAX_AI_ACTIONS:
        raise ValueError(f'actions 超过上限 {MAX_AI_ACTIONS}')
    for i, a in enumerate(actions):
        if not isinstance(a, dict):
            raise ValueError(f'actions[{i}] 必须是对象')
        name = a.get('action')
        if name not in ACTION_NAMES or name in FORBIDDEN_ACTIONS:
            raise ValueError(f'actions[{i}] 动作不在白名单内：{name!r}')
        bad = set(a) - ACTION_KEYS
        if bad:
            raise ValueError(f'actions[{i}] 含未允许字段：{"、".join(sorted(bad))}')
        if allowed_fields is not None and name in allowed_fields:
            extra = set(a) - set(allowed_fields[name]) - {'action'}
            if extra:
                raise ValueError(f'actions[{i}]（{name}）不允许字段：{"、".join(sorted(extra))}')
        for k, v in a.items():
            if isinstance(v, str) and '${' in v and not _PARAM_REF.match(v):
                raise ValueError(f'actions[{i}].{k} 的参数引用不合法：{v}')
            if isinstance(v, str) and v.startswith('${inputs.') and v[9:-1] not in allowed_inputs:
                raise ValueError(f'actions[{i}].{k} 引用了未声明的 inputs：{v}')
            if isinstance(v, str) and v.startswith('${data.') and v[7:-1] not in allowed_data:
                raise ValueError(f'actions[{i}].{k} 引用了未声明的 data：{v}')
    return {'reason': reason.strip(), 'actions': actions, 'give_up': give_up}


# ---------- 预期操作 JSON ----------

def load_plan(path):
    with open(path, encoding='utf-8') as f:
        plan = json.load(f)
    if plan.get('status') not in ALLOWED_NODE_STATUS or not isinstance(plan.get('nodes'), list):
        raise ValueError(f'预期 JSON 结构错误：{path}')
    return plan


def save_plan(path, plan):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    plan['built_at'] = now_str()
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(plan, f, ensure_ascii=False, indent=2)
    return path


def new_plan(goal):
    return {'goal': goal, 'built_at': now_str(), 'steps': [], 'nodes': [], 'status': 'draft', 'write_confirmed': False}


def check_plan_refs(plan, lib_by_page):
    """回放前校验：方法 ID 存在、未停用。lib_by_page: {页面名: 方法库}。返回错误列表。"""
    errors = []
    for n in plan['nodes']:
        lib = lib_by_page.get(n['page'])
        m = find_method(lib, n['method_id']) if lib else None
        if m is None:
            errors.append(f'节点 {n["seq"]} 引用的方法 {n["method_id"]} 不存在（页面 {n["page"]}）')
        elif m['status'] != 'active':
            errors.append(f'节点 {n["seq"]} 引用的方法 {n["method_id"]} 已停用')
    return errors


def mark_broken(plan, seq):
    """节点不生效：只标记 broken，不删除任何节点（方案 10.2 第 2 步）。"""
    if not any(n['seq'] == seq for n in plan['nodes']):
        raise KeyError(seq)
    plan['status'] = 'broken'
    plan['broken_seq'] = seq
    return plan


def truncate_from(plan, seq):
    """探索逻辑开始时删除节点 seq 及其后所有节点（方案 10.2 第 3 步）。返回被删除的节点列表。"""
    removed = [n for n in plan['nodes'] if n['seq'] >= seq]
    plan['nodes'] = [n for n in plan['nodes'] if n['seq'] < seq]
    return removed


def mark_ready(plan):
    plan['status'] = 'ready'
    plan.pop('broken_seq', None)
    return plan


def same_method_again(prev_method_id, new_method_id, still_failing):
    """无进展保护（方案 10.3）：修复后得到相同方法且再次不生效则停止。"""
    return still_failing and prev_method_id == new_method_id


def copy_plan(plan):
    return copy.deepcopy(plan)


# ---------- 场景库（弹窗与页面的操作方式，见页面巡检方案 18.9，按场景沉淀） ----------

PAGE_SCENE = 'page'  # 普通页面的场景 ID（非弹窗）
SCENES_FILE = '_scenes.json'


def scenes_path(module, base=None):
    return os.path.join(base or LIBRARY_DIR, module, SCENES_FILE)


def load_scenes(module, base=None):
    """读取模块的场景库；不存在返回空结构。每个场景含 scene_id、title、signature、methods。"""
    path = scenes_path(module, base)
    if not os.path.isfile(path):
        return {'module': module, 'scenes': []}
    with open(path, encoding='utf-8') as f:
        lib = json.load(f)
    for sc in lib.get('scenes', []):
        for m in sc.get('methods', []):
            validate_method(m)
            if m.get('scene_id') != sc['scene_id']:
                raise ValueError(f'方法 {m["id"]} 的 scene_id 与所属场景不一致')
    return lib


def save_scenes(module, lib, base=None):
    path = scenes_path(module, base)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(lib, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return path


def find_scene(lib, scene_id):
    for sc in lib.get('scenes', []):
        if sc['scene_id'] == scene_id:
            return sc
    return None


def match_scene(lib, title):
    """按弹窗标题匹配已知场景：完整匹配优先，其次标题包含场景 title 或 signature 中的文字。
    匹配不到返回 None（即全新场景，由 AI 探索）。"""
    t = normalize_target(title or '')
    if not t:
        return None
    for sc in lib.get('scenes', []):
        if normalize_target(sc.get('title', '')) == t:
            return sc
    for sc in lib.get('scenes', []):
        keys = [normalize_target(sc.get('title', ''))] + [normalize_target(k) for k in sc.get('signature', [])]
        if any(k and k in t for k in keys):
            return sc
    return None


def ensure_scene(lib, scene_id, title, signature=None):
    """取得或新建场景（同一 scene_id 不重复）。返回场景 dict。"""
    sc = find_scene(lib, scene_id)
    if sc is None:
        sc = {'scene_id': scene_id, 'title': title, 'signature': list(signature or []), 'methods': []}
        lib.setdefault('scenes', []).append(sc)
    return sc


def scene_candidates(scene, target, action):
    """在场景内按（规范化字段名，动作）取 active 候选，排序与 candidates 一致。"""
    if scene is None:
        return []
    lib = {'methods': scene.get('methods', [])}
    return candidates(lib, target, action)


def promote_to_scene(lib, scene_id, title, target, action, spec, signature=None):
    """晋升到场景：场景内同一字段与动作已存在则不重复入库。返回 (方法, 是否新增)。"""
    sc = ensure_scene(lib, scene_id, title, signature)
    key = normalize_target(target)
    for m in sc['methods']:
        if normalize_target(m['target']) == key and m['action'] == action and m['spec'] == spec:
            if m['status'] == 'disabled':
                m['status'] = 'active'
            return m, False
    m = {
        'id': next_method_id({'methods': sc['methods']}),
        'scene_id': scene_id,
        'target': target,
        'action': action,
        'spec': spec,
        'anchor': {},
        'verify': {},
        'source': 'ai_explore',
        'status': 'active',
        'stats': {'success': 0, 'fail': 0, 'consec_locate_fail': 0, 'last_used': None},
        'created': now_str(),
    }
    validate_method(m)
    sc['methods'].append(m)
    return m, True
