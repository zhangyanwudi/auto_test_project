# -*- coding: utf-8 -*-
"""
Case：审核后台 → 订单审核 → 审核通过

按「订单ID」筛选待审核列表，同意该订单，再到已审核列表确认「审核通过」。

订单ID 取值：
  1. 优先读取共享缓存文件 `data/page_patrol_cache/kol_sys.json` 中的 `last_order.order_id`
  2. 缓存中没有订单号时，才回退到命令行 `--order_id=XXX`

命令：
  ./debug_task.sh page_patrol_task.py --case 审核后台--订单审核--审核通过.py
  ./debug_task.sh page_patrol_task.py --case 审核后台--订单审核--审核通过.py --order_id=1215BBPJ21-26110105

流程：
  1. 进入「审核后台 → 订单审核」，点「待审核」tag，按订单ID筛选
  2. 列表第 1 行的审批状态必须为「审核中」，否则直接失败，不做任何操作
  3. 点详情（眼睛图标），向下滚动直到「同意」按钮出现，点击「同意」，等待返回列表
  4. 返回待审核列表并重新查询：仅当订单仍存在且审批状态为「审核中」时，才继续下一轮；若已是「审核通过」则停止审核
  5. 切到「已审核」tag，按订单ID筛选，该订单审批状态为「审核通过」则 case 通过

注意：本 case 会真实提交审批（点击「同意」），执行前需确认当前环境及订单。
已用无痕浏览器确认缓存订单在「待审核」列表且状态为「审核中」，点击该行「详情」会进入 `/cooperation/detail`，详情页显示「同意」按钮。探索停在点击「同意」之前，未实际审批。
"""
from base_utils.persist_base import PersistBase
from page_patrol.patrol_core import CACHE_DIR

CASE_NAME = '审核后台--订单审核--审核通过'
TARGET = '审核后台--订单审核--审核通过'
SAVE_ENABLED = True
SAVE_CONFIRMATION_MESSAGE = '此用例会点击“同意”并真实提交订单审核，请确认当前环境与目标订单。'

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
    """优先读取 kol_sys.json 的 last_order.order_id；缓存为空时才回退到命令行参数。"""
    info = PersistBase(CACHE_NAME, persist_dir=CACHE_DIR).get(CACHE_KEY_ORDER) or {}
    cached = str(info.get('order_id') or '').strip()
    if cached:
        return cached
    if order_id:
        return str(order_id).strip()
    raise ValueError('缓存 kol_sys 中没有 last_order.order_id，请先执行「订单提审」case 或传入 --order_id')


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
    """展开高级筛选，在「订单ID」所属表单项内填入订单号并查询。"""
    from apps.case_govern.case_runner import explorer as ex

    def _find_input():
        labels = page.locator('.arco-form-item-label:visible')
        for i in range(labels.count()):
            label = labels.nth(i)
            if ''.join((label.inner_text() or '').split()) != '订单ID':
                continue
            item = label.locator(
                'xpath=ancestor::*[contains(concat(" ", normalize-space(@class), " "), " arco-form-item ")][1]'
            )
            inputs = item.locator('input:visible')
            if inputs.count():
                return inputs.first
        return None

    target = _find_input()
    if target is None:
        # 「订单ID」属于高级筛选项；未展开时不要退化为页面上的第一个输入框（达人昵称）。
        expand = page.get_by_text('展开', exact=True)
        if expand.count() and expand.first.is_visible():
            ex._click_by_label(page, '展开')
            page.wait_for_timeout(500)
            target = _find_input()
    if target is None:
        raise RuntimeError('展开审核列表筛选项后仍找不到「订单ID」输入框')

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
    """在订单对应行触发「详情」图标进入详情页，再通过「同意」对话框审批。"""
    # 与列表数据保持同一张表，并按订单号重定位可见行，避免索引落到隐藏/固定列副本。
    table = page.locator('.arco-table:visible').filter(has_text=order_id).last
    rows = table.locator('tbody tr:visible')
    row = rows.filter(has_text=order_id).last
    if row.count() == 0 and rows.count() > row_index:
        row = rows.nth(row_index)
    if row.count() == 0:
        raise RuntimeError(f'订单 {order_id} 对应行不存在，未点击详情')

    # 先点击该行的「详情」图标进入详情页。用 Playwright 的真实鼠标点击，
    # 不直接 dispatch 合成事件，确保触发页面的路由/组件事件处理。
    detail_icon = row.locator('span.operate-btn svg').last
    if detail_icon.count():
        detail_icon.click(timeout=10000)
        try:
            page.wait_for_url('**/cooperation/detail**', timeout=10000)
        except Exception:  # noqa: BLE001 - 图标结构变化时按可见「详情」按钮回退
            if '/cooperation/detail' not in page.url:
                detail = row.get_by_role('button', name='详情', exact=True)
                if detail.count() == 0:
                    detail = row.get_by_text('详情', exact=True)
                if detail.count() == 0:
                    raise RuntimeError(f'订单 {order_id} 所在行找不到可点击的「详情」控件')
                detail.first.click(timeout=10000)
                page.wait_for_url('**/cooperation/detail**', timeout=20000)
    else:
        detail = row.get_by_role('button', name='详情', exact=True)
        if detail.count() == 0:
            detail = row.get_by_text('详情', exact=True)
        if detail.count() == 0:
            raise RuntimeError(f'订单 {order_id} 所在行找不到可点击的「详情」控件')
        detail.first.click(timeout=10000)
        page.wait_for_url('**/cooperation/detail**', timeout=20000)

    page.wait_for_timeout(1000)
    # 按「当前页面截图」要求，在打开同意弹窗前截取详情页，作为本次审核的上传图片。
    approval_image = page.screenshot(type='png', full_page=False, timeout=15000)
    agree = page.get_by_role('button', name='同意', exact=True)
    agree.first.wait_for(state='visible', timeout=20000)
    agree.first.scroll_into_view_if_needed(timeout=10000)
    agree.first.click(timeout=10000)

    # 弹窗中的备注和截图都完成后才点击「确定」，避免提交空内容或未完成的上传。
    modal = page.locator('.arco-modal:visible').filter(has_text='同意处理').last
    modal.wait_for(state='visible', timeout=10000)
    note = modal.get_by_placeholder('请输入同意备注（选填）')
    if note.count() == 0:
        note = modal.locator('textarea').first
    note.wait_for(state='visible', timeout=10000)
    note.fill('自动审核通过', timeout=10000)
    if note.input_value() != '自动审核通过':
        raise RuntimeError('同意处理弹窗备注录入失败')

    from apps.case_govern.case_runner.explorer import _wait_upload_complete

    file_input = modal.locator('input[type="file"]')
    if file_input.count() == 0:
        raise RuntimeError('同意处理弹窗中找不到图片上传控件')
    file_input.last.set_input_files({
        'name': f'订单审核-{order_id}.png',
        'mimeType': 'image/png',
        'buffer': approval_image,
    }, timeout=10000)
    _wait_upload_complete(page, timeout_ms=60000, stable_ms=3000)
    print('✅ 同意备注已录入，当前页面截图已确认上传完成')

    confirm = modal.get_by_role('button', name='确定', exact=True)
    confirm.wait_for(state='visible', timeout=10000)
    confirm.click(timeout=10000)
    # 同意后页面返回列表（order-audit），等待其出现
    page.wait_for_url('**/audit/order-audit**', timeout=WAIT_AFTER_APPROVE_MS * 10)
    page.wait_for_timeout(WAIT_AFTER_APPROVE_MS)


