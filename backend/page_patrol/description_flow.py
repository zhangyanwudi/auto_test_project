# -*- coding: utf-8 -*-
"""
@基建平台巡检 <描述> 的一体化流水线（描述驱动）：

  1. 描述交给 AI，只要求它拆出「名称 + 有序操作列表」（JSON），不要求草稿格式、不提问；
  2. 代码把操作步骤与执行节点保存到预期计划；requirements 只保存页面路径、数据和写入边界约定；
  3. engine.explore：每一步先从方法库找方法，找不到才调 AI 在页面上探索，新动作补入方法库，生成预期 JSON；
  4. engine.replay 回放刚生成的预期 JSON，回放成功才算完成，并生成巡检脚本。

写入边界：「提交/保存」步骤默认不执行。回放到写入边界前通过即视为回放成功（返回码 2），
边界之后的步骤需用户确认写入后再回放。
"""
import ast
import json
import re

from page_patrol import assistant, engine, store

# 拆解规则不写在这里：一律读约定文件（第 2、3、4 节），改规则只改文档。
# 这里只保留「输出格式」与「读哪份文档」的最小外壳。
DECOMPOSE_PROMPT = (
    '你是页面巡检助手。用户在和你对话：先把用户这一条描述理解清楚，再用自然语言回复一句，最后给出拆解结果。\n'
    '只输出一个 JSON 对象，不要任何其它文字：\n'
    '{"reply":"给用户看的自然语言回复","name":"模块--页面--操作","steps":[{"action":"click","target":"按钮文字","navigation":false},{"action":"type","target":"输入框标签","value":"${inputs.字段名}"},{"action":"click_row","target":"行内按钮文字","row":"${inputs.字段名}"}]}\n'
    '- reply：一到三句话，说明你理解到的操作、识别到的页面与关键数据，以及拆成了几步。'
    '用户提问或描述不清时，在 reply 里直接向用户确认。这段文字会原样显示在对话里。\n'
    '- name / steps：拆解结果；用户只是提问、还不需要拆解时，name 给空字符串、steps 给空数组。\n'
    '- steps 优先使用结构化动作对象，只允许 action/target/value/row/navigation 字段；action 只可为 click、click_row、type、select、upload、pick_date。'
    '导航点击使用 navigation=true；click_row 必须有 row 与 target；type/select/upload/pick_date 的 value 必须是用户描述、数据约定或运行参数提供的值。\n'
    '- 新输出不得使用字符串步骤或函数调用伪代码；旧自然语言/简单函数调用只用于服务端兼容历史会话。\n'
    '- 达人昵称输入字段固定为「达人昵称」，缓存引用写成 ${inputs.达人昵称}；禁止使用 nickname 或 ${inputs.nickname}。\n'
    '\n'
    '拆解规则、数据来源、缓存昵称读取、动作写法和多轮描述处理，全部以随消息附带的约定文件为准'
    '（重点看第 2 节数据与缓存、第 3 节需求拆解与多轮对话、第 4 节探索流程）。\n'
    '严格按约定执行，不要自创写法，不要把多个动作合并成一步。'
)


# 修复对话：让 AI 结合对话上下文与当前用例，用自然语言说明它打算怎么修。
# 规则同样以约定文件为准（第 4 节探索与修复、第 6 节写入边界）。
REPAIR_PROMPT = (
    '你是页面巡检用例的修复助手。用户在和你就某条用例的修复进行对话。\n'
    '只输出一个 JSON 对象，不要任何其它文字：\n'
    '{"reply": "给用户看的自然语言回复", "confident": true 或 false}\n'
    '- reply：一到三句话。说明你定位到第几步、这一步现在是什么、打算怎么改。'
    '这段文字会原样显示在对话里，用业务语言，不要出现 JSON 字段名或方法 ID。\n'
    '- confident：能否确定怎么修。需要用户补充（改哪一步、改成什么、是否多步一起改）时置 false，'
    '并在 reply 里用一句话把问题问清楚，同时写明你已经识别到的内容。\n'
    '\n'
    '修复规则、临时节点、截断与重新探索的方式全部以随消息附带的约定文件为准'
    '（重点看第 4 节探索流程和第 6 节写入边界）。'
)


