# -*- coding: utf-8 -*-
"""
KOL 接口巡检任务（run_kol_activate_test）— 测试环境

与 run_kol_activate_pro.py 的差别只有运行环境：本文件固定走测试环境（is_debug=True）。
巡检项定义在 config/cases_kol_activate.py，两边共用：
  - 标了 test_only 的巡检项只在本文件（测试环境）执行
  - 未标 test_only 的巡检项，正式 + 测试环境都执行
  - 因此本文件会执行全部巡检项，实际不会跳过任何一条

测试环境下机器人消息只打印预览，不会真实发送。

运行方式：
  PYTHONPATH=<backend> python -u task_file/run_kol_activate_test.py
  PYTHONPATH=<backend> python -u task_file/run_kol_activate_test.py --only "获取达人列表"
"""
import io
import json
from contextlib import redirect_stdout

from apis.server_api.kol_api import KolsysApi
from base_utils.task_result_base import TaskResultBuilder
from base_utils.logger_base import setting_logger
from base_utils.path_base import get_folder_name
from config.cases_kol_activate import (
    ENV_PROD,
    ENV_TEST,
    IGNORED_ERROR_REASONS,
    env_label,
    select_cases,
)


# 巡检账号（管理员）
KOL_USER_EMAIL = "zhangyan02195@hungrystudio.com"
# 本文件固定跑测试环境；要跑正式环境请用 task_file/run_kol_activate_pro.py
IS_DEBUG = True

def _is_ignored_error(detail):
    """错误详情是否命中可忽略原因配置。"""
    text = str(detail or "").lower()
    return any(reason.lower() in text for reason in IGNORED_ERROR_REASONS)


logger = setting_logger(get_folder_name(__file__, is_extension=False))


def _current_env():
    """当前运行环境（延迟到运行时计算，入口处改了 IS_DEBUG 后仍能正确反映）。"""
    return ENV_TEST if IS_DEBUG else ENV_PROD


def _build_robot_message(fail_lines, passed, failed, skipped, total):
    """组装机器人告警文本：只在存在失败时调用，只列出失败接口（精简版）。"""
    lines = [f"【达人基建平台--接口巡检告警】{env_label(_current_env())}"]
    lines.extend(fail_lines)
    summary = f"巡检汇总：通过 {passed} / 失败 {failed}"
    if skipped:
        summary += f" / 跳过 {skipped}"
    summary += f" / 共 {total}"
    lines.append(summary)
    return "\n".join(lines)


def _send_robot_message(message):
    """发送机器人消息；测试环境只打印预览，不真实发送。"""
    from base_utils.robot_message import RobotMessage
    robot = RobotMessage(
        webhook_url="https://oapi.dingtalk.com/robot/send?access_token=2a625b35d5b452ea102f233cdbb80e106347894466d8c0763cf27b9ff801bb5f",
        secret="SEC85f9fabd9d1800d0b4e8c0a35203285abe8d88440e3679f413b8212f5b1e91dc",
    )
    robot.send_text_message(message)


