# -*- coding: utf-8 -*-
"""
页面巡检第二阶段：浏览器探索（op explore）与回放修复（op replay）。

约定来源：page_patrol/docs/页面巡检方案.md（第 5、6、10 节）。
  - 探索：先在方法库中取候选逐个尝试；全部失败才对该步骤调用 AI（无界面）。
  - AI 只能输出一个白名单动作（6.2），执行后不立即入库。
  - 二次验证：探索结束后在全新无痕 context 中从头完整回放预期 JSON，通过才晋升方法入库。
  - 回放：只读预期 JSON 与方法库，不调用 AI；节点不生效 → 标记 broken → 从失败步骤进入探索 → 删除失败节点及后续节点后补全，再全量验证。
  - 写入边界（提交/保存类）默认不参与探索，需 --confirm-write 明确确认。

浏览器能力复用 apps/case_govern/case_runner（replay_actions、observe_page、_call_ai_vision 等）。
"""
import os
import re
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from page_patrol import store
from page_patrol.validate_module import ACTION_NAMES

PATROL_DIR = os.path.dirname(os.path.abspath(__file__))
CONTRACT_DOC = os.path.join(PATROL_DIR, 'docs', '页面巡检方案.md')
BOUNDARY_WORDS = ('提交', '保存')
VERB_ACTIONS = [('点击', 'click'), ('保存', 'click'), ('提交', 'click'), ('选择', 'select'),
                ('录入', 'type'), ('填写', 'type'), ('输入', 'type'), ('上传', 'upload')]


# ---------- 需求文件解析 ----------

def _section(text, title):
    m = re.search(rf'^##\s*{re.escape(title)}[^\n]*$(.*?)(?=^##\s|\Z)', text, re.M | re.S)
    return m.group(1) if m else ''


_VERB_RE = r'(?:点击|填写|选择|上传|录入|输入|保存|提交)'
TS_TOKEN = '{{ts}}'


def extract_target(content):
    """元素目标取法：行内按钮优先取按钮文字，其他步骤按行首/动词后的目标识别。"""
    row_click = _CLICK_ROW_SENTENCE.match(content)
    if row_click:
        return row_click.group(2)
    m = re.match(r'^「(.+?)」', content)
    if m:
        return m.group(1)
    m = re.search(_VERB_RE + r'「(.+?)」', content)
    if m:
        return m.group(1)
    m = re.search(r'「(.+?)」', content)
    return m.group(1) if m else content


ALLOWED_PLACEHOLDERS = ('{{ts}}', '{{user_name}}')

# 行句式：行内按钮引用数据行，表格动作引用具体行号与列。
_CLICK_ROW_SENTENCE = re.compile(r'^点击「([^」]+)」那一行内的「([^」]+)」$')
_ROW_SENTENCE = re.compile(r'^第 (\d+) 行的「([^」]+)」(选择|录入|上传)「([^」]+)」$')
_ROW_ACTION = {'选择': 'table_select', '录入': 'table_type', '上传': 'table_upload'}


def check_placeholders(text):
    """拦截未知占位符（如 {{活动名称}}）：这类占位符引擎不会替换，会被当作普通文字录入。"""
    unknown = sorted({m for m in re.findall(r'\{\{[^{}]*\}\}', text) if m not in ALLOWED_PLACEHOLDERS})
    if unknown:
        raise ValueError('存在不支持的占位符：' + '、'.join(unknown) + '；只允许 {{ts}} 与 {{user_name}}')


WRITE_BOUNDARY_KEY = '写入边界'
WRITE_BOUNDARY_DEFAULT = '不执行'


def write_boundary_default(spec_path):
    """草稿中写入边界的默认项：「执行」或「不执行」。直接解析「数据约定」表中的「写入边界」行，
    不经过 spec_data（spec_data 会排除该行，避免进入录入值）。未写或值不合法时为「不执行」。"""
    with open(spec_path, encoding='utf-8') as f:
        text = f.read()
    for line in _section(text, '数据约定').splitlines():
        line = line.strip()
        if not line.startswith('|'):
            continue
        cells = [c.strip() for c in line.strip('|').split('|')]
        if len(cells) >= 3 and cells[0] == WRITE_BOUNDARY_KEY:
            return '执行' if cells[2] == '执行' else WRITE_BOUNDARY_DEFAULT
    return WRITE_BOUNDARY_DEFAULT


def spec_data(spec_path):
    """读取 requirements「## 数据约定」表格：字段 → 值。表头与分隔行跳过；占位符在 resolve_inputs 中替换。"""
    with open(spec_path, encoding='utf-8') as f:
        text = f.read()
    data = {}
    for line in _section(text, '数据约定').splitlines():
        line = line.strip()
        if not line.startswith('|') or set(line) <= set('|- :'):
            continue
        cells = [c.strip() for c in line.strip('|').split('|')]
        if len(cells) >= 3 and cells[0] not in ('字段', '') and cells[0] != WRITE_BOUNDARY_KEY:
            data[cells[0]] = cells[2]
    return data


_SUPPLEMENT_SUFFIX = re.compile(r'（补充：[^）]*）$')
_RETRY_SUPPLEMENT_VALUES = {'按当前页面重新识别', '重新识别当前页面'}


def _split_step_annotations(text):
    """拆出步骤正文、导航标记与末尾补充说明，兼容旧版补充说明写在导航标记后。"""
    core = (text or '').strip()
    is_nav = False
    notes = []
    while True:
        if core.endswith('（导航）'):
            is_nav = True
            core = core[:-len('（导航）')].rstrip()
            continue
        match = _SUPPLEMENT_SUFFIX.search(core)
        if match:
            notes.insert(0, match.group(0))
            core = core[:match.start()].rstrip()
            continue
        break
    return core, is_nav, notes


# 规范中文步骤句式（页面巡检方案 3.2）：每条内部步骤必须匹配，否则保存前拒绝。
_DRAFT_SENTENCES = [
    re.compile(r'^(?:点击|选择|录入|上传)「[^」]+」(?:为「[^」]+」)?$'),
    re.compile(r'^点击「[^」]+」(?:并选择「[^」]+」)?$'),
    re.compile(r'^点击「[^」]+」那一行内的「[^」]+」$'),
    re.compile(r'^点击行内「[^」]+」$'),
    re.compile(r'^点击「[^」]+」新增$'),
    re.compile(r'^选择「[^」]+」的日期为「\d{4}-\d{2}-\d{2}」$'),
    re.compile(r'^选择「[^」]+」的(?:开始|结束)?日期为「\d{4}-\d{2}-\d{2}」$'),
    re.compile(r'^(?:在第 \d+ 行|第 \d+ 行|每一行)的「[^」]+」(?:选择|录入|上传)「[^」]+」$'),
    re.compile(r'^每一行（共 \d+ 行）依次完成.+$'),
]


def check_draft_sentences(content):
    """校验草稿「操作步骤」每一条是否符合 8.1 句式；返回不合规的句子列表（空表示通过）。"""
    bad = []
    for line in _section(content, '操作步骤').splitlines():
        m = re.match(r'^\s*\d+[\.、]\s*(.+?)\s*$', line)
        if not m:
            continue
        text = m.group(1)
        core, _is_nav, _notes = _split_step_annotations(text)
        if not any(p.match(core) for p in _DRAFT_SENTENCES):
            bad.append(text)
    return bad


def parse_spec(spec_path, allow_empty=False, step_texts=None):
    """从 requirements 读取约定；步骤可由计划文件提供，兼容旧版内嵌步骤的 requirements。"""
    with open(spec_path, encoding='utf-8') as f:
        text = f.read()
    return parse_spec_text(text, source=spec_path, allow_empty=allow_empty, step_texts=step_texts)