def _tracked_step(on_step, text, action):
    try:
        result = action()
    except Exception as exc:
        if on_step:
            on_step({'text': text, 'status': 'failed', 'detail': str(exc)})
        raise
    if on_step:
        on_step({'text': text, 'status': 'ok', 'detail': ''})
    return result


def run_review(page, order_id, on_step=None):
    """在已登录、已进入「订单审核」页面的 page 上执行审核流程。返回 (是否通过, 说明)。"""
    from apps.case_govern.case_runner import explorer as ex

    _tracked_step(on_step, '切换到待审核列表', lambda: ex._click_by_label(page, TAB_PENDING))
    page.wait_for_timeout(1500)
    _tracked_step(on_step, '按订单ID筛选待审核订单', lambda: _filter_order_id(page, order_id))

    for round_no in range(1, MAX_ROUNDS + 1):
        idx, info = _tracked_step(
            on_step, f'检查第 {round_no} 轮订单审批状态', lambda: _find_row(page, order_id))
        if idx is None:
            break  # 待审核列表已无该订单，进入已审核校验
        status = info['审批状态']
        if status == PASS_STATUS:
            # 有些环境审批后记录会短暂留在「待审核」列表；状态已通过时不应再点击同意，
            # 退出轮次循环并到「已审核」列表做最终确认。
            print(f'第 {round_no} 轮：订单 {order_id} 已显示「{PASS_STATUS}」，停止后续审核并校验已审核列表')
            break
        if status != APPROVING_STATUS:
            return False, f'订单 {order_id} 审批状态为「{status}」，既不是「{APPROVING_STATUS}」也不是「{PASS_STATUS}」，未执行审核'
        print(f'第 {round_no} 轮：订单 {order_id} 审核中，点击同意')
        _tracked_step(on_step, f'第 {round_no} 轮审核订单并提交同意',
                      lambda: _approve_on_detail(page, idx, order_id))
        _tracked_step(on_step, '返回待审核列表', lambda: ex._click_by_label(page, TAB_PENDING))
        page.wait_for_timeout(1500)
        _tracked_step(on_step, '重新筛选待审核订单', lambda: _filter_order_id(page, order_id))
    else:
        return False, f'超过 {MAX_ROUNDS} 轮仍在待审核列表，已中止'

    _tracked_step(on_step, '切换到已审核列表', lambda: ex._click_by_label(page, TAB_DONE))
    page.wait_for_timeout(1500)
    _tracked_step(on_step, '按订单ID筛选已审核订单', lambda: _filter_order_id(page, order_id))
    idx, info = _tracked_step(on_step, '检查最终审批状态', lambda: _find_row(page, order_id))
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
