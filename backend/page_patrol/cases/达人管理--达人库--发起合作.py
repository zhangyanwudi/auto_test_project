# -*- coding: utf-8 -*-
"""Case：达人管理 → 达人库 → 发起合作。

达人昵称读取共享缓存 kol_sys.nickname；建联图片默认使用用户提供的当前页面截图。
「确定」为业务写入边界，由 SAVE_ENABLED 配置是否执行。仅当跳转至达人合作列表并确认本次达人记录后，才持久化活动名称。
最后一个页面操作完成后，默认保持浏览器打开 5 秒供人工确认，可修改 WAIT_BEFORE_BROWSER_CLOSE_SECONDS 配置。
"""
import copy
import os

from base_utils.persist_base import PersistBase
from page_patrol.patrol_core import CACHE_DIR

CASE_NAME = '达人管理--达人库--发起合作'
JSON_PATH_IN_EXAMPLES = 'examples/达人管理--达人库--发起合作.example.json'
TARGET = '达人管理--达人库--发起合作'
PAGE = '达人库'
OPERATION = '发起合作'

# 「确定」会创建合作记录，默认不执行写入边界。
SAVE_ENABLED = True
BOUNDARY_LABELS = ['确定']

# 回放器的 upload 动作使用该文件；执行时无需额外传 --upload。
UPLOAD_FILE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'assets', '达人管理--达人库--发起合作.png',
)
# 最后一个页面操作完成后，浏览器保持打开 N 秒供人工确认。
WAIT_BEFORE_BROWSER_CLOSE_SECONDS = 1
TOKEN_RETRY_INTERVAL_MS = 3000
MAX_TOKEN_RETRIES = 2
POST_CREATE_VERIFY_TIMEOUT_MS = 60000

CACHE_NAME = 'kol_sys'
CACHE_KEY = 'kol_sys'
CACHE_KEY_ACTIVITY = 'last_cooperation_activity'


def _resolve_nickname():
    """读取共享达人缓存 kol_sys.nickname，不使用其他缓存节点兜底。"""
    info = PersistBase(CACHE_NAME, persist_dir=CACHE_DIR).get(CACHE_KEY) or {}
    nickname = str(info.get('nickname') or '').strip()
    if not nickname:
        raise ValueError('缓存 kol_sys 中没有达人昵称，请先执行「上传达人」case')
    return nickname


def build(data, **inputs):
    """补充缓存昵称运行参数，并按保存开关处理「确定」写入边界。"""
    data = copy.deepcopy(data)
    nickname = str(inputs.get('达人昵称') or '').strip() or _resolve_nickname()
    data['run'] = {'target': TARGET, 'inputs': {'达人昵称': nickname}, 'filters': {}}
    op = data['pages'][PAGE]['operations'][OPERATION]
    # 最终达人行可能在页面异步加载后才出现，交给 make_post_check 使用显式等待校验，
    # 不使用 explorer 默认仅等待 800ms 的通用 verify。
    op['verify'] = None
    if not SAVE_ENABLED:
        op['steps'] = [
            step for step in op['steps']
            if not (step.get('action') == 'click' and step.get('label') in BOUNDARY_LABELS)
        ]
        op['verify_row'] = None
    return data


def _activity_name_from_page(page, product_name):
    """从跳转后的「当前活动」选择框读取活动名称，仅保留首个「·」之前的部分。"""
    label = page.get_by_text('当前活动', exact=True).first
    try:
        # 优先从「当前活动」标签所在控件读取，兼容该页仅显示活动名、不再显示国家和产品的情况。
        text = label.evaluate("""el => {
          let node = el;
          for (let i = 0; i < 6 && node; i++, node = node.parentElement) {
            const value = node.querySelector('.arco-select-view-value, .arco-select-view-single');
            if (value && value.innerText.trim()) return value.innerText.trim();
          }
          return '';
        }""")
    except Exception:  # noqa: BLE001
        text = ''
    text = ' '.join(str(text or '').split())
    if text:
        return text.split('·', 1)[0].strip()

    # 兼容活动选择控件与标签没有共同父节点的页面结构。
    values = page.locator('.arco-select-view-value, .arco-select-view-single').all_inner_texts()
    for value in values:
        candidate = ' '.join(str(value or '').split())
        if product_name in candidate and '·' in candidate:
            return candidate.split('·', 1)[0].strip()
    return ''


def expected(**kwargs):
    """返回 post-check 所需的达人昵称及占位期望值。"""
    return _resolve_nickname(), None


