# -*- coding: utf-8 -*-
"""
Case：达人管理 → 单个上传

流程（由 AI 探索记录，逐步回放）：
  1. 点击「上传达人」
  2. 每一行依次完成「平台账号」的录入
  3. 每一行依次完成「联系方式」的录入
  4. 选择「达人所在地」为「值」
  5. 选择「达人语言」为「值」
  6. 选择「性别」为「值」
  7. 选择「受众地区」为「值」
  8. 选择「达人类型」为「值」
  9. 选择「达人标签」为「值」
  10. 选择「打折标签」为「值」
  11. 录入「选填，仅中英文/数字，最长 20 字」为「值」
  12. 录入「选填，备注信息」为「值」
  13. 点击「保存」

数据：page_patrol/examples/达人管理--上传达人--单个上传.example.json，可直接修改
（步骤里以 ${data.X} 引用）。本次生成的数据键：其他信息、备注、平台账号、联系方式、自定义标签。

命令（在 backend 目录下）：
  ./debug_task.sh page_patrol_task.py case --case 达人管理--上传达人--单个上传.py --dry-run   # 只校验计划，不开浏览器
  ./debug_task.sh page_patrol_task.py case --case 达人管理--上传达人--单个上传.py             # 执行

校验：含写入边界，回放后校验页面出现「{{user_name}}」；补充业务断言见文件末尾注释。
"""
import copy

SAVE_ENABLED = True

CASE_NAME = '达人管理--上传达人--单个上传'
JSON_PATH_IN_EXAMPLES = 'examples/达人管理--上传达人--单个上传.example.json'
TARGET = '达人管理--上传达人--单个上传'
PAGE = '上传达人'
OPERATION = '单个上传'
BOUNDARY_LABELS = ['保存']  # 写入边界步骤的文字（点击含这些文字的按钮）

# 步骤里引用的 ${inputs.X}：运行参数缺失时从共享节点读取（如前置 case 写入的达人昵称）
INPUT_NAMES = []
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
    return '{{user_name}}'


def on_success(marker, data):
    """保存步骤成功且列表 verify_row 校验通过后，写入达人昵称及类型。"""
    if not marker:
        raise ValueError('执行成功但未取得本次达人昵称，不能写入 kol_sys 缓存')
    from base_utils.persist_base import PersistBase
    from page_patrol.patrol_core import CACHE_DIR

    op_data = data['pages'][PAGE]['operations'][OPERATION]['data']
    payload = {'nickname': marker}
    creator_type = str((op_data.get('其他信息') or {}).get('达人类型') or '').upper()
    if creator_type:
        payload['达人类型'] = creator_type
    PersistBase(CACHE_NAME, persist_dir=CACHE_DIR).put(CACHE_KEY, payload)


def on_failure(error, data=None):
    """上传或完成校验失败时调用；不写入达人共享缓存。"""
    print(f'❌ 上传达人 case 失败回调：{error}')


# ── 可选的业务校验 ────────────────────────────────────────────────────
# 未捕获到写入接口（探索/验证阶段未执行提交）。需要页面级断言时在此实现，
# 并在 SAVE_ENABLED=True 后生效：
#
# def make_post_check(data, *expected):
#     def _check(page, captured=None):
#         ...
#         return True, '校验通过', payload
#     return _check
#
# 需要从接口响应里取值时定义：
# RESPONSE_WATCH = {'提交审核': '/kol/api/orders/approval/create'}