def repair_messages(context, case_name, steps, failed_seq=None, reason=''):
    """修复对话请求的消息列表：系统提示 + 约定文件 + 当前用例步骤 + 失败信息 + 对话上下文。

    context: 对话上下文 [{'role','content'}]，即页面上的对话。
    steps: 用例步骤 [{'seq','text'}]，供 AI 定位。
    """
    contract = ''
    try:
        with open(engine.CONTRACT_DOC, encoding='utf-8') as f:
            contract = f.read()
    except OSError:
        pass
    system = REPAIR_PROMPT + ('\n\n===== 约定文件全文 =====\n' + contract if contract else '')
    rows = '\n'.join(f'{s.get("seq")}. {s.get("text") or ""}' for s in (steps or []))
    facts = [f'用例：{case_name}', f'## 当前用例步骤（共 {len(steps or [])} 步）\n{rows or "（无）"}']
    if failed_seq:
        facts.append(f'最近一次失败步骤：第 {failed_seq} 步')
    if reason:
        facts.append(f'失败原因：{reason}')
    messages = [{'role': 'system', 'content': system},
                {'role': 'user', 'content': '\n\n'.join(facts)}]
    for m in context or []:
        role = m.get('role') if isinstance(m, dict) else 'user'
        content = (m.get('content') if isinstance(m, dict) else m) or ''
        if role in ('user', 'assistant') and content.strip():
            messages.append({'role': role, 'content': content})
    return messages


def parse_repair_reply(text):
    """解析修复对话的 JSON：返回 (reply, confident)。不合法抛 ValueError。"""
    m = re.search(r'\{.*\}', text or '', re.S)
    if not m:
        raise ValueError('AI 未返回 JSON')
    try:
        obj = json.loads(m.group(0))
    except ValueError as e:
        raise ValueError(f'AI 返回的 JSON 无法解析：{e}')
    reply = str(obj.get('reply') or '').strip()
    if not reply:
        raise ValueError('AI 未给出回复文字')
    return reply, bool(obj.get('confident'))


def decompose_messages(context, hint_images=None):
    """拆解请求：系统提示 + 约定全文 + 对话上下文，并把本条用户截图作为多模态内容发送。"""
    if isinstance(context, str):
        context = [{'role': 'user', 'content': context}]
    contract = ''
    try:
        with open(engine.CONTRACT_DOC, encoding='utf-8') as f:
            contract = f.read()
    except OSError:
        pass
    system = DECOMPOSE_PROMPT + ('\n\n===== 约定文件全文 =====\n' + contract if contract else '')
    messages = [{'role': 'system', 'content': system}]
    for m in context or []:
        role = m.get('role') if isinstance(m, dict) else 'user'
        content = (m.get('content') if isinstance(m, dict) else m) or ''
        if role in ('user', 'assistant') and content.strip():
            messages.append({'role': role, 'content': content})
    if hint_images:
        blocks = engine._hint_image_blocks(hint_images)
        user_index = next((i for i in range(len(messages) - 1, 0, -1)
                           if messages[i]['role'] == 'user'), None)
        image_note = {'type': 'text', 'text': '以下是用户本条描述附带的参考截图，请结合其文字内容理解，不要假设未展示的信息。'}
        if user_index is None:
            messages.append({'role': 'user', 'content': [image_note, *blocks]})
        else:
            text = messages[user_index]['content']
            messages[user_index]['content'] = [
                {'type': 'text', 'text': text}, image_note, *blocks,
            ]
    return messages

# 缓存句式：「缓存「达人昵称」为「值」」/「缓存「达人昵称」」（值取本流程录入值）
CACHE_SENTENCE = re.compile(r'^缓存「([^」]+)」(?:为「([^」]*)」)?$')
# 缓存字段 → kol_sys.json 中的键（与人工 case 读取的键保持一致）
CACHE_FIELD_KEYS = {'达人昵称': 'nickname', '达人名称': 'nickname', '昵称': 'nickname',
                    '达人类型': '达人类型'}
CACHE_NAME = 'kol_sys'
CACHE_KEY = 'kol_sys'


def split_cache_steps(steps):
    """拆出缓存步骤：返回 (页面步骤, 缓存项)。缓存步骤不交给引擎，避免当成页面动作。"""
    page_steps, caches = [], []
    for s in steps:
        m = CACHE_SENTENCE.match((s or '').strip())
        if m:
            caches.append({'text': s, 'field': m.group(1).strip(), 'value': (m.group(2) or '').strip()})
        else:
            page_steps.append(s)
    return page_steps, caches