def _has_token_notice(page):
    """识别确认操作后的 token/鉴权提示。"""
    try:
        text = page.locator('body').inner_text(timeout=2000).lower()
    except Exception:  # noqa: BLE001
        return False
    return any(word in text for word in (
        'token', '令牌', '鉴权失败', '认证失败', '未授权', '登录失效', '会话过期',
    ))


def _wait_confirm_result(page, timeout_ms=12000):
    """等待确认弹窗关闭或出现 token 提示。"""
    import time
    deadline = time.monotonic() + timeout_ms / 1000
    modal = page.locator('.arco-modal:visible')
    while time.monotonic() < deadline:
        if modal.count() == 0:
            return 'closed'
        if _has_token_notice(page):
            return 'token'
        page.wait_for_timeout(250)
    return 'open'


def _click_modal_confirm(page):
    """仅点击当前可见弹窗内的确认按钮。"""
    buttons = page.locator('.arco-modal:visible button:has-text("确定")')
    if buttons.count() == 0:
        raise RuntimeError('当前可见弹窗中找不到「确定」按钮')
    buttons.last.click(force=True, timeout=10000)


def make_post_check(data, nickname, _expect_type=None):
    """确认已跳转到达人合作页且本次达人行可见后，再将活动名写入缓存。"""
    op_data = data['pages'][PAGE]['operations'][OPERATION]['data']
    product_name = str(op_data.get('活动') or '').strip()

    def _check(page, captured=None):
        # 等待首次点击结果；如弹出 token/鉴权提示，间隔后在弹窗内重试「确定」，最多重试指定次数。
        state = 'open'
        for retry in range(MAX_TOKEN_RETRIES + 1):
            state = _wait_confirm_result(page)
            if state == 'closed':
                break
            if state != 'token':
                return False, '点击弹窗「确定」后弹窗仍未关闭，且未发现 token 提示，不自动重复提交', None
            if retry >= MAX_TOKEN_RETRIES:
                return False, f'检测到 token/鉴权提示，已间隔重试 {MAX_TOKEN_RETRIES} 次，弹窗仍未关闭', None

            print(f'⚠️ 检测到 token/鉴权提示，等待 {TOKEN_RETRY_INTERVAL_MS}ms 后重试弹窗「确定」（{retry + 1}/{MAX_TOKEN_RETRIES}）')
            page.wait_for_timeout(TOKEN_RETRY_INTERVAL_MS)
            if page.locator('.arco-modal:visible').count() == 0:
                state = 'closed'
                break
            try:
                _click_modal_confirm(page)
            except Exception as exc:  # noqa: BLE001
                return False, f'token 提示后重试点击弹窗「确定」失败：{exc}', None

        if state != 'closed':
            return False, '发起合作弹窗没有关闭，未确认操作成功', None
        import time
        deadline = time.monotonic() + POST_CREATE_VERIFY_TIMEOUT_MS / 1000
        try:
            for locator in (
                page.get_by_text('当前活动', exact=True).first,
                page.get_by_text(nickname, exact=True).first,
            ):
                remaining_ms = max(1, int((deadline - time.monotonic()) * 1000))
                locator.wait_for(state='visible', timeout=remaining_ms)
        except Exception as exc:  # noqa: BLE001 - 列表加载较慢时最多等待 60 秒
            return False, (
                f'弹窗关闭后等待达人合作页面和达人「{nickname}」记录加载超时'
                f'（{POST_CREATE_VERIFY_TIMEOUT_MS}ms）：{exc}'
            ), None

        activity_name = _activity_name_from_page(page, product_name)
        if not activity_name:
            return False, f'跳转成功，但无法从「当前活动」读取包含「{product_name}」的活动名称，未写入缓存', None

        # 仅在跳转与达人行校验通过后落盘；值仅为分隔符「·」之前的活动名称。
        PersistBase(CACHE_NAME, persist_dir=CACHE_DIR).put(CACHE_KEY_ACTIVITY, activity_name)
        payload = {'activity_name': activity_name}
        return True, f'达人合作页面校验通过，活动名称「{activity_name}」已写入缓存 {CACHE_KEY_ACTIVITY}', payload

    return _check


def on_success(marker, data):
    """页面后置校验与活动缓存写入均完成后调用，run_case 随后才允许测试套继续。"""
    activity_name = PersistBase(CACHE_NAME, persist_dir=CACHE_DIR).get(CACHE_KEY_ACTIVITY)
    print(f'✅ 发起合作 case 成功回调：活动名称缓存为「{activity_name}」')


def on_failure(error, data=None):
    """页面跳转、记录校验或缓存保存失败时调用，不覆盖原有缓存值。"""
    print(f'❌ 发起合作 case 失败回调：{error}')
