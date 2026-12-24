# -*- coding: utf-8 -*-
"""
KOL 接口巡检项公共定义

被以下两个任务文件共用（避免 CASES 复制两份后各自漂移）：
  - run_kol_activate_pro.py   （正式环境巡检）
  - run_kol_activate_test.py  （测试环境巡检）

每条巡检项支持的字段：
  - name:       接口名称（展示用，需唯一）
  - func:       调用函数，接收 api 实例，返回 (status, data)
  - check:      检查函数，接收 (status, data)，返回 (是否通过, 说明)
  - test_only:  可选布尔，默认 False

test_only 的含义：
  - 不写 / False → 正式环境 + 测试环境都执行
  - True         → 只在测试环境执行，正式环境自动跳过（计入「跳过」，不算失败）

例：只能在测试环境跑的接口
    {
        "name": "获取初次建联达人邮箱列表",
        "func": lambda api: api.query_kolline_daren_email_list_data(count=10),
        "check": _check_list_has_data_by_none,
        "test_only": True,          # ← 只有这一条是这样
    }
其余接口不用写这个字段。
"""
from apis.server_api.kol_api import KolEnum

ENV_TEST = "test"
ENV_PROD = "prod"

# 两次检查均失败且错误详情连续命中以下任一关键词时，按正常处理（不计失败、不告警）。
# 添加或删除关键词即可同时影响正式环境和测试环境巡检任务。
IGNORED_ERROR_REASONS = (
    "NameResolutionError",
    "Failed to resolve",
)


def env_label(env):
    """环境标识文案。"""
    return "测试环境" if env == ENV_TEST else "正式环境"


def _check_list_data_base(status, data):
    """公共校验：status 为真且 data 为非空 list 或 dict；返回 (是否通过, 说明)。"""
    if status is not True:
        return False, f"接口调用失败：{data}"
    if not isinstance(data, (list, dict)):
        return False, f"返回数据类型异常：{type(data).__name__}"
    return True, ""


def _format_data_count(data):
    """格式化数据条数说明：dict 显示字段数，list 显示条数。"""
    if isinstance(data, dict):
        return f"返回数据 {len(data)} 个字段"
    return f"返回数据 {len(data)} 条"


def _check_list_has_data(status, data):
    """检查「返回 list/dict 且有数据」：status 为真且 data 为非空 list 或 dict。"""
    ok, msg = _check_list_data_base(status, data)
    if not ok:
        return False, msg
    if not data:
        return False, "接口成功但未返回数据（空数据）"
    return True, _format_data_count(data)


def _check_list_has_data_by_none(status, data):
    """检查「返回 list/dict」：status 为真且 data 为 list 或 dict；空数据也算通过。"""
    ok, msg = _check_list_data_base(status, data)
    if not ok:
        return False, msg
    if not data:
        return True, "接口成功但未返回数据（空数据）"
    return True, _format_data_count(data)