_TS_PATTERN = re.compile(r'\{\{\s*(?:ts|时间)\s*\}\}')


def render_value(value, ts=None):
    """缓存值渲染：{{ts}} / {{时间}}（容忍空格）= ts。

    ts 由调用方传入，与本次探索共用同一个时间戳；不传则现生成。
    渲染后仍残留 {{...}} 说明写法不受支持，直接报错，避免把字面量写进缓存。
    """
    from page_patrol import engine
    ts = ts or engine.make_ts()
    out = _TS_PATTERN.sub(ts, value or '')
    left = re.findall(r'\{\{[^{}]*\}\}', out)
    if left:
        raise ValueError(f'缓存值存在不支持的占位符：{"、".join(left)}；只支持 {{{{ts}}}} 与 {{{{时间}}}}')
    return out


def _find_entered_value(steps, field):
    """从页面步骤里找同字段的录入值：录入「达人昵称」为「X」。"""
    pat = re.compile(r'^(?:录入|填写|输入|选择)「([^」]+)」为「([^」]+)」$')
    for s in steps:
        m = pat.match((s or '').strip())
        if not m:
            continue
        name, value = m.group(1), m.group(2)
        if name == field or field in name or name in field:
            return value
    return ''


def apply_cache_steps(caches, steps, on_event=None, ts=None):
    """把缓存项写入 kol_sys.json。返回本次写入的 {键: 值}；取不到值抛 ValueError。

    ts: 本次运行时间戳；与 engine.explore 共用，保证缓存值与页面实际录入值一致。
    """
    if not caches:
        return {}
    from base_utils.persist_base import PersistBase
    from page_patrol.patrol_core import CACHE_DIR

    store = PersistBase(CACHE_NAME, persist_dir=CACHE_DIR)
    data = dict(store.get(CACHE_KEY) or {})
    written = {}
    for c in caches:
        value = c['value'] or _find_entered_value(steps, c['field'])
        if not value:
            raise ValueError(f'缓存步骤「{c["text"]}」没有可缓存的值：请写成「缓存「{c["field"]}」为「值」」，'
                             f'或在同一描述里先录入「{c["field"]}」')
        value = render_value(value, ts)
        key = CACHE_FIELD_KEYS.get(c['field'], c['field'])
        data[key] = value
        written[key] = value
        if on_event:
            on_event({'text': c['text'], 'status': 'ok', 'detail': f'已写入 {CACHE_NAME}.json：{key}={value}'})
    store.put(CACHE_KEY, data)
    return written



_STRUCTURED_ACTIONS = {'click', 'click_row', 'type', 'select', 'upload', 'pick_date'}
_INPUT_NICKNAME_ALIAS = re.compile(r'\$\{inputs\.nickname\}')


def _normalize_runtime_refs(text):
    """旧提示里的 nickname 别名统一映射到工作台业务字段名。"""
    return _INPUT_NICKNAME_ALIAS.sub('${inputs.达人昵称}', text)


def _action_object_to_sentence(action, name):
    """把受限结构化动作对象转换为引擎现有的自然语言步骤。"""
    if not isinstance(action, dict):
        raise ValueError('每个结构化步骤必须是 JSON 对象')
    allowed = {'action', 'target', 'value', 'row', 'navigation'}
    extra = set(action) - allowed
    if extra:
        raise ValueError('结构化步骤含未知字段：' + '、'.join(sorted(extra)))
    verb = action.get('action')
    if verb not in _STRUCTURED_ACTIONS:
        raise ValueError(f'不支持的步骤动作：{verb!r}')
    fields_by_action = {
        'click': {'target', 'navigation'},
        'click_row': {'target', 'row'},
        'type': {'target', 'value'},
        'select': {'target', 'value'},
        'upload': {'target', 'value'},
        'pick_date': {'target', 'value'},
    }
    unexpected = set(action) - fields_by_action[verb] - {'action'}
    if unexpected:
        raise ValueError(f'动作 {verb} 不支持字段：' + '、'.join(sorted(unexpected)))
    def text_field(key, required=True):
        value = action.get(key)
        if value is None and not required:
            return ''
        if not isinstance(value, str) or not value.strip() or '\n' in value or '「' in value or '」' in value:
            raise ValueError(f'步骤字段 {key} 必须是非空的单行字符串')
        return _normalize_runtime_refs(value.strip())

    target = text_field('target')
    if verb == 'click_row':
        row = text_field('row')
        return f'点击「{row}」那一行内的「{target}」'
    if verb == 'click':
        navigation = action.get('navigation')
        if navigation is not None and not isinstance(navigation, bool):
            raise ValueError('navigation 必须是布尔值')
        if navigation is None:
            navigation = target in name.split('--')[:2]
        return f'点击「{target}」' + ('（导航）' if navigation else '')

    value = text_field('value')
    if verb == 'pick_date':
        return f'选择「{target}」的日期为「{value}」'
    return f'{"录入" if verb == "type" else "选择" if verb == "select" else "上传"}「{target}」为「{value}」'