def parse_spec_text(text, source='<memory>', allow_empty=False, step_texts=None):
    """解析约定文本和步骤，返回 (页面路径, 步骤列表)。

    优先使用 plan 中的 step_texts；未提供时兼容旧版 requirements 的内嵌编号步骤。
    每个步骤 = {seq, kind, page, text, target, action}。
    """
    check_placeholders(text)
    page_lines = [l.strip() for l in _section(text, '页面路径').splitlines() if l.strip()]
    page = page_lines[0] if page_lines else ''
    steps = []

    def _add(content, kind, source_text=None):
        display_text = source_text or content
        crm = _CLICK_ROW_SENTENCE.match(content)
        if crm:
            row, target = crm.group(1), crm.group(2)
            steps.append({'seq': len(steps) + 1, 'kind': kind, 'page': page, 'text': display_text,
                          'target': target, 'action': 'click_row', 'row': row, 'intent': False})
            return
        rm = _ROW_SENTENCE.match(content)
        if rm:
            row, column, verb, value = int(rm.group(1)) - 1, rm.group(2), rm.group(3), rm.group(4)
            steps.append({'seq': len(steps) + 1, 'kind': kind, 'page': page, 'text': display_text,
                          'target': column, 'action': _ROW_ACTION[verb],
                          'row': row, 'column': column, 'value': value})
            return
        action = next((a for verb, a in VERB_ACTIONS if verb in content), 'click')
        intent = content.startswith(('录入「', '填写「', '输入「', '选择「'))  # 动作以页面实际控件类型为准
        steps.append({'seq': len(steps) + 1, 'kind': kind, 'page': page, 'text': display_text,
                      'target': extract_target(content), 'action': action, 'intent': intent})

    # 旧草稿兼容：「## 页面进入」段落全部视为导航
    for line in _section(text, '页面进入').splitlines():
        m = re.match(r'^\s*\d+[\.、]\s*(.+?)\s*$', line)
        if m:
            _add(m.group(1), 'nav')
    if step_texts is None:
        operation_lines = _section(text, '操作步骤').splitlines()
    else:
        operation_lines = [
            f'{i}. {item.get("text", "") if isinstance(item, dict) else item}'
            for i, item in enumerate(step_texts, 1)
        ]
    for line in operation_lines:
        m = re.match(r'^\s*\d+[\.、]\s*(.+?)\s*$', line)
        if not m:
            continue
        original = m.group(1)
        content, is_nav, notes = _split_step_annotations(original)
        visible_notes = [note for note in notes
                         if note[len('（补充：'):-1].strip() not in _RETRY_SUPPLEMENT_VALUES]
        display_text = content + ''.join(visible_notes) + ('（导航）' if is_nav else '')
        _add(content, 'nav' if is_nav else 'op', source_text=display_text)
    if not any(s['kind'] == 'op' for s in steps) and not allow_empty:
        raise ValueError(f'未提供可执行的页面操作步骤：{source}')
    return page, steps


def parse_plan_steps(spec_path, plan, allow_empty=False):
    """从计划的 steps 读取工作台步骤；旧计划缺少 steps 时回退解析旧 requirements。"""
    with open(spec_path, encoding='utf-8') as f:
        text = f.read()
    stored = plan.get('steps')
    return parse_spec_text(text, source=spec_path, allow_empty=allow_empty,
                           step_texts=stored if stored else None)


def resolve_inputs(inputs):
    """替换 {{ts}} 为本次运行的时间戳 yyyyMMddHHmmss（UTC+8），保证每次执行名称唯一。

    返回的字典额外带 __ts__，供展示时还原步骤原文中的时间戳。
    """
    ts = datetime.now(timezone(timedelta(hours=8))).strftime('%Y%m%d%H%M%S')
    out = {k: (str(v).replace(TS_TOKEN, ts) if isinstance(v, str) else v) for k, v in (inputs or {}).items()}
    out['__ts__'] = ts
    return out


def is_boundary(step_or_node):
    """写入边界：点击类且目标含提交/保存（方案第 9 节）。"""
    return step_or_node['action'] == 'click' and any(w in step_or_node['target'] for w in BOUNDARY_WORDS)


def library_key(goal):
    """goal 形如 模块--页面--操作，方法库按 (模块, 页面) 保存；两段时页面即为第二段。"""
    segs = [s for s in re.split(r'\s*--\s*', goal.strip()) if s]
    if len(segs) < 2:
        raise ValueError(f'goal 层级不足：{goal}')
    return segs[0], segs[1]


# ---------- 执行单个动作 ----------

def classify(exc):
    """失败类别：locate（定位）/ verify（校验）/ env（环境）。"""
    from apps.case_govern.case_runner.explorer import ExploreError
    if isinstance(exc, ExploreError):
        return 'verify' if re.search(r'校验|未出现|不符|未找到文字|页面无变化', str(exc)) else 'locate'
    if type(exc).__name__ == 'TimeoutError':
        return 'locate'
    return 'env'


# 动作类别：类别是动作的属性；新学到的动作也要声明类别，AI 只能在同类别内探索。
ACTION_CATEGORY = {
    'click': '点击', 'click_row': '点击', 'click_css': '点击',
    'type': '录入', 'table_type': '录入',
    'select': '选择', 'select_first': '选择', 'pick_date': '选择', 'table_select': '选择',
    'upload': '上传', 'table_upload': '上传',
    'wait': '等待', 'wait_filled': '等待',
    'press': '按键', 'scroll': '滚动', 'recognize': '识别',
}


def action_category(action):
    """动作所属类别；未声明的动作返回 None（须在动作库中补充类别后才允许探索）。"""
    return ACTION_CATEGORY.get(action)


def same_category_actions(action):
    """与该动作同类别的其他动作（用于同类内换一种试，如 click ↔ click_row）。"""
    cat = action_category(action)
    return [a for a, c in ACTION_CATEGORY.items() if c == cat and a != action] if cat else []


ROW_KEYS = ('row', 'column', 'value')


def with_row_params(method, step_or_node):
    """行内按钮/表格动作的行参数覆盖到方法 spec 上（浅拷贝，不改原方法）。"""
    if method.get('action') not in ('click_row', 'table_select', 'table_type', 'table_upload'):
        return method
    spec = dict(method.get('spec') or {})
    for k in ROW_KEYS:
        if k in step_or_node:
            spec[k] = step_or_node[k]
    m = dict(method)
    m['spec'] = spec
    return m


def exec_method(page, method, marker, inputs, upload=None):
    from apps.case_govern.case_runner.explorer import replay_actions
    replay_actions(page, [dict(method['spec'], action=method['action'])], marker,
                   upload_file_path=upload, inputs=inputs, where=f'方法 {method["id"]}：')


def exec_ai_action(page, action, marker, inputs, upload=None):
    from apps.case_govern.case_runner.explorer import replay_actions
    # 日志（不改行为）：记录本次 AI 动作的目标文字，便于判断点中的是哪个元素
    try:
        probe = page.locator(f'button:has-text("{action.get("label", "")}")').first if action.get('label') else None
        if probe is not None and probe.count():
            txt = (probe.inner_text(timeout=1000) or '').strip()[:40]
            print(f'[AI动作] {action.get("action")} label={action.get("label")!r} 命中按钮文字={txt!r}', flush=True)
        else:
            print(f'[AI动作] {action.get("action")} label={action.get("label")!r}（未找到 button）', flush=True)
    except Exception:  # noqa: BLE001
        pass
    replay_actions(page, [action], marker, upload_file_path=upload, inputs=inputs, where='AI 探索：')


# ---------- 浏览器会话（每次都是新的无痕 context） ----------

MAXIMIZED_WIDTH, MAXIMIZED_HEIGHT = 1920, 1080  # 无界面下模拟最大化的视口