# ── 巡检项列表 ──────────────────────────────────────────────
# check 返回 (是否通过, 说明)；func 返回 (status, data)
# 不写 test_only（或写 False）表示正式 + 测试都跑；只在测试环境跑的加 "test_only": True
_CASES = [
    {
        "name": "获取达人列表",
        "func": lambda api: api.query_kolsys_daren_list_data(count=10),
        "check": _check_list_has_data,
    },
    {
        "name": "获取订单管理列表",
        "func": lambda api: api.query_kolsys_order_list_data(count=10),
        "check": _check_list_has_data,
    },
    {
        "name": "获取合同管理列表",
        "func": lambda api: api.query_kolsys_contract_list_data(count=10),
        "check": _check_list_has_data,
    },
    {
        "name": "获取履约管理列表",
        "func": lambda api: api.query_kolsys_performances_list_data(count=10),
        "check": _check_list_has_data,
    },
    {
        "name": "获取视频管理列表",
        "func": lambda api: api.query_kolsys_video_list_data(count=10),
        "check": _check_list_has_data,
    },
    {
        "name": "获取结算明细管理列表",
        "func": lambda api: api.query_kolsys_settle_detail_list_data(count=10),
        "check": _check_list_has_data,
    },
    {
        "name": "获取收款单位管理列表",
        "func": lambda api: api.query_kolsys_payees_list_data(count=10),
        "check": _check_list_has_data,
    },
    {
        "name": "获取活动管理列表",
        "func": lambda api: api.query_kolsys_activities_list_data(count=10),
        "check": _check_list_has_data,
    },
    {
        "name": "获取创意管理列表",
        "func": lambda api: api.query_kolsys_creatives_list_data(count=10),
        "check": _check_list_has_data,
    },
    {
        "name": "获取hashtag-单关键词列表",
        "func": lambda api: api.query_kilsys_hashtag_list_data(count=10, keyword_type=KolEnum.KeyWordType.SINGLE.value),
        "check": _check_list_has_data,
    },
    {
        "name": "获取hashtag-多关键词列表",
        "func": lambda api: api.query_kilsys_hashtag_list_data(count=10,
                                                               keyword_type=KolEnum.KeyWordType.COMPOUND.value),
        "check": _check_list_has_data,
    },
    {
        "name": "获取初次建联达人邮箱列表",
        "func": lambda api: api.query_kolline_daren_email_list_data(count=10),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "获取follow_up邮箱列表",
        "func": lambda api: api.query_kolline_follow_up_email_list_data(count=10),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "建联邮件发送记录",
        "func": lambda api: api.query_email_send_record(count=10),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "获取数据分析列表数据-达人库圈选",
        "func": lambda api: api.query_data_analysis_by_daren_select(task_source=KolEnum.TaskSource.Selected.value,
                                                                    count=10),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "获取数据分析列表数据-邮件直发",
        "func": lambda api: api.query_data_analysis_by_daren_select(task_source=KolEnum.TaskSource.Direct.value,
                                                                    count=10),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "获取订单审核列表-我发起",
        "func": lambda api: api.query_order_reviews_list_data_by_me(count=10),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "获取订单审核列表-待审核",
        "func": lambda api: api.query_order_reviews_list_data_by_pending(count=10),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "获取订单审核列表-已审核",
        "func": lambda api: api.query_order_reviews_list_data_by_dones(count=10),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "获取视频审核列表-审核池",
        "func": lambda api: api.query_video_reviews_list_data(count=10, tab_type=KolEnum.VideoTab.PENDING.value),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "获取视频审核列表-待审核",
        "func": lambda api: api.query_video_reviews_list_data(count=10, tab_type=KolEnum.VideoTab.CONFIRMIGN.value),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "获取视频审核列表-已完成",
        "func": lambda api: api.query_video_reviews_list_data(count=10, tab_type=KolEnum.VideoTab.COMPLETED.value),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "获取结算明细审核列表-待审核",
        "func": lambda api: api.query_settle_detail_list_data(count=10, tab_type=KolEnum.SettleTab.PENDING.value),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "获取结算明细审核列表-已审核",
        "func": lambda api: api.query_settle_detail_list_data(count=10, tab_type=KolEnum.SettleTab.COMPLETED.value),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "投流管理--获取项目管理列表数据",
        "func": lambda api: api.get_projects_list_data(count=10),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--获取批次管理列表数据",
        "func": lambda api: api.get_batch_list_data(count=10),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--获取实验管理列表数据",
        "func": lambda api: api.get_experimen_list_data(count=10),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--添加广告获取视频列表",
        "func": lambda api: api.get_create_ad_video_list_data(count=10),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "投流管理--查看项目详情",
        "func": lambda api: api.business_get_projects_detail(),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--查看批次详情",
        "func": lambda api: api.business_get_batch_detail(),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--查看实验详情",
        "func": lambda api: api.business_get_experimen_detail(),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--获取配置--国家",
        "func": lambda api: api.get_adplatform_api_configs_list_data(type='country'),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--获取配置--媒体平台",
        "func": lambda api: api.get_adplatform_api_configs_list_data(type='media_platform'),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--获取配置--实验级别",
        "func": lambda api: api.get_adplatform_api_configs_list_data(type='experiment_level'),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--获取配置--投放状态",
        "func": lambda api: api.get_adplatform_api_configs_list_data(type='delivery_status'),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--获取配置--实验分类",
        "func": lambda api: api.get_adplatform_api_configs_list_data(type='experiment_category'),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--获取配置--产品",
        "func": lambda api: api.get_adplatform_api_configs_list_data(type='product'),
        "check": _check_list_has_data,
    },
    {
        "name": "数据管理--数据维护--拓展补数",
        "func": lambda api: api.get_expand_backfill_list_data(),
        "check": _check_list_has_data,
    },
    {
        "name": "数据管理--数据维护--数据修复",
        "func": lambda api: api.get_data_repair_list_data(),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "社媒管理--视频管理--UGC视频",
        "func": lambda api: api.get_media_video_list_data(material_types=['UGC']),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "社媒管理--视频管理--矩阵号、官号视频",
        "func": lambda api: api.get_media_video_list_data(material_types=["MATRIX", "OFFICIAL"]),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "达人合作--获取达人合作-活动信息",
        "func": lambda api: api.get_cooperation_activity_options(),
        "check": _check_list_has_data,
    },
    {
        "name": "达人合作--获取达人合作列表",
        "func": lambda api: api.business_get_cooperation_list_data(),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "达人合作--获取达人合作详情",
        "func": lambda api: api.business_get_cooperation_detail(),
        "check": _check_list_has_data_by_none,
    },
    {
        "name": "投流管理--投放监测--YTB-广告账户",
        "func": lambda api: api.get_adplatform_launch(ad_platforml_level=KolEnum.AdPlatformLevel.ACCOUNTS.value,
                                                      media_platform=KolEnum.AdPlatformMedia.YouTuBe.value),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--投放监测--YTB-广告系列",
        "func": lambda api: api.get_adplatform_launch(ad_platforml_level=KolEnum.AdPlatformLevel.CAMPAIGNS.value,
                                                      media_platform=KolEnum.AdPlatformMedia.YouTuBe.value),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--投放监测--YTB-广告组",
        "func": lambda api: api.get_adplatform_launch(ad_platforml_level=KolEnum.AdPlatformLevel.ADGROUPS.value,
                                                      media_platform=KolEnum.AdPlatformMedia.YouTuBe.value),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--投放监测--YTB-广告",
        "func": lambda api: api.get_adplatform_launch(ad_platforml_level=KolEnum.AdPlatformLevel.ADGROUPS.value,
                                                      media_platform=KolEnum.AdPlatformMedia.YouTuBe.value),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--投放监测--TT-广告账户",
        "func": lambda api: api.get_adplatform_launch(ad_platforml_level=KolEnum.AdPlatformLevel.ACCOUNTS.value,
                                                      media_platform=KolEnum.AdPlatformMedia.TikTok.value),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--投放监测--TT-广告系列",
        "func": lambda api: api.get_adplatform_launch(ad_platforml_level=KolEnum.AdPlatformLevel.CAMPAIGNS.value,
                                                      media_platform=KolEnum.AdPlatformMedia.TikTok.value),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--投放监测--TT-广告组",
        "func": lambda api: api.get_adplatform_launch(ad_platforml_level=KolEnum.AdPlatformLevel.ADGROUPS.value,
                                                      media_platform=KolEnum.AdPlatformMedia.TikTok.value),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--投放监测--TT-广告",
        "func": lambda api: api.get_adplatform_launch(ad_platforml_level=KolEnum.AdPlatformLevel.ADGROUPS.value,
                                                      media_platform=KolEnum.AdPlatformMedia.TikTok.value),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--投放监测--IG-广告账户",
        "func": lambda api: api.get_adplatform_launch(ad_platforml_level=KolEnum.AdPlatformLevel.ACCOUNTS.value,
                                                      media_platform=KolEnum.AdPlatformMedia.IG.value),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--投放监测--IG-广告系列",
        "func": lambda api: api.get_adplatform_launch(ad_platforml_level=KolEnum.AdPlatformLevel.CAMPAIGNS.value,
                                                      media_platform=KolEnum.AdPlatformMedia.IG.value),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--投放监测--IG-广告组",
        "func": lambda api: api.get_adplatform_launch(ad_platforml_level=KolEnum.AdPlatformLevel.ADGROUPS.value,
                                                      media_platform=KolEnum.AdPlatformMedia.IG.value),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--投放监测--IG-广告",
        "func": lambda api: api.get_adplatform_launch(ad_platforml_level=KolEnum.AdPlatformLevel.ADGROUPS.value,
                                                      media_platform=KolEnum.AdPlatformMedia.IG.value),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--投放监测--VK-广告账户",
        "func": lambda api: api.get_adplatform_launch(ad_platforml_level=KolEnum.AdPlatformLevel.ACCOUNTS.value,
                                                      media_platform=KolEnum.AdPlatformMedia.VkVideo.value),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--投放监测--VK-广告系列",
        "func": lambda api: api.get_adplatform_launch(ad_platforml_level=KolEnum.AdPlatformLevel.CAMPAIGNS.value,
                                                      media_platform=KolEnum.AdPlatformMedia.VkVideo.value),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--投放监测--VK-广告组",
        "func": lambda api: api.get_adplatform_launch(ad_platforml_level=KolEnum.AdPlatformLevel.ADGROUPS.value,
                                                      media_platform=KolEnum.AdPlatformMedia.VkVideo.value),
        "check": _check_list_has_data,
    },
    {
        "name": "投流管理--投放监测--VK-广告",
        "func": lambda api: api.get_adplatform_launch(ad_platforml_level=KolEnum.AdPlatformLevel.ADGROUPS.value,
                                                      media_platform=KolEnum.AdPlatformMedia.VkVideo.value),
        "check": _check_list_has_data,
    },
]