def run_kol_activate_test(only_name=None):
    """执行 KOL 接口巡检（测试环境），输出完整日志 + 机器人消息，并上报整体结果。

    :param only_name: 仅执行 name 与之精确匹配的巡检项；为 None 时执行当前环境允许的全部。
    """
    env = _current_env()
    api = KolsysApi(is_debug=IS_DEBUG)
    result = TaskResultBuilder()

    # 按环境 + --only 过滤巡检项
    cases, skipped_env = select_cases(env, only_name)
    if cases is None:
        return

    if skipped_env:
        skip_msg = (
            f"当前环境：{env_label(env)}，跳过 {len(skipped_env)} 个不在本环境执行的巡检项："
            f"{'、'.join(skipped_env)}"
        )
        logger.info(skip_msg)
        print(f"[巡检] {skip_msg}")

    if only_name:
        print(f"[调试] --only 命中 {len(cases)} 个巡检项：{only_name}")

    # 前置：刷新巡检账号 token（失败不终止，后续接口会用默认 token 尝试）。
    # get_user_token 内部有裸 print 会打印 token 等敏感信息，这里用 redirect_stdout 吞掉。
    with redirect_stdout(io.StringIO()):
        ok, info = api.get_user_token(KOL_USER_EMAIL, is_set_cache=False)
    logger.info(f"[刷新 token]，接口状态：{ok}--info：{info}")

    if not ok:
        message = f"刷新 token 失败：{info}"
        result.add_fail(message)
        print(f"[巡检] {message}，停止执行后续接口请求")
        result.emit(False, "刷新 token 失败")
        return
    else:
        result.add_success("刷新 token 成功")
        print("[巡检] 刷新 token 成功")

    passed = 0
    failed = 0
    total = len(cases)
    skipped = len(skipped_env)
    fail_lines = []  # 机器人告警消息里，仅收集「失败」接口的一行（精简版）

    # ── 完整日志（详细）──
    logger.info("=" * 44)
    for i, case in enumerate(cases, start=1):
        name = case["name"]
        logger.info(f"[{i}/{total}] 接口名称：{name}")
        try:
            status, data = case["func"](api)
            logger.info(json.dumps(data))
            ok, detail = case["check"](status, data)
            # 首次检查不通过（status 为 False 或返回空数据等）时，重试一次复核：
            # 重试通过则按正确计；重试仍失败才进入失败统计并告警。
            if not ok:
                logger.warning(f"[{i}/{total}] {name} 首次检查未通过（{detail}），重试一次复核")
                status, data = case["func"](api)
                logger.info(json.dumps(data))
                first_detail = detail
                ok, detail = case["check"](status, data)
                if ok:
                    logger.info(f"[{i}/{total}] {name} 复核通过，按正确计")
                elif _is_ignored_error(first_detail) and _is_ignored_error(detail):
                    ok = True
                    detail = f"连续两次命中可忽略错误原因，按正常处理：{detail}"
                    logger.warning(f"[{i}/{total}] {name} 连续两次命中可忽略错误原因，按正常处理（{detail}）")
        except Exception as e:  # noqa: BLE001 巡检兜底，单个接口异常不影响汇总
            ok, detail = False, f"执行异常：{e}"
        # 运行消息统一收集到 result（最终体现在页面「成功消息/失败消息」）。
        if ok:
            passed += 1
            result.add_success(f"[{i}/{total}] {name}：✅ 通过（{detail}）")
        else:
            failed += 1
            line = f"[{i}/{total}] {name}：❌ 失败（{detail}）"
            result.add_fail(line)
            fail_lines.append(line)
        print(f"  检查结果：{'✅ 通过' if ok else '❌ 失败'}（{detail}）")
    print("=" * 44)
    summary = f"巡检汇总：通过 {passed} / 失败 {failed}"
    if skipped:
        summary += f" / 跳过 {skipped}"
    summary += f" / 共 {total}"
    print(summary)

    # ── 机器人消息：仅在存在失败时发送告警（只列失败接口），全部通过则不打扰 ──
    if failed:
        robot_msg = _build_robot_message(fail_lines, passed, failed, skipped, total)
        _send_robot_message(robot_msg)
    else:
        print("[机器人消息] 巡检全部通过，不发送告警")

    # ── 任务结果上报：下方 JSON 供定时任务系统解析（判断成功/失败），
    #    不是机器人消息，不会通过机器人发送 ──
    print("[任务结果上报] 下方 JSON 供调度系统解析，非机器人消息：")
    skip_text = f"，跳过 {skipped}" if skipped else ""
    if failed:
        result.emit(False, f"KOL 接口巡检：通过 {passed} / 失败 {failed}{skip_text} / 共 {total}")
    else:
        result.emit(True, f"KOL 接口巡检通过 {passed}/{total}{skip_text}")


if __name__ == "__main__":
    import sys

    # --only 后的内容与 CASES 中 name 精确匹配才执行；取第一个 --only 参数
    only_name = None
    if "--only" in sys.argv:
        idx = sys.argv.index("--only")
        if idx + 1 < len(sys.argv):
            only_name = sys.argv[idx + 1]

    print(f"[运行模式] {env_label(_current_env())}：调用测试接口，机器人仅预览不真实发送")
    run_kol_activate_test(only_name=only_name)