@contextmanager
def fresh_page(headless=True):
    from playwright.sync_api import sync_playwright
    from apps.case_govern.case_runner.runner import DEFAULT_START_URL, _inject_explore_login
    with sync_playwright() as p:
        # 约定：操作前浏览器必须最大化。有界面用系统最大化窗口（no_viewport 随窗口尺寸）；
        # 无界面没有窗口，用与最大化窗口一致的大视口，保证布局与最大化后相同（侧边栏等不会因窄屏被折叠）。
        browser = p.chromium.launch(headless=headless,
                                    args=['--start-maximized'] if not headless else ['--window-size=1920,1080'])
        if headless:
            context = browser.new_context(viewport={'width': MAXIMIZED_WIDTH, 'height': MAXIMIZED_HEIGHT})
        else:
            context = browser.new_context(no_viewport=True)
        # 无痕：不复用 cookie/storage/profile
        try:
            _inject_explore_login(context, DEFAULT_START_URL)
            page = context.new_page()
            page.goto(DEFAULT_START_URL, wait_until='domcontentloaded', timeout=30000)
            # 约定：首页渲染完成（网络空闲）后才开始操作；domcontentloaded 时菜单尚未渲染，会找不到元素
            page.wait_for_load_state('networkidle', timeout=30000)
            yield page
        finally:
            context.close()
            browser.close()


def _marker():
    from apps.case_govern.case_runner.runner import _gen_unique_name
    return _gen_unique_name()


# ---------- AI 探索（单步，只调用一次） ----------

def _contract_text():
    with open(CONTRACT_DOC, encoding='utf-8') as f:
        return f.read()


# 每个动作允许的字段（与执行器 explorer.replay_actions 读取的字段一致；随 AI 请求动态注入）
ACTION_FIELDS = {
    'click': ['label'],
    'click_row': ['row', 'label'],
    'click_css': ['selector'],
    'type': ['label', 'value'],
    'select': ['label', 'value'],
    'pick_date': ['label', 'value'],  # value 为 YYYY-MM-DD（草稿按此格式填写）
    'select_first': ['label'],
    'upload': ['label'],
    'press': ['key'],
    'scroll': ['direction', 'px'],
    'wait': ['ms'],
    'recognize': ['label', 'timeout_ms'],
    'wait_filled': ['label', 'timeout_ms'],
    'table_select': ['row', 'column', 'value'],
    'table_type': ['row', 'column', 'value'],
    'table_upload': ['row', 'column', 'value'],
}
ACTION_FIELDS_TEXT = '动作与字段（只能用下列字段）：\n' + '\n'.join(
    f'- {a}：' + ('、'.join(f) if f else '无') for a, f in ACTION_FIELDS.items()) + '\n'


def _hint_image_blocks(paths):
    """把工作台上传的参考截图转换为网关可识别的 image_url 消息块。"""
    import base64

    if not paths:
        return []
    if isinstance(paths, (str, os.PathLike)):
        paths = [paths]
    if len(paths) > 4:
        raise ValueError('参考截图最多支持 4 张')
    from base_utils.logger_base import _log_dir

    root = os.path.realpath(_log_dir)
    blocks = []
    for path in paths:
        real = os.path.realpath(path)
        try:
            inside_log_dir = os.path.commonpath((root, real)) == root
        except ValueError:
            inside_log_dir = False
        if not inside_log_dir or not os.path.isfile(real):
            raise ValueError('参考截图路径无效')
        with open(real, 'rb') as image_file:
            data = image_file.read(5 * 1024 * 1024 + 1)
        if len(data) > 5 * 1024 * 1024:
            raise ValueError('参考截图超过 5 MB，请缩小图片后重试')
        if data.startswith(b'\x89PNG\r\n\x1a\n'):
            mime = 'image/png'
        elif data.startswith(b'\xff\xd8\xff'):
            mime = 'image/jpeg'
        elif data.startswith(b'RIFF') and data[8:12] == b'WEBP':
            mime = 'image/webp'
        else:
            raise ValueError('参考截图格式仅支持 PNG、JPEG 或 WebP')
        encoded = base64.b64encode(data).decode('ascii')
        blocks.append({'type': 'image_url', 'image_url': {'url': f'data:{mime};base64,{encoded}'}})
    return blocks


def ai_propose(page, step, inputs, failures, confirmed=False, control=None, hint_images=None):
    """对一个步骤调用 AI，返回校验后的决策 dict。失败抛 ValueError。"""
    from apps.case_govern.case_runner.explorer import (
        _call_ai_vision, _capture_screenshot_b64, _format_observe, _parse_decision, observe_page,
    )
    observe_text = _format_observe(observe_page(page))
    shot = _capture_screenshot_b64(page)
    system = (
        '你是页面巡检的探索助手。下面是本次约定文件（页面巡检方案.md）的全文；必须遵守第 2 节缓存来源、第 4 节探索流程、第 5 节 AI 输出约束和第 6 节写入边界。\n'
        '只输出一个 JSON 对象：{"reason": "...", "actions": [一个动作], "give_up": false}。\n'
        '每个动作只能使用下表列出的字段，字段名必须完全一致；多写任何字段都视为错误，不得自造字段（如 timeout、column）。\n'
        '正确示例（click_row）：{"action": "click_row", "row": "${inputs.达人昵称}", "label": "创建订单"}\n'
        '页面进入步骤点击后，引擎会自动等待下一级菜单出现，AI 不需要输出等待动作。\n'
        '日期选择：若目标是日期框（如开始日期、结束日期），先用 click 点击该日期框打开面板，'
        '再用 pick_date（label 为日期框标签，value 为草稿给出的 YYYY-MM-DD）选择日期。'
        '若 pick_date 找不到面板，说明日期面板结构与引擎不一致，应输出 give_up 并说明在截图中看到的面板结构，不要猜测。\n'
        + ACTION_FIELDS_TEXT +

        '本步骤只允许输出且仅输出一个动作；录入值只能引用 ${inputs.X}。\n'
        '写入边界只指草稿中标注为写入边界的那一步（由引擎判断，默认不执行）。本步骤的目标若不是写入边界，即使文字含有「创建订单」等词，也是普通点击，必须去探索，不得拒绝。\n\n'
        '===== 约定文件全文 =====\n' + _contract_text()
    )
    user = (
        f'元素目标：{step["target"]}\n'
        f'控件类型（DOM 识别）：{control or "未识别，请从截图判断"}\n'
        f'动作类别参考：{CONTROL_TO_ACTION.get(control, step["action"]) if control else "按截图判断"}\n'
        f'步骤原文：{step["text"]}\n'
        f'可用 inputs（整值引用，如 "${{inputs.活动名称}}"，不得拼接文字）：'
        f'{"、".join(k for k in inputs if not k.startswith("__")) or "（无）"}\n'
        f'已尝试的方法失败原因：{"；".join(failures) or "（无）"}\n\n'
        f'—— 当前页面观察 ——\n{observe_text}\n\n'
        '请输出 JSON。'
    )
    content = [{'type': 'text', 'text': user}]
    if shot:
        content.append({'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,' + shot}})
    if hint_images:
        content.append({'type': 'text', 'text': '以下是用户提供的参考截图，仅用于理解目标界面：'})
        content.extend(_hint_image_blocks(hint_images))
    allowed_inputs = [k for k in inputs if not k.startswith('__')]
    messages = [{'role': 'system', 'content': system}, {'role': 'user', 'content': content}]

    def _check(reply):
        obj = _parse_decision(reply if isinstance(reply, str) else str(reply))
        if obj is None:
            raise ValueError('AI 输出不是合法 JSON')
        d = store.validate_ai_decision(obj, allowed_inputs=allowed_inputs, allowed_fields=ACTION_FIELDS)
        if not d['give_up'] and len(d['actions']) != 1:
            raise ValueError('AI 必须且仅输出一个动作')
        # 类别约束（8.2）：AI 的动作必须与草稿步骤同类别（如点击步骤只允许点击类动作）
        if not d['give_up']:
            want = action_category(step['action'])
            got = action_category(d['actions'][0].get('action'))
            if want and got != want:
                raise ValueError(f'动作类别不符：草稿为「{want}」类，AI 给出的「{d["actions"][0].get("action")}」属于「{got}」类')
        return d

    # 校验失败时把具体错误回填给 AI，只重试一次（需求已确认：让 AI 按要求的字段重新输出）
    reply = _call_ai_vision(messages)
    try:
        decision = _check(reply)
    except ValueError as first_err:
        messages = messages + [
            {'role': 'assistant', 'content': reply if isinstance(reply, str) else str(reply)},
            {'role': 'user', 'content': f'上一次输出不合规：{first_err}。'
                                        '请严格按约定字段表重新输出一个 JSON 对象，不要增加任何字段。'},
        ]
        reply = _call_ai_vision(messages)
        decision = _check(reply)  # 第二次仍不合规则直接失败，不再重试
    a = decision['actions'][0] if decision['actions'] else None
    if not confirmed and a and a.get('action') == 'click' and any(w in str(a.get('label', '')) for w in BOUNDARY_WORDS):
        raise ValueError('AI 试图点击写入边界（提交/保存），草稿默认不执行，已拒绝')
    return decision


