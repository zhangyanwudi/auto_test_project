# -*- coding: utf-8 -*-
"""
页面巡检统一入口（debug_task.sh 可直接调用）

子命令：
  explore  用 AI 按文字目标探索页面，生成/更新模块 JSON（page_patrol/examples 下）
  case     执行 page_patrol/cases 下的 case 文件（只读模块 JSON，不调用 AI）

用法（在 backend 目录下）：
  # 1. AI 探索并生成模块 JSON（会打开浏览器）
  ./debug_task.sh page_patrol_task.py explore \
      --goal "达人管理--上传达人--单个上传，……" \
      --json page_patrol/examples/达人管理--上传达人--单个上传.example.json

  # 2. 执行 case（--dry-run 只检查计划，不打开浏览器）
  ./debug_task.sh page_patrol_task.py --case 达人管理--上传达人--单个上传.py --dry-run
  ./debug_task.sh page_patrol_task.py --case 达人管理--上传达人--单个上传.py
  # 执行页面巡检用例库中保存的测试套（名称需与页面一致）
  ./debug_task.sh page_patrol_task.py --suite 达人合作

录入数据写在每个 case 独立的 page_patrol/examples/<CASE_NAME>.example.json 中，case 通过 JSON_PATH_IN_EXAMPLES 指向自己的数据文件。
"""
import argparse
import os
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

import django  # noqa: E402

django.setup()

from page_patrol import patrol_core  # noqa: E402
from page_patrol.explore import explore_to_json  # noqa: E402

CASES_DIR = os.path.join(BACKEND, 'page_patrol', 'cases')


def cmd_explore(args):
    ok, out, err = explore_to_json(args.goal, args.json, on_progress=lambda t: print(t, flush=True))
    if not ok:
        print(f'❌ 探索失败：{err}')
        return 1
    print(f'✅ 已生成 JSON：{out}')
    print('请检查 JSON 后，再用 case 子命令执行。')
    return 0


def _run_data(data, dry_run, upload='', headless=False, post_check=None, response_watch=None,
              wait_before_browser_close_seconds=0):
    """校验并执行一份（已补全 run 的）JSON。返回 (退出码, 执行报告或 None)。"""
    plan, errors = patrol_core.validate(data)
    print('执行计划：')
    for line in plan:
        print('  - ' + line)
    if errors:
        print('❌ 校验失败：')
        for e in errors:
            print('  - ' + e)
        return 1, None
    print('✅ JSON 与 run 参数校验通过')
    if dry_run:
        return 0, None
    rep = patrol_core.execute(
        data, upload_path=upload, headless=headless, post_check=post_check,
        response_watch=response_watch,
        wait_before_close_seconds=wait_before_browser_close_seconds,
    )
    if rep['ok']:
        print('结果：通过 ✅')
        return 0, rep
    print(f'结果：失败 ❌（唯一标识 {rep["marker"]}）：{rep["error"]}')
    if rep.get('screenshot'):
        print(f'失败截图：{rep["screenshot"]}')
    return 1, rep