def _build_cases(raw_cases):
    """构建期一致性校验，并把 test_only 规范化成真正的布尔值。"""
    all_names = [c["name"] for c in raw_cases]

    # 名字重复会让 --only 命中多条、跳过统计也会重复，构建期直接报错暴露出来。
    dup = sorted({n for n in all_names if all_names.count(n) > 1})
    if dup:
        raise ValueError(f"CASES 中存在重复的巡检项 name：{dup}")

    for case in raw_cases:
        test_only = case.get("test_only", False)
        # 只接受布尔：写成字符串 "True"/"False" 时在 Python 里恒为真，容易误判，直接拦掉。
        if not isinstance(test_only, bool):
            raise ValueError(
                f"巡检项「{case['name']}」的 test_only 必须是 True/False，当前为：{test_only!r}"
            )
        case["test_only"] = test_only
    return raw_cases


CASES = _build_cases(_CASES)


def is_case_runnable(case, env):
    """该巡检项在当前环境是否可以执行：test_only 的只在测试环境跑，其余两个环境都跑。"""
    return env == ENV_TEST or not case["test_only"]


def select_cases(env, only_name=None):
    """按环境与 --only 过滤巡检项。

    :param env: 当前环境（ENV_PROD / ENV_TEST）
    :param only_name: 仅执行 name 与之精确匹配的巡检项；为 None 时执行当前环境允许的全部
    :return: (cases, skipped_env)；cases 为 None 表示 --only 未命中（由调用方提示并退出）
    """
    cases, skipped_env = [], []
    for case in CASES:
        if is_case_runnable(case, env):
            cases.append(case)
        else:
            skipped_env.append(case["name"])

    if only_name is None:
        return cases, skipped_env

    hit = [c for c in cases if c["name"] == only_name]
    if hit:
        return hit, skipped_env
    # 未命中：区分「环境不允许」和「名字根本不存在」，提示要说得清
    if only_name in skipped_env:
        print(f"[调试] 巡检项「{only_name}」标记了 test_only，只在测试环境执行，当前{env_label(env)}已跳过")
    else:
        print(f"[调试] 未找到与 --only 匹配的巡检项：{only_name}")
        print(f"[调试] 可选 name：{', '.join(c['name'] for c in cases)}")
    return None, skipped_env