# ---------- 探索会话（在一个已打开的页面上推进） ----------

NAV_WAIT_MS = 60000  # 每一步完成后等待下一步目标的上限（实测等待，60s；超过即探索失败）


def _target_visible(page, text):
    """目标是否已出现：页面可见文字，或某个输入框的 placeholder（如「请输入活动名称搜索」是输入框提示，不算可见文字）。"""
    if text and text in _body_text_safe(page):
        return True
    try:
        return page.locator(f'input[placeholder*="{text}"], textarea[placeholder*="{text}"]').count() > 0
    except Exception:  # noqa: BLE001
        return False


WAIT_CAP_MS = 60000  # 实测等待上限（60s），超过即视为探索失败


def wait_for_next_nav(page, text, timeout_ms=WAIT_CAP_MS):
    """约定：一步完成后，下一步的目标（文字或输入框 placeholder）出现才继续。
    实测等待：从点击起逐步检测，出现即停止，返回实际等待的毫秒数（可记为一个 wait 动作）；
    超过上限（默认 60s）仍未出现则抛 TimeoutError（归为 locate，探索失败）。"""
    start = time.time()
    deadline = start + timeout_ms / 1000
    while time.time() < deadline:
        if text and _target_visible(page, text):
            return int((time.time() - start) * 1000)
        page.wait_for_timeout(300)
    raise TimeoutError(f'点击后 {timeout_ms // 1000}s 内未等到下一步目标「{text}」，判定探索失败')


def _body_text_safe(page):
    from apps.case_govern.case_runner.explorer import _body_text
    return _body_text(page)


def nav_timeout_message(page, step_target, next_target, err):
    """导航等待超时的报错：写明点击了哪个元素、在等哪个菜单、当时的 URL 与页面内容片段，便于排查。"""
    snippet = ' '.join(_body_text_safe(page).split())[:120]
    return (f'点击「{step_target}」后，等待下一级菜单「{next_target}」可见超时（{NAV_WAIT_MS // 1000}s）；'
            f'当前 URL：{page.url}；页面内容片段：{snippet}')


def _display_text(text, inputs):
    """步骤原文中的占位符替换为实际值，供展示（{{ts}} 与 ${inputs.X} 等已替换为本次运行的值）。"""
    out = text.replace('{{ts}}', inputs.get('__ts__', '{{ts}}'))
    for k, v in inputs.items():
        if not k.startswith('__'):
            out = out.replace('{{' + k + '}}', str(v))
    return out


def emit(progress, step, status, source=None, detail='', method_id=None):
    """步骤事件：progress 为 None 时不输出，兼容原有只打日志的调用。"""
    if progress is None:
        return
    progress({'seq': step['seq'], 'kind': step.get('kind', 'op'), 'text': step.get('display', step['text']),
              'status': status, 'source': source, 'method_id': method_id, 'detail': detail})


MODAL_SELECTOR = '.arco-modal:visible'
_PARTIAL_PREFIXES = ('请选择', '请输入', '请填写', '选择', '输入', '填写')
_PARTIAL_SUFFIXES = ('按钮', '下拉框', '输入框', '文本框', '页签', '标签')


def target_variants(target):
    """探索时的尝试顺序：完整内容 → 去占位前缀 → 去类型后缀。用于候选尝试，不改变方法库的匹配规则。"""
    out = [target]
    t = target
    for p in _PARTIAL_PREFIXES:
        if t.startswith(p) and len(t) > len(p):
            t = t[len(p):]
            break
    if t not in out:
        out.append(t)
    for sfx in _PARTIAL_SUFFIXES:
        if t.endswith(sfx) and len(t) > len(sfx):
            t = t[: -len(sfx)]
            break
    if t not in out:
        out.append(t)
    return out


def recognize_scene(page, ai_fallback=None):
    """识别当前场景（每步操作前调用，页面发生变化时才会得到不同结果）。

    分层（已确认）：
      1. DOM：有可见弹窗 → 场景为弹窗，标题取弹窗标题文字；
      2. DOM：没有弹窗 → 场景为页面，标识取当前页面主标题（取不到则为「页面」）；
      3. DOM 无法判断（弹窗存在但取不到标题）→ 调用 ai_fallback(page) 做视觉判断。
    返回 {'kind': 'modal'|'page', 'title': 标题, 'source': 'dom'|'ai'}。
    """
    modal = page.locator(MODAL_SELECTOR)
    if modal.count():
        top = modal.last
        try:
            title = top.locator('.arco-modal-title').first.inner_text(timeout=2000).strip()
        except Exception:  # noqa: BLE001
            title = ''
        if title:
            return {'kind': 'modal', 'title': title, 'source': 'dom'}
        if ai_fallback is not None:
            return dict(ai_fallback(page), kind='modal', source='ai')
        return {'kind': 'modal', 'title': '', 'source': 'dom'}
    title = ''
    try:
        title = page.locator('.arco-breadcrumb-item:last-child, h1, h2').first.inner_text(timeout=1500).strip()
    except Exception:  # noqa: BLE001
        title = ''
    return {'kind': 'page', 'title': title or '页面', 'source': 'dom'}


def scene_changed(prev, cur):
    """场景标识不同即视为页面变化，需要重新加载控件清单。"""
    return prev is None or (prev['kind'], prev['title']) != (cur['kind'], cur['title'])


def fail_shot_text(page, marker):
    """失败时保存当前页面截图到日志目录，返回可附在报错里的路径文字（失败不影响主流程）。"""
    from page_patrol.patrol_core import _shot
    path = _shot(page, marker)
    return f'（失败截图：{path}）' if path else ''


def _control_labels(page):
    """当前页面可见的控件文字集合（按钮、菜单、表头、输入框提示等），用于判断页面是否变化。"""
    js = """() => {
      const out = new Set();
      document.querySelectorAll('button, a, [role="button"], [role="tab"], [role="menuitem"], th, input, textarea, .arco-select, .arco-menu-item').forEach(el => {
        if (!el.offsetParent) return;
        const t = (el.innerText || el.getAttribute('placeholder') || '').trim();
        if (t && t.length < 40) out.add(t);
      });
      return Array.from(out);
    }"""
    try:
        return set(page.evaluate(js) or [])
    except Exception:  # noqa: BLE001
        return set()


