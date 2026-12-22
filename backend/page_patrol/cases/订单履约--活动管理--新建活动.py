# -*- coding: utf-8 -*-
"""Case：订单履约 → 活动管理 → 新建活动。

每次运行以 UTC+8 当前年月（yyyyMM）构造活动名称，并把自动履约日期设为当月 1 日至月末。
保存后由模块回放器校验列表中出现同名活动记录。
"""
import copy
from datetime import datetime, timedelta, timezone

CASE_NAME = '订单履约--活动管理--新建活动'
JSON_PATH_IN_EXAMPLES = 'examples/订单履约--活动管理--新建活动.example.json'
TARGET = '订单履约--活动管理--新建活动'
PAGE = '活动管理'
OPERATION = '新建活动'
SAVE_ENABLED = True

BEIJING_TZ = timezone(timedelta(hours=8))


def build(data, **inputs):
    """基于北京时间生成活动名与当月日期，返回独立执行副本。"""
    data = copy.deepcopy(data)
    now = datetime.now(BEIJING_TZ)
    month = now.strftime('%Y%m')
    first_day = now.replace(day=1).strftime('%Y-%m-%d')
    if now.month == 12:
        next_month = now.replace(year=now.year + 1, month=1, day=1)
    else:
        next_month = now.replace(month=now.month + 1, day=1)
    month_end = (next_month - timedelta(days=1)).strftime('%Y-%m-%d')

    op = data['pages'][PAGE]['operations'][OPERATION]
    op_data = op['data']
    op_data['自动履约开始'] = first_day
    op_data['自动履约结束'] = month_end
    activity_name = f"auto_{month}_{op_data['国家']}_{op_data['产品名称']}"
    data['run'] = {
        'target': TARGET,
        'inputs': {'活动名称': activity_name},
        'filters': {},
    }
    if not SAVE_ENABLED:
        op['steps'] = [
            step for step in op['steps']
            if not (step.get('action') == 'click' and step.get('label') == '保存')
        ]
        op['verify'] = None
        op['verify_row'] = None
    return data


def on_success(marker, data):
    """活动保存并通过页面校验后调用；供测试套确认本 case 已完整结束。"""
    activity_name = data['run']['inputs']['活动名称']
    print(f'✅ 新建活动 case 成功回调：{activity_name}')


def on_failure(error, data=None):
    """活动创建或校验失败后调用；测试套收到失败状态后不会启动后续 case。"""
    print(f'❌ 新建活动 case 失败回调：{error}')