def _legacy_action_calls_to_steps(text, name):
    """安全兼容旧版模型输出的 click(label=...) 字符串；只解析 AST，不执行表达式。"""
    if not re.match(r'^\s*(?:click|click_row|type|select|upload|pick_date)\s*\(', text):
        return None
    try:
        tree = ast.parse(text, mode='exec')
    except SyntaxError as exc:
        raise ValueError('旧格式动作字符串语法不完整；请使用结构化 steps 对象') from exc
    if not tree.body:
        raise ValueError('动作步骤为空')
    steps = []
    for statement in tree.body:
        if not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Call) or \
                not isinstance(statement.value.func, ast.Name):
            raise ValueError('旧格式只允许由白名单动作调用组成，不执行代码')
        call = statement.value
        verb = call.func.id
        if verb not in _STRUCTURED_ACTIONS or call.args:
            raise ValueError(f'旧格式动作不受支持：{verb}')
        allowed_kwargs = {
            'click': {'label', 'navigation'},
            'click_row': {'label', 'row'},
            'type': {'label', 'value'},
            'select': {'label', 'value'},
            'upload': {'label', 'value'},
            'pick_date': {'label', 'value'},
        }[verb]
        values = {}
        for keyword in call.keywords:
            if keyword.arg is None or keyword.arg in values:
                raise ValueError('动作参数不能使用展开语法或重复字段')
            try:
                value = ast.literal_eval(keyword.value)
            except (ValueError, TypeError) as exc:
                raise ValueError('动作参数必须是字面字符串或布尔值') from exc
            if not isinstance(value, (str, bool)):
                raise ValueError('动作参数只支持字符串或布尔值')
            values[keyword.arg] = value
        unexpected = set(values) - allowed_kwargs
        if unexpected:
            raise ValueError(f'动作 {verb} 不支持参数：' + '、'.join(sorted(unexpected)))
        mapping = {'label': 'target'}
        action = {'action': verb}
        for source, target in mapping.items():
            if source in values:
                action[target] = values[source]
        for key in ('value', 'row', 'navigation'):
            if key in values:
                action[key] = values[key]
        steps.append(_action_object_to_sentence(action, name))
    return steps


def _normalize_decomposed_steps(raw_steps, name):
    if not isinstance(raw_steps, list):
        raise ValueError('steps 必须是字符串或动作对象组成的数组')
    normalized = []
    for raw_step in raw_steps:
        if isinstance(raw_step, dict):
            normalized.append(_action_object_to_sentence(raw_step, name))
        elif isinstance(raw_step, str) and raw_step.strip():
            text = _normalize_runtime_refs(raw_step.strip())
            converted = _legacy_action_calls_to_steps(text, name)
            normalized.extend(converted if converted is not None else [text])
        else:
            raise ValueError('steps 中只能包含非空字符串或结构化动作对象')
    return normalized