def page_changed(before, after):
    """页面变化（方案 B）：URL 变化，或出现新的可见控件（差集非空）。忽略原始页面文字（水印、时间等噪声）。"""
    if before.get('url') != after.get('url'):
        return True
    return bool(after.get('controls', set()) - before.get('controls', set()))


def page_snapshot(page):
    return {'url': page.url, 'controls': _control_labels(page)}


def identify_control(page, target):
    """DOM 优先识别控件类型（方案 B）：返回 'date' | 'select' | 'input' | 'button' | 'unknown'。
    判断依据：文字 / placeholder 所在元素的结构（日期框、下拉、输入框、按钮）。DOM 判不出来返回 unknown，由调用方交 AI 视觉。"""
    js = """(t) => {
      const norm = s => (s || '').replace(/\s+/g, '');
      const inputs = Array.from(document.querySelectorAll('input, textarea')).filter(e => e.offsetParent);
      const hit = inputs.find(e => norm(e.getAttribute('placeholder')).includes(norm(t)));
      if (hit) {
        const wrap = hit.closest('.arco-picker, .arco-select');
        if (wrap && wrap.classList.contains('arco-picker')) return 'date';
        if (wrap && wrap.classList.contains('arco-select')) return 'select';
        return 'input';
      }
      const btn = Array.from(document.querySelectorAll('button, [role="button"], a')).find(e => e.offsetParent && norm(e.innerText) === norm(t));
      if (btn) return 'button';
      return 'unknown';
    }"""
    try:
        return page.evaluate(js, target) or 'unknown'
    except Exception:  # noqa: BLE001
        return 'unknown'


CONTROL_TO_ACTION = {'date': 'pick_date', 'select': 'select', 'input': 'type', 'button': 'click'}


def run_session(page, steps, plan, lib, inputs, upload, marker, start_seq, confirmed, log, progress=None,
                scene_lib=None, skip_method_ids=frozenset(), hint_images=None):
    """从 start_seq 开始逐步执行：先复用候选，全部失败才 AI。

    写入边界：未确认（plan.write_confirmed 为 False）时在该步骤前停下，返回 'boundary'。
    新方法只在内存 lib 中，并记入 pending，由调用方在验证通过后保存。
    返回 (状态, 说明, pending)：状态为 'done' / 'boundary' / 'failed'。
    """
    pending = []
    state = {'scene': None}
    for step in steps:
        if step['seq'] < start_seq:
            continue
        step = dict(step, display=_display_text(step['text'], inputs))
        if is_boundary(step) and not confirmed:
            emit(progress, step, 'boundary', detail='写入边界，待确认')
            return 'boundary', f'步骤 {step["seq"]}「{step["target"]}」是写入边界，待确认', pending
        done, failures = None, []
        # 每步操作前先识别场景（DOM 优先，无法判断才 AI 视觉）
        cur = recognize_scene(page)
        if scene_changed(state.get('scene'), cur):
            state['scene'] = cur
            log(f'🔎 场景：{cur["kind"]}「{cur["title"]}」（{cur["source"]}）')
        scene_id = cur['title'] if cur['kind'] == 'modal' else store.PAGE_SCENE
        scene = store.find_scene(scene_lib, scene_id) if scene_lib is not None else None
        # 控件类型识别（8.2 方案 B，DOM 优先）：意图句式（录入/选择）的动作由控件决定，无法识别时保留解析出的提示动作
        ctl = identify_control(page, step['target'])
        intent_action = CONTROL_TO_ACTION.get(ctl) if step.get('intent') else None
        base_action = intent_action or step['action']
        for variant in target_variants(step['target']):
            # 同类别探索（8.2）：先本动作，再同类别的其他动作（如 click ↔ click_row），类别外不取
            actions_to_try = [base_action] + same_category_actions(base_action)
            cands = []
            # DOM 已识别出控件类型（intent）时：候选只取该控件类别的方法，同名的其他类别方法（如 type 对 select 控件）直接排除
            ctl_cat = action_category(intent_action) if intent_action else None
            for act in actions_to_try:
                for m in store.scene_candidates(scene, variant, act) + store.candidates(lib, variant, act):
                    if m['id'] in skip_method_ids:
                        continue  # 已知失效的候选（如上次失败步骤引用的旧方法）直接跳过
                    if ctl_cat and action_category(m.get('action')) != ctl_cat:
                        continue  # 类别与识别出的控件不一致：排除
                    if m not in cands and len(cands) < store.MAX_CANDIDATES:
                        cands.append(m)
            for m in cands:
                try:
                    # 点击类候选（8.2 方案 B）：执行前后对比页面（URL + 新出现的可见控件）。
                    # 无变化 → 该候选不适用，抛出后换同类的下一个候选；有变化 → 适用，继续后面的「等下一目标」。
                    is_click = m.get('action') in ('click', 'click_row', 'click_css')
                    before = page_snapshot(page) if is_click else None
                    exec_method(page, with_row_params(m, step), marker, inputs, upload)
                    after = page_snapshot(page) if is_click else None
                    navigation_click = step.get('kind') == 'nav' and m.get('action') in ('click', 'click_css')
                    page_unchanged = is_click and not page_changed(before, after)
                    if page_unchanged and not navigation_click:
                        from apps.case_govern.case_runner.explorer import ExploreError
                        raise ExploreError(f'点击后页面无变化（候选 {m["id"]}，动作 {m.get("action")}）')
                    store.record_result(owner_lib(m, lib, scene_lib), m['id'], True)
                    done = m
                    src = '场景' if m.get('scene_id') else '页面'
                    detail = ('导航点击已执行；页面状态未变化，步骤仍会保留并在回放时执行'
                              if page_unchanged and navigation_click else '')
                    log(f'✅ 步骤 {step["seq"]} 复用方法 {m["id"]}（尝试「{variant}」，来源{src}库，'
                        f'目标「{m.get("target")}」，动作 {m.get("action")}）')
                    emit(progress, step, 'ok', source='复用', method_id=m['id'], detail=detail)
                    break
                except Exception as e:  # noqa: BLE001
                    kind = classify(e)
                    store.record_result(owner_lib(m, lib, scene_lib), m['id'], False, kind)
                    failures.append(f'{m["id"]}({kind}): {e}')
            if done is not None:
                break
        if done is None:
            log(f'🤖 步骤 {step["seq"]} 无可用方法，调用 AI 探索')
            try:
                decision = ai_propose(page, step, inputs, failures, confirmed=confirmed,
                                      control=(ctl if ctl != 'unknown' else None), hint_images=hint_images)
            except Exception as e:  # noqa: BLE001
                emit(progress, step, 'failed', source='AI', detail=f'AI 探索未成功：{e}')
                return 'failed', f'步骤 {step["seq"]} AI 探索未成功：{e}' + fail_shot_text(page, marker), pending
            if decision['give_up']:
                emit(progress, step, 'failed', source='AI', detail=f'AI 放弃：{decision["reason"]}')
                return 'failed', f'步骤 {step["seq"]} AI 放弃：{decision["reason"]}' + fail_shot_text(page, marker), pending
            action = decision['actions'][0]
            try:
                # 点击类 AI 动作同样做页面变化判断（8.2）：无变化视为该动作无效，走修复重试
                _ai_click = action.get('action') in ('click', 'click_row', 'click_css')
                _before = page_snapshot(page) if _ai_click else None
                exec_ai_action(page, action, marker, inputs, upload)
                _after = page_snapshot(page) if _ai_click else None
                navigation_click = step.get('kind') == 'nav' and action.get('action') in ('click', 'click_css')
                nav_no_change = _ai_click and not page_changed(_before, _after)
                if nav_no_change and not navigation_click:
                    from apps.case_govern.case_runner.explorer import ExploreError
                    raise ExploreError(f'点击后页面无变化（AI 动作 {action.get("action")} label={action.get("label")}）')
            except Exception as e:  # noqa: BLE001
                # 修复重试（需求已确认）：把执行失败原因与当前页面重新交给 AI，只再探索一次
                log(f'🔁 步骤 {step["seq"]} AI 动作执行失败，回填错误后重新探索一次：{e}')
                try:
                    retry = ai_propose(page, step, inputs, failures + [f'AI动作({action.get("action")}): {e}'],
                                       confirmed=confirmed, hint_images=hint_images)
                except Exception as e2:  # noqa: BLE001
                    emit(progress, step, 'failed', source='AI', detail=f'修复重试未成功：{e2}')
                    return 'failed', f'步骤 {step["seq"]} 修复重试未成功：{e2}', pending
                if retry['give_up']:
                    emit(progress, step, 'failed', source='AI', detail=f'修复重试放弃：{retry["reason"]}')
                    return 'failed', f'步骤 {step["seq"]} 修复重试放弃：{retry["reason"]}', pending
                action = retry['actions'][0]
                try:
                    retry_click = action.get('action') in ('click', 'click_row', 'click_css')
                    retry_before = page_snapshot(page) if retry_click else None
                    exec_ai_action(page, action, marker, inputs, upload)
                    retry_after = page_snapshot(page) if retry_click else None
                    navigation_click = step.get('kind') == 'nav' and action.get('action') in ('click', 'click_css')
                    nav_no_change = retry_click and not page_changed(retry_before, retry_after)
                    if nav_no_change and not navigation_click:
                        from apps.case_govern.case_runner.explorer import ExploreError
                        raise ExploreError(f'点击后页面无变化（AI 修复动作 {action.get("action")}）')
                except Exception as e3:  # noqa: BLE001
                    emit(progress, step, 'failed', source='AI', detail=f'修复重试动作执行失败：{e3}')
                    return 'failed', f'步骤 {step["seq"]} 修复重试动作执行失败：{e3}', pending
            spec = {k: v for k, v in action.items() if k != 'action'}
            # 落点（已确认）：弹窗场景入场景库；页面场景仍入页面级库（导航与旧数据保持不变）
            if cur['kind'] == 'modal' and scene_lib is not None:
                done, is_new = store.promote_to_scene(scene_lib, scene_id, cur['title'] or scene_id,
                                                      step['target'], step['action'], spec)
            else:
                done, is_new = store.promote(lib, step['target'], step['action'], spec)
            if is_new:
                pending.append(done['id'])
            detail = '新方法，待二次验证后入库' if is_new else ''
            if navigation_click and nav_no_change:
                detail = (detail + '；' if detail else '') + '导航点击已执行；页面状态未变化，步骤仍会保留并在回放时执行'
            emit(progress, step, 'ok', source='AI', method_id=done['id'], detail=detail)
        nxt = next((x for x in steps if x['seq'] == step['seq'] + 1), None)
        waited_ms = None
        if nxt is not None and nxt.get('target'):
            try:
                # 实测等待：返回本步之后实际等待的毫秒数，随节点一并入预期 JSON
                waited_ms = wait_for_next_nav(page, nxt['target'])
            except TimeoutError:
                # 本步完成但下一步目标未出现（超过 60s）：视为探索失败，记录后由调用方按失败处理
                msg = (nav_timeout_message(page, step['target'], nxt['target'], None) if step.get('kind') == 'nav'
                       else f'步骤 {step["seq"]} 完成后，等待下一步目标「{nxt["target"]}」出现超时'
                            f'（{NAV_WAIT_MS // 1000}s）；当前 URL：{page.url}')
                emit(progress, step, 'failed', source=None, detail=msg)
                return 'failed', f'步骤 {step["seq"]} {msg}' + fail_shot_text(page, marker), pending
        plan['nodes'] = [n for n in plan['nodes'] if n['seq'] != step['seq']]
        scope_ = {'scope': 'scene', 'scene_id': done['scene_id']} if done.get('scene_id') else {'scope': 'page'}
        plan['nodes'].append({'seq': step['seq'], 'kind': step.get('kind', 'op'), 'page': step['page'],
                              'target': step['target'], 'action': step['action'], 'method_id': done['id'],
                              'params': {}, **scope_,
                              **({'waited_ms': waited_ms} if waited_ms is not None else {}),
                              **{k: step[k] for k in ('row', 'column', 'value') if k in step}})
        plan['nodes'].sort(key=lambda n: n['seq'])
    return 'done', '', pending


