# -*- coding: utf-8 -*-
"""
Case：审核后台 → 订单审核

按「订单ID」筛选待审核列表，同意该订单，再到已审核列表确认「审核通过」。

订单ID 取值：
  1. 命令行传入 --order_id=XXX（优先）
  2. 否则取共享节点 kol_sys 同文件中的 last_order.order_id（创建订单 case 写入）

命令：
  ./debug_task.sh page_patrol_task.py case --case 审核后台-订单审核.py
  ./debug_task.sh page_patrol_task.py case --case 审核后台-订单审核.py --order_id=1215BBPJ21-26110105

流程：
  1. 进入「审核后台 → 订单审核」，点「待审核」tag，按订单ID筛选
  2. 列表第 1 行的审批状态必须为「审核中」，否则直接失败，不做任何操作
  3. 点详情（眼睛图标），向下滚动直到「同意」按钮出现，点击「同意」，等待返回列表
  4. 若订单仍在待审核列表，重复第 2–3 步；直到待审核列表为空
  5. 切到「已审核」tag，按订单ID筛选，该订单审批状态为「审核通过」则 case 通过

注意：本 case 会真实提交审批（点击「同意」），按项目约定需人工确认后再执行实跑。
选择器按页面文字定位，尚未在真实页面校准，首次实跑前请先人工核对。
"""
from base_utils.persist_base import PersistBase
from page_patrol.patrol_core import CACHE_DIR

CASE_NAME = '审核后台-订单审核'
TARGET = '审核后台--订单审核'

# 订单ID 来源：共享节点 kol_sys 同文件中的 last_order.order_id（由创建订单 case 写入）
CACHE_NAME = 'kol_sys'
CACHE_KEY_ORDER = 'last_order'

# 待审核与已审核 tag 文字
TAB_PENDING = '待审核'
TAB_DONE = '已审核'

APPROVING_STATUS = '审核中'        # 待审核列表中允许点「同意」的审批状态
PASS_STATUS = '审核通过'            # 已审核列表中判定通过的审批状态

MAX_ROUNDS = 20                     # 循环处理上限，防止列表异常时无限点击
WAIT_AFTER_APPROVE_MS = 3000        # 点击「同意」后等待页面返回列表的时间


def resolve_order_id(order_id=None):
    """返回本次要审核的订单ID：传参优先，否则取缓存 last_order.order_id。"""
    if order_id:
        return str(order_id).strip()
    info = PersistBase(CACHE_NAME, persist_dir=CACHE_DIR).get(CACHE_KEY_ORDER) or {}
    value = str(info.get('order_id') or '').strip()
    if not value:
        raise ValueError('缓存 kol_sys 中没有 last_order.order_id，请先执行「创建订单」case 或传入 --order_id')
    return value


def _table_data(page, order_id):
    """返回包含目标订单ID的可见表格的 (表头, 数据行)。

    页面可能同时存在多张可见表格（如空表「暂无数据」、其他区块），表头与行必须取自同一张表，
    否则列序号对不上，会把别的列（如达人昵称）当成审批状态。
    找不到包含该订单的表时返回 ([], [])（即列表中没有该订单）。
    """
    return page.evaluate(
        """(oid) => {
          const tables = [...document.querySelectorAll('.arco-table')].filter(t => t.offsetParent);
          const t = tables.filter(t => t.innerText.includes(oid)).pop();
          if (!t) return {heads: [], rows: []};
          const heads = [...t.querySelectorAll('thead th')].map(e => e.innerText.trim());
          const rows = [...t.querySelectorAll('tbody tr')].filter(e => e.offsetParent)
            .map(e => [...e.querySelectorAll('td')].map(x => x.innerText.trim()));
          return {heads, rows};
        }""",
        order_id,
    )


def _filter_order_id(page, order_id):
    """在当前 tag 下，「订单ID」筛选框填入 order_id 并点击「查询」。"""
    from apps.case_govern.case_runner import explorer as ex
    loc = page.get_by_label('订单ID', exact=True)
    if loc.count() == 0:
        loc = page.locator('xpath=//*[normalize-space(.)="订单ID" and not(*[normalize-space(.)="订单ID"])]'
                           '/following::input[1]')
    target = loc.first
    target.click(timeout=5000)
    target.fill(order_id, timeout=10000)
    ex._click_by_label(page, '查询')
    page.wait_for_timeout(2000)


