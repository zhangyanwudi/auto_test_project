# -*- coding: utf-8 -*-
"""Case：达人管理 → 达人合作 → 订单提审。

运行数据来自 kol_sys.json：kol_sys.nickname 与 last_cooperation_activity。
此 case 会确认合作、创建订单并提交报价审核；执行前请确认当前环境及目标达人。
"""
import copy
import os
import re
from datetime import datetime, timedelta, timezone

from base_utils.persist_base import PersistBase
from page_patrol.patrol_core import CACHE_DIR

CASE_NAME = '达人管理--达人合作--订单提审'
JSON_PATH_IN_EXAMPLES = 'examples/达人管理--达人合作--订单提审.example.json'
TARGET = '达人管理--达人合作--订单提审'
PAGE = '达人合作'
OPERATION = '订单提审'
SAVE_ENABLED = True

CACHE_NAME = 'kol_sys'
CACHE_KEY = 'kol_sys'
CACHE_KEY_ACTIVITY = 'last_cooperation_activity'
CACHE_KEY_ORDER = 'last_order'
WAIT_BEFORE_BROWSER_CLOSE_SECONDS = 1
UPLOAD_FILE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'assets', '达人管理--达人合作--确认合作.png',
)
BEIJING_TZ = timezone(timedelta(hours=8))


def _load_inputs():
    cache = PersistBase(CACHE_NAME, persist_dir=CACHE_DIR)
    profile = cache.get(CACHE_KEY) or {}
    nickname = str(profile.get('nickname') or '').strip()
    activity_name = str(cache.get(CACHE_KEY_ACTIVITY) or '').strip()
    if not nickname:
        raise ValueError('缓存 kol_sys.nickname 为空，请先执行「上传达人」case')
    if not activity_name:
        raise ValueError('缓存 last_cooperation_activity 为空，请先执行「发起合作」case')
    return nickname, activity_name


def build(data, **inputs):
    """从共享缓存补入达人昵称与当前活动，并按 UTC+8 生成合作年月。"""
    data = copy.deepcopy(data)
    nickname, activity_name = _load_inputs()
    now = datetime.now(BEIJING_TZ)
    op = data['pages'][PAGE]['operations'][OPERATION]
    for row_data in op['data']['报价行']:
        row_data['合作年月'] = now.strftime('%Y-%m')
    # 提审会跳转回达人库，执行完成时页面尚未稳定；由 make_post_check 等待并查询业务状态，
    # 不在回放器中立即断言昵称文字是否已出现。
    op['verify'] = None
    data['run'] = {
        'target': TARGET,
        'inputs': {'达人昵称': nickname, '当前活动': activity_name},
        'filters': {},
    }
    return data


def expected(**kwargs):
    """返回提交后校验所需的达人昵称。"""
    return _load_inputs()[0], None


_ORDER_ID_RE = re.compile(r'[A-Z0-9]{5,}-[0-9]{6,}', re.IGNORECASE)


def _parse_order_id(candidates):
    """从表格文字、title、data-* 或剪贴板内容提取完整订单号。"""
    for value in candidates or []:
        match = _ORDER_ID_RE.search(str(value or ''))
        if match:
            return match.group(0)
    return ''


def _extract_order_id(page, cell):
    """优先扫描订单号单元格全部属性；显示被省略时使用行内复制按钮读取完整值。"""
    candidates = cell.evaluate("""el => {
      const values = [];
      for (const node of [el, ...el.querySelectorAll('*')]) {
        for (const attr of [...node.attributes]) values.push(attr.value);
        values.push(node.textContent || '');
      }
      return values;
    }""")
    order_id = _parse_order_id(candidates)
    if order_id:
        return order_id

    # 订单号列带复制图标；界面文字可能被 CSS 省略，复制按钮能提供完整订单号。
    try:
        page.context.grant_permissions(['clipboard-read', 'clipboard-write'], origin=page.url)
        copy_control = cell.locator('svg[class*="copy"], [aria-label*="复制"], [title*="复制"]').last
        if copy_control.count() == 0:
            return ''
        copy_control.click(timeout=3000)
        page.wait_for_timeout(200)
        clipboard_text = page.evaluate('async () => await navigator.clipboard.readText()')
        return _parse_order_id([clipboard_text])
    except Exception:  # noqa: BLE001 - 剪贴板权限不可用时返回未提取
        return ''


def _submitted_record(page, nickname):
    """从含达人昵称的列表行读取合作状态及完整订单号。"""
    tables = page.locator('.arco-table:visible')
    for table_index in range(tables.count()):
        table = tables.nth(table_index)
        headers = table.locator('thead th:visible').all_inner_texts()
        normalized = [''.join(str(h).replace('*', '').replace('＊', '').split()) for h in headers]
        required = ('达人', '合作状态', '订单ID')
        if any(name not in normalized for name in required):
            continue
        name_col, status_col, order_col = (normalized.index(name) for name in required)
        rows = table.locator('tbody tr:visible')
        for row_index in range(rows.count()):
            row = rows.nth(row_index)
            cells = row.locator('td')
            if cells.count() <= max(name_col, status_col, order_col):
                continue
            if nickname not in (cells.nth(name_col).inner_text() or ''):
                continue
            status = ' '.join((cells.nth(status_col).inner_text() or '').split())
            order_id = _extract_order_id(page, cells.nth(order_col))
            return status, str(order_id or '').strip()
    return '', ''