def owner_lib(m, lib, scene_lib):
    """方法所属的库：带 scene_id 的方法属于场景库，返回包装成 {'methods': [...]} 的场景 dict，便于 record_result 更新统计。"""
    if m.get('scene_id') and scene_lib is not None:
        sc = store.find_scene(scene_lib, m['scene_id'])
        if sc is not None:
            return {'methods': sc.get('methods', [])}
    return lib


def find_node_method(n, lib, scene_lib):
    """按节点的 scope 查找方法：scene 节点在场景库中找，page 节点在页面级库中找。"""
    if n.get('scope') == 'scene':
        sc = store.find_scene(scene_lib or {'scenes': []}, n.get('scene_id'))
        if sc is None:
            return None
        return store.find_method({'methods': sc.get('methods', [])}, n['method_id'])
    return store.find_method(lib, n['method_id'])


def replay_prefix(page, nodes, lib, inputs, upload, marker, scene_lib=None, progress=None, step_texts=None):
    """在当前 context 中按节点顺序执行（不调用 AI）；可将前缀回放结果反馈给工作台。"""
    step_texts = step_texts or {}

    def report(node, status, detail):
        if progress:
            progress({'seq': node['seq'], 'text': step_texts.get(node['seq']) or node.get('target', ''),
                      'status': status, 'source': '前缀回放', 'method_id': node.get('method_id'),
                      'detail': detail})

    for idx, n in enumerate(nodes):
        m = find_node_method(n, lib, scene_lib)
        if m is None or m['status'] != 'active':
            detail = f'方法 {n["method_id"]} 不存在或已停用'
            report(n, 'failed', detail)
            return False, n['seq'], 'locate', detail
        try:
            exec_method(page, with_row_params(m, n), marker, inputs, upload)
            store.record_result(owner_lib(m, lib, scene_lib), m['id'], True)
        except Exception as e:  # noqa: BLE001
            kind = classify(e)
            store.record_result(owner_lib(m, lib, scene_lib), m['id'], False, kind)
            report(n, 'failed', str(e))
            return False, n['seq'], kind, str(e)
        if idx + 1 < len(nodes) and nodes[idx + 1].get('target'):
            try:
                wait_for_next_nav(page, nodes[idx + 1]['target'])
            except TimeoutError:
                detail = (
                    nav_timeout_message(page, n['target'], nodes[idx + 1]['target'], None) if n.get('kind') == 'nav'
                    else f'步骤 {n["seq"]} 完成后，等待下一步目标「{nodes[idx + 1]["target"]}」出现超时')
                report(n, 'failed', detail)
                return False, n['seq'], 'locate', detail
        report(n, 'ok', '前置步骤回放成功')
    return True, None, None, None


def _boundary_confirmed(plan, spec_path):
    """写入边界是否执行：草稿默认「执行」则执行；默认「不执行」时，仅在预期 JSON 中有显式确认（内部命令）才执行。"""
    if write_boundary_default(spec_path) == '执行':
        return True
    return bool(plan.get('write_confirmed'))


def _boundary_seq(nodes):
    seqs = [n['seq'] for n in nodes if is_boundary(n)]
    return min(seqs) if seqs else None