def _find_row(page, order_id):
    """按订单ID在包含它的表格中定位行，返回 (行索引, 行数据字典)。找不到返回 (None, None)。"""
    data = _table_data(page, order_id)
    heads, rows = data['heads'], data['rows']
    if not heads:
        return None, None
    if '订单ID' not in heads or '审批状态' not in heads:
        raise RuntimeError(f'列表表头缺少「订单ID」或「审批状态」（实际表头：{heads}）')
    oid_col = heads.index('订单ID')
    st_col = heads.index('审批状态')
    for i, cells in enumerate(rows):
        if len(cells) > max(oid_col, st_col) and cells[oid_col] == order_id:
            return i, {'审批状态': cells[st_col]}
    return None, None


def _approve_on_detail(page, row_index, order_id):
    """点击包含 order_id 的表格中第 row_index 行的详情（眼睛图标），滚动到「同意」按钮后点击，等待返回列表。"""
    from apps.case_govern.case_runner import explorer as ex
    # 与 _table_data 保持同一张表：页面可能有多张表，不能直接取第一个 tbody tr
    table = page.locator('.arco-table:visible').filter(has_text=order_id).last
    rows = table.locator('tbody tr').filter(has=page.locator('td'))
    # 详情图标是 span.operate-btn 内的 svg。普通点击会被左侧菜单拦截，
    # 直接在 svg 上派发 click 事件才能触发跳转到 /kolOrderflow 详情页（已实测）。
    rows.nth(row_index).locator('span.operate-btn svg').last.evaluate(
        "el => el.dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true, view: window}))")
    # 详情页是路由跳转，等待 URL 与「同意」按钮出现
    page.wait_for_url('**/kolOrderflow**', timeout=20000)
    agree = page.get_by_role('button', name='同意', exact=True)
    agree.first.wait_for(state='visible', timeout=20000)
    agree.first.scroll_into_view_if_needed(timeout=10000)
    agree.first.click(timeout=10000)
    # 点「同意」后弹出「同意处理」对话框（处理意见可选），需在其中点「确定」才真正提交
    confirm = page.locator('.arco-modal:visible').filter(has_text='同意处理').get_by_role(
        'button', name='确定', exact=True)
    confirm.first.wait_for(state='visible', timeout=10000)
    confirm.first.click(timeout=10000)
    # 同意后页面返回列表（order-audit），等待其出现
    page.wait_for_url('**/audit/order-audit**', timeout=WAIT_AFTER_APPROVE_MS * 10)
    page.wait_for_timeout(WAIT_AFTER_APPROVE_MS)


def run_review(page, order_id):
    """在已登录、已进入「订单审核」页面的 page 上执行审核流程。返回 (是否通过, 说明)。"""
    from apps.case_govern.case_runner import explorer as ex

    ex._click_by_label(page, TAB_PENDING)
    page.wait_for_timeout(1500)
    _filter_order_id(page, order_id)

    for round_no in range(1, MAX_ROUNDS + 1):
        idx, info = _find_row(page, order_id)
        if idx is None:
            break  # 待审核列表已无该订单，进入已审核校验
        status = info['审批状态']
        if status != APPROVING_STATUS:
            return False, f'订单 {order_id} 审批状态为「{status}」，不是「{APPROVING_STATUS}」，未执行审核'
        print(f'第 {round_no} 轮：订单 {order_id} 审核中，点击同意')
        _approve_on_detail(page, idx, order_id)
        ex._click_by_label(page, TAB_PENDING)
        page.wait_for_timeout(1500)
        _filter_order_id(page, order_id)
    else:
        return False, f'超过 {MAX_ROUNDS} 轮仍在待审核列表，已中止'

    ex._click_by_label(page, TAB_DONE)
    page.wait_for_timeout(1500)
    _filter_order_id(page, order_id)
    idx, info = _find_row(page, order_id)
    if idx is None:
        return False, f'已审核列表中未找到订单 {order_id}'
    if info['审批状态'] != PASS_STATUS:
        return False, f'订单 {order_id} 已审核但审批状态为「{info["审批状态"]}」，不是「{PASS_STATUS}」'
    return True, f'订单 {order_id} 审核通过'


def build(data, order_id=None):
    """返回本次执行用的 JSON 副本（本 case 不回放 JSON，只补上 run 参数，供统一入口记录）。"""
    import copy
    data = copy.deepcopy(data)
    data['run'] = {'target': TARGET, 'inputs': {'订单ID': resolve_order_id(order_id)}, 'filters': {}}
    return data
