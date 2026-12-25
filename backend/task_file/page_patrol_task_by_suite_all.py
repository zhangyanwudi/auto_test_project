# -*- coding: utf-8 -*-
"""无参数批量执行入口：按名称顺序执行页面巡检用例库中的全部测试套。"""
import importlib.util
import os
import sys
from types import SimpleNamespace

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

# 复用页面测试套读取及逐 case 执行逻辑，不再维护第二份测试套配置。
TASK_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'page_patrol_task.py')
_spec = importlib.util.spec_from_file_location('_page_patrol_task_suite_runner', TASK_PATH)
_task = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_task)

from apps.patrol import file_store  # noqa: E402


def main():
    suites = sorted(file_store.list_suites(), key=lambda item: str(item.get('name') or '').casefold())
    if not suites:
        print('没有已保存的测试套，请先在平台巡检用例库中创建并保存。')
        return 2

    print(f'开始执行全部测试套，共 {len(suites)} 套（按名称排序，无界面运行）')
    results = []
    for index, suite in enumerate(suites, 1):
        name = str(suite.get('name') or '').strip()
        print(f'\n===== 测试套 {index}/{len(suites)}：{name} =====', flush=True)
        args = SimpleNamespace(
            case='', suite=name, dry_run=False, upload='', no_window=True,
            order_type=None, order_id=None,
        )
        try:
            code = _task.cmd_case(args)
        except Exception as exc:  # noqa: BLE001 - 单套异常不能阻止后续测试套运行
            print(f'测试套「{name}」执行异常：{exc}', flush=True)
            code = 1
        results.append((name, code))

    failed = [name for name, code in results if code != 0]
    print('\n===== 全部测试套执行汇总 =====')
    for name, code in results:
        print(f'{"✅ 通过" if code == 0 else "❌ 失败"}：{name}')
    print(f'总计 {len(results)} 套，失败 {len(failed)} 套')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