def before_boundary(plan, seq):
    """失败发生在第 seq 步：其之前没有已执行的写入边界步骤。"""
    return not any(is_boundary(n) for n in plan['nodes'] if n['seq'] < seq)


def session_fail_seq(plan, start_seq):
    """探索会话中失败的步骤序号：会话按顺序写节点，失败步骤 = 已写入的最大序号 + 1。"""
    return max([n['seq'] for n in plan['nodes']] + [start_seq - 1]) + 1


def _drop_pending(plan, lib, pending, scene_lib=None):
    """探索未通过验证或失败：撤回本次新方法（页面级与场景级）及引用它们的节点。"""
    for mid in pending:
        lib['methods'] = [m for m in lib['methods'] if m['id'] != mid]
        if scene_lib is not None:
            for sc in scene_lib.get('scenes', []):
                sc['methods'] = [m for m in sc['methods'] if m['id'] != mid]
    plan['nodes'] = [n for n in plan['nodes'] if n['method_id'] not in pending]


def _check_refs(plan, lib, scene_lib):
    """回放前校验：每个节点的方法存在且未停用（scene 节点查场景库，page 节点查页面级库）。"""
    errs = []
    for n in plan['nodes']:
        m = find_node_method(n, lib, scene_lib)
        if m is None:
            errs.append(f'节点 {n["seq"]} 引用的方法 {n["method_id"]} 不存在')
        elif m['status'] != 'active':
            errs.append(f'节点 {n["seq"]} 引用的方法 {n["method_id"]} 已停用')
    return errs


def _save_all(lib_key, lib, scene_lib):
    """同时保存页面级方法库与场景库。"""
    store.save_library(*lib_key, lib)
    if scene_lib is not None:
        store.save_scenes(lib_key[0], scene_lib)


def _finish(status, info, pending, plan, plan_path, lib, lib_key, inputs, upload, headless, log, scene_lib=None,
            start_seq=1):
    """探索会话结束后的收尾：验证、保存、或进入写入边界待确认。"""
    if status == 'failed':
        # 只撤回失败步骤及之后的节点与其新方法；失败之前已成功的节点和方法保留（业务要求：前面成功的步骤不丢）
        fail_seq = session_fail_seq(plan, start_seq)
        # 记录失败步骤已尝试的候选（失效），续接时跳过；节点删除后仍保留这份记录
        failed_nodes = [n for n in plan['nodes'] if n['seq'] >= fail_seq]
        plan.setdefault('failed_candidates', {})
        for n in failed_nodes:
            if n.get('method_id'):
                plan['failed_candidates'].setdefault(str(n['seq']), [])
                if n['method_id'] not in plan['failed_candidates'][str(n['seq'])]:
                    plan['failed_candidates'][str(n['seq'])].append(n['method_id'])
        # 失败步骤及之后的节点无论方法是否新增都要撤回（节点引用的旧方法保留在库里）
        plan['nodes'] = [n for n in plan['nodes'] if n['seq'] < fail_seq]
        # 本次新晋升的方法：仅撤回仍被引用的失败部分；之前成功步骤的新方法保留
        kept_ids = {n['method_id'] for n in plan['nodes']}
        _drop_pending(plan, lib, [mid for mid in pending if mid not in kept_ids], scene_lib)
        plan['status'] = 'draft'
        plan['broken_seq'] = fail_seq
        plan.pop('pending_boundary', None)
        store.save_plan(plan_path, plan)
        _save_all(lib_key, lib, scene_lib)
        return 1, info

    # 二次验证：全新无痕 context，从头回放写入边界之前的节点（边界步骤不做提交两次）
    cut = _boundary_seq(plan['nodes'])
    verify_nodes = [n for n in plan['nodes'] if cut is None or n['seq'] < cut]
    with fresh_page(headless) as page:
        ok, seq, kind, msg = replay_prefix(page, verify_nodes, lib, inputs, upload, _marker(), scene_lib)
    if not ok:
        _drop_pending(plan, lib, pending, scene_lib)
        plan['nodes'] = [n for n in plan['nodes'] if n['seq'] < seq]
        plan['status'] = 'broken'
        plan['broken_seq'] = seq
        store.save_plan(plan_path, plan)
        _save_all(lib_key, lib, scene_lib)
        return 1, f'二次验证失败（步骤 {seq}，{kind}）：{msg}；本次新方法已撤回'

    _save_all(lib_key, lib, scene_lib)
    if status == 'boundary':
        plan['status'] = 'awaiting_confirm'
        plan.pop('broken_seq', None)
        plan['pending_boundary'] = info
        store.save_plan(plan_path, plan)
        log(f'⏸ {info}')
        return 2, f'{info}。按草稿默认项，写入边界未执行，探索结果已记录。'

    plan.pop('pending_boundary', None)
    store.mark_ready(plan)
    store.save_plan(plan_path, plan)
    log('✅ 二次验证通过，新方法已晋升，预期 JSON 状态 ready')
    return 0, '探索完成'


def _open_plan(plan_path, goal, spec_path, lib_key):
    """新建或续接预期 JSON：ready 状态不允许覆盖，draft / awaiting_confirm 同一目标可续接。"""
    if os.path.isfile(plan_path):
        plan = store.load_plan(plan_path)
        if plan.get('goal') != goal:
            raise ValueError(f'预期 JSON 属于其他目标：{plan.get("goal")}')
        if plan['status'] == 'ready':
            raise ValueError('预期 JSON 已是 ready，请用 op replay 回放；如需重新探索请先删除该文件')
        plan['spec'] = spec_path
        return plan
    plan = store.new_plan(goal)
    plan['spec'] = spec_path
    plan['library'] = {'module': lib_key[0], 'page': lib_key[1]}
    return plan


# ---------- 对外入口 ----------

def required_inputs_from_spec(spec_path, steps=None):
    """从约定文件和计划步骤中读取运行参数名（形如 ${inputs.X}）。"""
    with open(spec_path, encoding='utf-8') as f:
        text = f.read()
    if steps:
        text += '\n' + '\n'.join(
            item.get('text', '') if isinstance(item, dict) else str(item) for item in steps)
    return sorted(set(re.findall(r'\$\{inputs\.([^}]+)\}', text)))


# 缓存回退规则（已确认）：运行参数优先；没有参数时，从共享节点 kol_sys 取 nickname。
CACHE_FALLBACK = {'达人昵称': ('kol_sys', 'nickname')}


def resolve_from_cache(supplied):
    """对未传参的缓存型参数，从缓存读取。返回补充后的 dict（不覆盖已传参数）。"""
    from base_utils.persist_base import PersistBase
    from page_patrol.patrol_core import CACHE_DIR
    out = dict(supplied or {})
    cache = None
    for key, (cache_key, field) in CACHE_FALLBACK.items():
        if key in out and out[key] not in (None, ''):
            continue
        if cache is None:
            cache = PersistBase('kol_sys', persist_dir=CACHE_DIR)
        info = cache.get(cache_key) or {}
        if info.get(field):
            out[key] = info[field]
    return out


def missing_inputs(spec_path, supplied, steps=None):
    """草稿需要但未提供的运行参数。"""
    return [k for k in required_inputs_from_spec(spec_path, steps=steps) if k not in (supplied or {})]