def _wait_quote_submit_completed(page, timeout_ms=60000):
    """提交报价审核后等待成功反馈或表单离开；超时不导航，避免触发丢弃修改确认。"""
    import time

    submit_button = page.locator('button:visible').filter(has_text='提交报价审核')
    deadline = time.monotonic() + timeout_ms / 1000
    success_selectors = (
        '.arco-message-success:visible, .arco-notification-success:visible, '
        '.el-message--success:visible'
    )
    while time.monotonic() < deadline:
        if submit_button.count() == 0:
            return
        notices = page.locator(success_selectors)
        for index in range(notices.count()):
            text = ' '.join((notices.nth(index).inner_text() or '').split())
            if any(word in text for word in ('提交', '提审', '审核')) and '成功' in text:
                return
        page.wait_for_timeout(500)
    raise RuntimeError(
        f'点击「提交报价审核」后 {timeout_ms}ms 内未检测到提交成功提示或表单关闭；'
        '为避免离开页面导致报价被丢弃，已停止后置查询'
    )


def _wait_cooperation_filters_ready(page, timeout_ms=30000):
    """等待达人合作筛选控件可操作，不依赖测试环境可能常驻的全局 busy 标记。"""
    # 不依赖表单标签 DOM 结构（页面存在大量隐藏 label 副本），用可见输入框判断筛选区已渲染。
    page.locator('input[placeholder*="达人昵称"]:visible').first.wait_for(
        state='visible', timeout=timeout_ms)
    # 等待 SPA 完成当前帧的组件更新。
    page.wait_for_timeout(500)


def _wait_nickname_row(page, nickname, timeout_ms=30000):
    """等待按达人昵称查询后的目标行出现，使用业务结果而非全局 spinner 判断加载完成。"""
    try:
        page.wait_for_function(
            """name => [...document.querySelectorAll('.arco-table')]
              .filter(table => table.offsetParent)
              .some(table => [...table.querySelectorAll('tbody tr')]
                .some(row => row.offsetParent && (row.innerText || '').includes(name)))""",
            arg=nickname,
            timeout=timeout_ms,
        )
    except Exception as exc:  # noqa: BLE001 - 用业务语义报告查询超时
        raise RuntimeError(f'按达人昵称「{nickname}」查询后，{timeout_ms}ms 内列表未出现目标记录：{exc}') from exc


def make_post_check(data, nickname, _expect_type=None):
    """提审后等待达人合作列表加载完成，再按达人重新查询并缓存订单号。"""
    activity_name = data['run']['inputs']['当前活动']

    def _check(page, captured=None):
        from apps.case_govern.case_runner import explorer as ex

        try:
            # 回放器记录的是按钮点击，不代表后端已接收提交；先等待成功反馈/表单关闭，
            # 否则不能导航离开未提交的报价表单。
            _wait_quote_submit_completed(page)
            # 提审成功后恢复活动并按达人重新查询。
            ex._click_by_label(page, '达人合作')
            _wait_cooperation_filters_ready(page)
            ex._select_option(page, '当前活动', activity_name)
            ex._click_by_label(page, '全部')
            ex._fill_by_label(page, '达人昵称', nickname)
            ex._click_by_label(page, '查询')
            _wait_nickname_row(page, nickname)
        except Exception as exc:  # noqa: BLE001
            return False, f'提交后恢复当前活动并按达人昵称重新查询失败：{exc}', None

        status, order_id = _submitted_record(page, nickname)
        # 这里读取的是「合作状态」列；提审成功后该列应为「已提审」。
        # 「审核中」属于审批进度，不是合作状态，不能要求同一字段同时包含两种状态。
        if '已提审' not in status:
            return False, (
                f'达人「{nickname}」提交后合作状态为「{status or "未找到记录"}」，'
                '期望包含「已提审」'
            ), None
        if not order_id:
            return False, f'达人「{nickname}」状态已提审，但未能从「订单 ID」列读取完整订单号，未写入缓存', None

        payload = {'order_id': order_id, 'status': '已提审'}
        PersistBase(CACHE_NAME, persist_dir=CACHE_DIR).put(CACHE_KEY_ORDER, payload)
        return True, f'达人「{nickname}」状态为「已提审」，订单号「{order_id}」已写入缓存 {CACHE_KEY_ORDER}', payload
    return _check


def on_success(marker, data):
    """状态校验通过并写入 last_order 后调用。"""
    info = PersistBase(CACHE_NAME, persist_dir=CACHE_DIR).get(CACHE_KEY_ORDER) or {}
    print(f'✅ 订单提审 case 成功回调：订单号「{info.get("order_id", "")}」已写入缓存')


def on_failure(error, data=None):
    """任一状态断言、表单填写或提审步骤失败后调用。"""
    print(f'❌ 订单提审 case 失败回调：{error}')