def _load_case(name):
    import importlib.util
    name = os.path.basename(name)
    if not name.endswith('.py'):
        name += '.py'
    path = os.path.join(CASES_DIR, name)
    if not os.path.isfile(path):
        return None, name
    spec = importlib.util.spec_from_file_location(f'case_{name[:-3]}', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, name


def _run_review_case(mod, dry_run=False, headless=False, order_id=None):
    """执行「审核后台--订单审核--审核通过」case：复用 core 的无痕浏览器审核流程。"""
    try:
        oid = mod.resolve_order_id(order_id)
    except ValueError as e:
        print(f'❌ {e}')
        return 1
    print(f'Case：{mod.CASE_NAME}（订单ID={oid}，无界面={headless}）')
    if dry_run:
        print('✅ dry-run：不打开浏览器')
        return 0
    code, msg = patrol_core.run_review_case(mod, headless=headless, order_id=oid)
    print(('结果：通过 ✅ ' if code == 0 else '结果：失败 ❌ ') + msg)
    return code


def _notify_case_failure(mod, error, data=None):
    """调用 case 的失败回调；失败回调异常只记录，不掩盖原始失败。"""
    callback = getattr(mod, 'on_failure', None)
    if not callable(callback):
        return
    try:
        callback(str(error), data)
        print(f'↪ Case 失败回调完成：{mod.CASE_NAME}')
    except Exception as exc:  # noqa: BLE001 - 不覆盖 case 原始失败
        print(f'⚠️ Case 失败回调本身异常：{exc}')


def run_case(name, dry_run=False, upload='', headless=False, order_type=None, chained=False, order_id=None):
    """执行一个 case 并触发完成回调；成功回调结束并返回 0 后测试套才会启动下一项。"""
    mod, name = _load_case(name)
    if mod is None:
        print(f'❌ 未找到 case 文件：{name}')
        print('可选 case：' + '、'.join(sorted(f for f in os.listdir(CASES_DIR) if f.endswith('.py'))))
        return 1
    if hasattr(mod, 'run_review'):
        return _run_review_case(mod, dry_run=dry_run, headless=headless, order_id=order_id)
    try:
        base = patrol_core.load_json(os.path.join(BACKEND, 'page_patrol', mod.JSON_PATH_IN_EXAMPLES))
        print(f'Case：{mod.CASE_NAME}（保存开关 SAVE_ENABLED={mod.SAVE_ENABLED}）')
        data = mod.build(base, order_type=order_type, chained=chained) if hasattr(mod, 'resolve_nickname') else mod.build(base)
        if callable(getattr(mod, 'upload_path', None)):
            upload = mod.upload_path(data)
        post = None
        watch = getattr(mod, 'RESPONSE_WATCH', None)
        if getattr(mod, 'SAVE_ENABLED', False) and hasattr(mod, 'make_post_check'):
            nickname, expect_type = mod.expected(order_type=order_type, chained=chained)
            post = mod.make_post_check(data, nickname, expect_type)
    except Exception as exc:  # noqa: BLE001 - 配置/准备阶段失败也通知 case
        print(f'❌ Case 准备失败：{exc}')
        _notify_case_failure(mod, exc, locals().get('data'))
        return 1

    # 用例可声明默认上传文件；显式 --upload 参数优先。
    upload = upload or getattr(mod, 'UPLOAD_FILE_PATH', '')
    wait_seconds = max(0, int(getattr(mod, 'WAIT_BEFORE_BROWSER_CLOSE_SECONDS', 0) or 0))
    code, rep = _run_data(
        data, dry_run, upload, headless, post_check=post, response_watch=watch,
        wait_before_browser_close_seconds=wait_seconds,
    )
    if code == 0 and rep and not dry_run:
        # 成功回调完成后 run_case 才返回；测试套收到返回码后才能启动下一项。
        callback = getattr(mod, 'on_success', None)
        if callable(callback):
            try:
                callback(rep['marker'], data)
                print(f'✅ Case 成功回调完成：{mod.CASE_NAME}')
            except Exception as exc:  # noqa: BLE001 - 回调失败时测试套必须停止
                print(f'❌ Case 成功回调异常：{exc}')
                _notify_case_failure(mod, exc, data)
                return 1
    elif code != 0:
        reason = (rep or {}).get('error') or '执行计划校验失败或未生成执行报告'
        _notify_case_failure(mod, reason, data)
    return code


def _all_case_files():
    """全部 case 文件；被其他 case 的 CHAIN_NEXT 指向的 case 不单独执行（由上游串联触发）。"""
    files = sorted(f for f in os.listdir(CASES_DIR) if f.endswith('.py') and not f.startswith('_'))
    chained = set()
    for f in files:
        mod, _ = _load_case(f)
        nxt = getattr(mod, 'CHAIN_NEXT', None) if mod else None
        if nxt:
            chained.add(os.path.basename(nxt))
    return [f for f in files if f not in chained]


def _resolve_suite_by_name(suite_name):
    """从页面巡检用例库保存的 suites JSON 读取测试套，并解析成受信任的 case 脚本路径。"""
    from apps.patrol import file_store

    matches = [suite for suite in file_store.list_suites() if suite.get('name') == suite_name]
    if not matches:
        raise ValueError(f'未找到测试套「{suite_name}」，请先在平台用例巡检页面创建并保存')
    if len(matches) > 1:
        raise ValueError(f'测试套名称「{suite_name}」重复，请在页面将名称改为唯一')

    suite = matches[0]
    case_files = []
    for case_key in suite.get('case_keys') or []:
        case = file_store.get_case(str(case_key))
        if case is None:
            raise ValueError(f'测试套「{suite_name}」引用的用例不存在：{case_key}')
        case_files.append(os.path.basename(case.script_path))
    return suite, case_files


def cmd_case(args):
    """执行单个 case、页面保存的测试套，或全部独立 case（不调用 AI）。"""
    if args.case and args.suite:
        print('❌ --case 和 --suite 不能同时指定')
        return 2
    if args.suite:
        try:
            suite, case_files = _resolve_suite_by_name(args.suite)
        except ValueError as e:
            print(f'❌ {e}')
            return 2
        if not case_files:
            print(f'❌ 测试套「{args.suite}」中还没有用例，请先在平台页面添加并保存')
            return 2
        stop_on_fail = bool(suite.get('stop_on_fail'))
        print(f'测试套：{args.suite}（按页面顺序执行 {len(case_files)} 个 case；'
              f'失败即停：{"是" if stop_on_fail else "否"}）')
        failed = []
        for case_file in case_files:
            print(f'\n===== {case_file} =====')
            code = run_case(case_file, dry_run=args.dry_run, upload=args.upload, headless=args.no_window,
                            order_type=args.order_type, order_id=args.order_id)
            if code != 0:
                failed.append(case_file)
                if stop_on_fail:
                    print(f'⏹ 测试套在 {case_file} 失败，按页面配置停止后续执行')
                    break
        print('\n测试套结果：' + ('全部通过 ✅' if not failed else '失败 ❌：' + '、'.join(failed)))
        return 1 if failed else 0
    if args.case:
        return run_case(args.case, dry_run=args.dry_run, upload=args.upload, headless=args.no_window,
                        order_type=args.order_type, order_id=args.order_id)
    files = _all_case_files()
    print(f'全部 case（{len(files)} 个）：' + '、'.join(files))
    failed = []
    for f in files:
        print(f'\n===== {f} =====')
        if run_case(f, dry_run=args.dry_run, upload=args.upload, headless=args.no_window,
                    order_type=args.order_type) != 0:
            failed.append(f)
    print('\n全部 case 结果：' + ('全部通过 ✅' if not failed else '失败 ❌：' + '、'.join(failed)))
    return 1 if failed else 0


def cmd_op_library(args):
    """查看某页面的方法库（不调用 AI）。"""
    from page_patrol import store
    lib = store.load_library(args.module, args.page)
    if not lib['methods']:
        print(f'页面「{args.page}」暂无方法（{store.library_path(args.module, args.page)}）')
        return 0
    for m in lib['methods']:
        st = m['stats']
        rate = st['success'] / (st['success'] + st['fail']) if st['success'] + st['fail'] else 0
        print(f"{m['id']}  [{m['status']}] {m['action']:<10} {m['target']}  "
              f"成功 {st['success']} / 失败 {st['fail']}（成功率 {rate:.0%}）  来源 {m['source']}")
    return 0


def cmd_op_prune(args):
    """人工停用某个方法（置为 disabled，不删除，不调用 AI）。"""
    from page_patrol import store
    lib = store.load_library(args.module, args.page)
    try:
        m = store.prune(lib, args.method)
    except KeyError:
        print(f'❌ 方法 {args.method} 不在页面「{args.page}」的方法库中')
        return 1
    store.save_library(args.module, args.page, lib)
    print(f'✅ 已停用 {m["id"]}（{m["target"]}），未删除，可人工改回 active')
    return 0


def _op_result(code, msg):
    """0 成功；2 需人工确认（写入边界）；其余失败。"""
    print(('✅ ' if code == 0 else ('⏸ ' if code == 2 else '❌ ')) + msg)
    return code


def _parse_inputs(text):
    import json
    try:
        obj = json.loads(text or '{}')
    except ValueError as e:
        raise SystemExit(f'--inputs 不是合法 JSON：{e}')
    if not isinstance(obj, dict):
        raise SystemExit('--inputs 必须是 JSON 对象')
    return obj


def cmd_op_explore(args):
    """探索：先复用方法库，失败才 AI（无界面，--headed 仅调试）。"""
    from page_patrol import engine
    if args.dry_run:
        from page_patrol import store
        if args.spec:
            plan = store.load_plan(args.plan) if args.plan and os.path.isfile(args.plan) else {}
            page, steps = engine.parse_plan_steps(args.spec, plan, allow_empty=True)
        else:
            page, steps = None, []
        lib = store.load_library(*engine.library_key(args.goal))
        for st in steps:
            cands = store.candidates(lib, st['target'], st['action'])
            tag = '写入边界' if engine.is_boundary(st) else ''
            print(f"  步骤 {st['seq']} [{st['action']}] {st['target']} → 候选 {[m['id'] for m in cands] or '无，需 AI'} {tag}")
        return 0
    if not args.spec:
        return _op_result(1, '探索需要 --spec（requirements 文件）')
    code, msg = engine.explore(args.goal, args.spec, args.plan, inputs=_parse_inputs(args.inputs),
                               headless=not args.headed, budget_minutes=args.budget_minutes,
                               log=lambda t: print(t, flush=True))
    return _op_result(code, msg)


def cmd_op_replay(args):
    """回放预期 JSON，不调用 AI；节点不生效才进入修复。"""
    from page_patrol import engine
    code, msg = engine.replay(args.plan, inputs=_parse_inputs(args.inputs), headless=not args.headed,
                              budget_minutes=args.budget_minutes, log=lambda t: print(t, flush=True))
    return _op_result(code, msg)


def cmd_op_confirm_write(args):
    """写入边界确认（由 AI 助手在用户确认后调用）：把确认状态写入预期 JSON，不执行任何页面操作。"""
    from page_patrol import engine
    plan = engine.confirm_write(args.plan, revoke=args.revoke)
    pending = plan.get('pending_boundary') or '（无待确认的写入边界）'
    if args.revoke:
        return _op_result(0, f'已撤销写入确认：{args.plan}')
    return _op_result(0, f'已确认写入边界：{args.plan}\n   待确认：{pending}\n'
                         f'   之后 op explore 续接探索，op replay 会真实执行提交/保存，请确认无误')


def main():
    ap = argparse.ArgumentParser(description='页面巡检任务')
    sub = ap.add_subparsers(dest='cmd')

    e = sub.add_parser('explore', help='AI 探索并生成模块 JSON')
    e.add_argument('--goal', required=True, help='目标文字，层级用 -- 分隔')
    e.add_argument('--json', required=True, help='输出模块 JSON 路径')
    e.set_defaults(func=cmd_explore)

    # 执行 case 的参数直接放在顶层：page_patrol_task.py --case X.py [--order_type koc] [--no-window]
    ap.add_argument('--case', default='', help='case 文件名，如 达人管理-达人列表-创建订单.py；不填则全部执行 case（需要配合下面参数时才会用到）')
    ap.add_argument('--suite', default='', help='平台页面保存的测试套名称（按页面配置顺序执行）')
    ap.add_argument('--dry-run', action='store_true', help='只检查计划，不打开浏览器')
    ap.add_argument('--upload', default='', help='上传文件路径（默认 runner 配置）')
    ap.add_argument('--no-window', action='store_true', help='不显示浏览器窗口运行（默认显示）')
    ap.add_argument('--order_type', default=None, choices=['koc', 'kol'], help='创建订单 case 直接执行时必填：koc 或 kol')
    ap.add_argument('--order_id', default=None, help='审核后台订单审核 case：订单ID，不传则取缓存 last_order.order_id')

    op = sub.add_parser('op', help='方法库与预期操作 JSON（AI 探索与回放修复，见 page_patrol/docs/页面巡检方案.md）')
    opsub = op.add_subparsers(dest='op_cmd', required=True)

    ox = opsub.add_parser('explore', help='探索：先复用方法库，失败才 AI（第二阶段实现）')
    ox.add_argument('--goal', required=True, help='目标，层级用 -- 分隔')
    ox.add_argument('--spec', default='', help='需求文件（page_patrol/requirements/ 下的 requirements）')
    ox.add_argument('--plan', required=True, help='预期操作 JSON 输出路径')
    ox.add_argument('--budget-minutes', type=float, default=0, help='总时长上限，0 表示不限制')
    ox.add_argument('--headed', action='store_true', help='仅调试用，AI 探索默认无界面')
    ox.add_argument('--dry-run', action='store_true', help='只输出将使用的方法与步骤，不开浏览器、不调用 AI')
    ox.add_argument('--inputs', default='{}', help='调用参数 JSON，如 \'{"合同名称": "x"}\'')
    ox.set_defaults(func=cmd_op_explore)

    orp = opsub.add_parser('replay', help='按预期 JSON 回放，不调用 AI；节点不生效才修复')
    orp.add_argument('--plan', required=True)
    orp.add_argument('--inputs', default='{}')
    orp.add_argument('--headed', action='store_true', help='仅调试用')
    orp.add_argument('--budget-minutes', type=float, default=0, help='总时长上限，0 表示不限制')
    orp.set_defaults(func=cmd_op_replay)

    ol = opsub.add_parser('library', help='查看某页面的方法库')
    ol.add_argument('--module', required=True, help='模块名，如 达人管理')
    ol.add_argument('--page', required=True, help='页面名，如 达人列表')
    ol.set_defaults(func=cmd_op_library)

    opr = opsub.add_parser('prune', help='人工停用某个方法（不删除）')
    opr.add_argument('--module', required=True)
    opr.add_argument('--page', required=True)
    opr.add_argument('--method', required=True, help='方法 ID，如 m_0007')
    opr.set_defaults(func=cmd_op_prune)

    oc = opsub.add_parser('confirm-write', help='确认写入边界（提交/保存），写入预期 JSON；由 AI 助手在用户确认后调用')
    oc.add_argument('--plan', required=True)
    oc.add_argument('--revoke', action='store_true', help='撤销确认')
    oc.set_defaults(func=cmd_op_confirm_write)

    args = ap.parse_args()
    if args.cmd:
        return args.func(args)
    if args.case or args.suite:
        return cmd_case(args)
    ap.print_help()
    return 2


if __name__ == '__main__':
    sys.exit(main())