def parse_decompose(text, allow_empty=False):
    """解析 AI 返回的 JSON：取第一个 {...} 对象。

    返回 (name, steps, reply)。reply 是给用户看的自然语言回复（AI 对话内容）。
    allow_empty=True 时允许 steps 为空（用户只是提问、还不需要拆解）。
    不合法抛 ValueError。
    """
    m = re.search(r'\{.*\}', text or '', re.S)
    if not m:
        raise ValueError('AI 未返回操作 JSON')
    try:
        obj = json.loads(m.group(0))
    except ValueError as e:
        raise ValueError(f'AI 返回的 JSON 无法解析：{e}')
    reply = str(obj.get('reply') or '').strip()
    raw_steps = obj.get('steps') or []
    if not raw_steps:
        if allow_empty:
            return '', [], reply
        raise ValueError('AI 未拆出任何操作')
    name = assistant.check_name(obj.get('name') or '')
    steps = _normalize_decomposed_steps(raw_steps, name)
    if not steps:
        raise ValueError('AI 未拆出任何操作')
    # 缓存步骤由 apply_cache_steps 单独处理，不参与页面句式校验
    page_steps = [s for s in steps if not CACHE_SENTENCE.match(s)]
    bad = engine.check_draft_sentences(
        '## 操作步骤\n' + '\n'.join(f'{i}. {s}' for i, s in enumerate(page_steps, 1))) if page_steps else []
    if bad:
        raise ValueError('操作句式不符合引擎要求：' + '；'.join(bad[:5]))
    # 元素目标不能是数据值或占位符：AI 自己编的测试值（如「自动化测试{{ts}}」）被当成点击目标时，
    # 页面永远找不到，回填错误让它按描述里的真实界面文字重写
    bad_targets = [s for s in page_steps
                   if engine.extract_target(s).find('{{') >= 0 or '${' in engine.extract_target(s)]
    if bad_targets:
        raise ValueError('以下步骤把数据值/占位符当成了元素目标，元素目标必须是页面上的真实文字：'
                         + '；'.join(bad_targets[:5]) + '。请按用户描述里的界面文字重新写；'
                         '描述未给值的，在 reply 里向用户确认，不要编造测试值。')
    return name, steps, reply


def build_spec(name, steps):
    """兼容旧格式：生成包含操作步骤的 requirements 文本，仅供旧计划迁移与测试使用。"""
    module, page, _ = name.split('--')
    body = '\n'.join(f'{i}. {s}' for i, s in enumerate(steps, 1))
    return (f'# {name}\n\n## 页面路径\n{module}--{page}\n\n'
            f'## 操作步骤（自然语言）\n{body}\n\n## 数据约定\n| 字段 | 来源 | 值 |\n|---|---|---|\n'
            f'| 写入边界 | 默认 | 不执行 |\n')


def build_requirements(name):
    """生成仅含页面路径与数据/写入边界约定的 requirements，不写操作步骤。"""
    module, page, _ = name.split('--')
    return (f'# {name}\n\n## 页面路径\n{module}--{page}\n\n'
            '## 数据约定\n| 字段 | 来源 | 值 |\n|---|---|---|\n'
            '| 写入边界 | 默认 | 不执行 |\n')


def run(description, call_ai, progress=None, gen_case=True):
    """执行整条流水线。call_ai(messages) -> str；progress(text) 实时回报。

    返回 dict：name, explore, replay, case, case_error。
    AI 拆解失败等前置错误抛 ValueError，由调用方转为聊天里的失败提示。
    """
    say = progress or (lambda _t: None)
    say('🧠 正在拆解操作…')
    name, steps, _reply = parse_decompose(call_ai(decompose_messages(description)))
    say(f'🧭 已拆出 {len(steps)} 个操作：{name}，开始探索页面…')
    saved = assistant.save_requirements(name, build_requirements(name), overwrite=True, auto=True)
    _spec_path, plan_path = assistant._paths(name)
    _, parsed_steps = engine.parse_spec_text(build_spec(name, steps))
    plan = store.new_plan(name)
    plan['spec'] = saved['path']
    module, page = engine.library_key(name)
    plan['library'] = {'module': module, 'page': page}
    plan['steps'] = [step['text'] for step in parsed_steps]
    store.save_plan(plan_path, plan)

    explore_res = assistant.explore(name, {}, progress=progress)
    out = {'name': name, 'explore': explore_res, 'replay': None, 'case': None, 'case_error': None}
    if explore_res['code'] not in (0, 2):
        return out  # 探索失败：不回放、不生成脚本

    say('🔁 回放刚生成的预期 JSON…')
    out['replay'] = assistant.replay(name, {}, progress=progress)
    if out['replay']['code'] in (0, 2) and gen_case and explore_res['code'] == 0:
        try:
            out['case'] = assistant.gen_case(name)
        except ValueError as e:
            out['case_error'] = str(e)
    return out