def explore(goal, spec_path, plan_path, inputs=None, upload=None, headless=True, budget_minutes=0, log=print,
            progress=None, hint_images=None, confirm_boundary=None):
    """探索（第 5 节）。草稿确认即授权执行到写入边界前的步骤；写入边界按草稿默认项（不提交）处理，不再追问。"""
    inputs = resolve_from_cache(inputs)
    lib_key = library_key(goal)
    plan = _open_plan(plan_path, goal, spec_path, lib_key)
    _, steps = parse_plan_steps(spec_path, plan, allow_empty=True)
    if not steps:
        return 1, '当前计划没有可执行步骤，请先拆解用例操作步骤'
    if not plan.get('steps'):
        # 首次使用旧版 requirements 时迁移步骤到 plan；之后 requirements 不再作为步骤来源。
        plan['steps'] = [step['text'] for step in steps]
        store.save_plan(plan_path, plan)
    miss = missing_inputs(spec_path, inputs, steps=plan.get('steps'))
    if miss:
        return 1, ('缺少运行参数：' + '、'.join(miss) + '。读取顺序：先取指令中传入的参数，没有则取缓存 kol_sys.nickname（上传达人成功后写入）。'
                   '请传入，例如「探索 <草稿名> ' + miss[0] + '=xxx」')
    inputs = resolve_inputs({**spec_data(spec_path), **(inputs or {})})
    lib = store.load_library(*lib_key)
    scene_lib = store.load_scenes(lib_key[0])
    if confirm_boundary is not None and plan.get('write_confirmed'):
        plan['write_confirmed'] = False
        store.save_plan(plan_path, plan)
    start_seq = max((n['seq'] for n in plan['nodes']), default=0) + 1
    deadline = time.time() + budget_minutes * 60 if budget_minutes else None
    if deadline and time.time() > deadline:
        return 1, '超过时长上限'
    # 工作台显式传入本轮授权；None 才沿用 CLI/历史计划的持久化设置。
    confirmed = (_boundary_confirmed(plan, spec_path) if confirm_boundary is None
                 else bool(confirm_boundary))
    with fresh_page(headless) as page:
        if start_seq > 1:
            step_texts = {step['seq']: step['text'] for step in steps}
            ok, seq, kind, msg = replay_prefix(page, plan['nodes'], lib, inputs, upload, _marker(), scene_lib,
                                              progress=progress, step_texts=step_texts)
            if not ok:
                return 1, f'续接探索时前缀回放失败（节点 {seq}，{kind}）：{msg}'
        mk = _marker()
        # 续接时跳过上次失败步骤引用的旧候选（失效），由同类别探索重新找
        failed_ids = frozenset((plan.get('failed_candidates') or {}).get(str(start_seq), []))
        status, info, pending = run_session(page, steps, plan, lib, inputs, upload, mk, start_seq,
                                            confirmed, log, progress, scene_lib=scene_lib,
                                            skip_method_ids=failed_ids, hint_images=hint_images)
    return _finish(status, info, pending, plan, plan_path, lib, lib_key, inputs, upload, headless, log, scene_lib,
                   start_seq=start_seq)


def confirm_write(plan_path, revoke=False):
    """写入边界确认：写入预期 JSON，之后 op explore 续接、op replay 执行提交/保存。"""
    plan = store.load_plan(plan_path)
    plan['write_confirmed'] = not revoke
    store.save_plan(plan_path, plan)
    return plan


def replay(plan_path, inputs=None, upload=None, headless=True, budget_minutes=0, max_rounds=50, log=print,
           progress=None):
    """回放预期 JSON（不调用 AI）。写入边界按预期 JSON 中的 write_confirmed 决定是否执行（第 10 节）。"""
    plan = store.load_plan(plan_path)
    _, steps = parse_plan_steps(plan['spec'], plan, allow_empty=True)
    if not steps:
        return 1, '当前计划没有可执行步骤，请先拆解用例操作步骤'
    if not plan.get('steps'):
        plan['steps'] = [step['text'] for step in steps]
        store.save_plan(plan_path, plan)
    inputs = resolve_inputs({**spec_data(plan['spec']), **resolve_from_cache(inputs)})
    lib_key = (plan['library']['module'], plan['library']['page'])
    if len(plan['nodes']) < len(steps):
        return 1, f'预期 JSON 未完成（{len(plan["nodes"])}/{len(steps)} 步），请先执行 op explore'
    step_texts = {step['seq']: step['text'] for step in steps}
    if progress:
        for step in steps:
            progress({'seq': step['seq'], 'text': step['text'], 'status': 'pending',
                      'source': '回放', 'detail': '等待本轮回放'})
    deadline = time.time() + budget_minutes * 60 if budget_minutes else None
    last_failed = {}
    for _ in range(max_rounds):
        if deadline and time.time() > deadline:
            return 1, '超过时长上限，已停止'
        confirmed = _boundary_confirmed(plan, plan['spec'])
        lib = store.load_library(*lib_key)
        scene_lib = store.load_scenes(lib_key[0])
        errs = _check_refs(plan, lib, scene_lib)
        if errs:
            return 1, '预期 JSON 校验失败：' + '；'.join(errs)
        cut = _boundary_seq(plan['nodes'])
        run_nodes = plan['nodes'] if (cut is None or confirmed) else [n for n in plan['nodes'] if n['seq'] < cut]
        mk = _marker()
        with fresh_page(headless) as page:
            ok, seq, kind, msg = replay_prefix(page, run_nodes, lib, inputs, upload, mk, scene_lib,
                                              progress=progress, step_texts=step_texts)
        _save_all(lib_key, lib, scene_lib)
        if ok:
            if not confirmed and cut is not None:
                plan['status'] = 'awaiting_confirm'
                store.save_plan(plan_path, plan)
                if progress:
                    progress({'seq': cut, 'text': step_texts.get(cut, ''), 'status': 'boundary',
                              'source': '回放', 'detail': '写入边界尚未执行，等待用户确认'})
                return 2, f'回放到写入边界（步骤 {cut}）前已通过，按草稿默认项，提交/保存未执行。'
            store.mark_ready(plan)
            store.save_plan(plan_path, plan)
            return 0, '回放成功'

        log(f'❌ 节点 {seq} 不生效（{kind}）：{msg}')
        if kind == 'env':
            return 1, f'环境失败，停止且不删除节点：{msg}'
        if any(is_boundary(n) for n in plan['nodes'] if n['seq'] < seq):
            return 1, f'写入边界之后失败，禁止重试：{msg}'
        prev_method_id = next(n['method_id'] for n in plan['nodes'] if n['seq'] == seq)
        store.mark_broken(plan, seq)
        store.save_plan(plan_path, plan)
        store.truncate_from(plan, seq)  # 删除失败节点及后续节点，之后由探索逻辑补全
        log(f'🔁 已删除节点 {seq} 及后续节点，从步骤 {seq} 重新探索')
        with fresh_page(headless) as page:
            ok2, s2, k2, m2 = replay_prefix(page, plan['nodes'], lib, inputs, upload, _marker(), scene_lib)
            if not ok2:
                return 1, f'前缀节点回放失败（节点 {s2}），无法从删除点继续：{m2}'
            mk = _marker()
            status, info, pending = run_session(page, steps, plan, lib, inputs, upload, mk, seq, confirmed, log,
                                                progress, scene_lib=scene_lib)
        if status == 'failed':
            _drop_pending(plan, lib, pending, scene_lib)
            plan['status'] = 'broken'
            store.save_plan(plan_path, plan)
            _save_all(lib_key, lib, scene_lib)
            return 1, info
        new_id = next((n['method_id'] for n in plan['nodes'] if n['seq'] == seq), None)
        if store.same_method_again(prev_method_id, new_id, last_failed.get(seq) == new_id):
            return 1, f'修复无进展：节点 {seq} 再次得到相同方法 {new_id}'
        last_failed[seq] = new_id
        code, msg_f = _finish(status, info, pending, plan, plan_path, lib, lib_key, inputs, upload, headless, log,
                              scene_lib, start_seq=seq)
        # 修复会话已包含验证回放；此处不再整份回放，避免已确认的提交被执行两次
        if code == 0:
            return 0, '修复后回放成功'
        return code, msg_f
    return 1, '超过修复轮数上限'
