# -*- coding: utf-8 -*-
"""页面 AI 巡检工作台接口。

约定与项目其它模块一致：JSON 返回 {'code': 0, 'message': 'success', 'data': ...}，
需要登录的接口统一加 @require_valid_token，时间字段出参走 format_datetime_utc8。
"""
import json
import logging
import os
import re
from urllib.parse import quote

from django.http import FileResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from apis.case_govern.views import _current_user_name
from apps.patrol import projects, services
from apps.patrol.models import (ZPatrolCase, ZPatrolRun, ZPatrolSession,
                                ZPatrolSuite, ZPatrolSuiteItem)
from apps.users.decorators import require_valid_token
from base_utils.time_base import format_datetime_utc8

logger = logging.getLogger('apis.patrol')

# 用例名称：模块--页面--操作（与 page_patrol.assistant.check_name 一致）
CASE_NAME_RE = re.compile(r'^[^\s\-]+(?:--[^\s\-]+){2}$')


def _body(request):
    try:
        data = json.loads(request.body or b'{}')
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _ok(data=None, message='success'):
    return JsonResponse({'code': 0, 'message': message, 'data': data})


def _err(message, status=400):
    return JsonResponse({'code': status, 'message': message}, status=status)


def _dt(value):
    return format_datetime_utc8(value) if value else ''


def _save_hint_image(data_url):
    """用户粘贴/上传的截图（data URL）落盘到日志目录，供 AI 提问时附带。"""
    if not data_url:
        return None
    import base64
    import time as _time
    from base_utils.logger_base import _log_dir
    raw = data_url.split(',', 1)[1] if ',' in data_url else data_url
    try:
        data = base64.b64decode(raw)
    except Exception:  # noqa: BLE001
        return None
    path = os.path.join(_log_dir, f'patrol_hint_{int(_time.time() * 1000)}.png')
    with open(path, 'wb') as f:
        f.write(data)
    return path


def _save_hint_images(items):
    """用户粘贴/上传的截图（data URL，可多张）落盘到日志目录，供 AI 提问时附带。返回路径列表。"""
    if isinstance(items, str):
        items = [items]
    out = []
    for data_url in items or []:
        if not data_url:
            continue
        path = _save_hint_image(data_url)
        if path:
            out.append(path)
    return out


def _failure_shot(error):
    """从会话失败信息里取截图路径（仅日志目录内的文件），用于切换会话后仍能看到失败现场。"""
    from base_utils.logger_base import _log_dir
    m = re.search(r'失败截图[:：]\s*([^）)\s]+\.png)', error or '')
    if not m:
        return ''
    real = os.path.realpath(m.group(1))
    return real if os.path.isfile(real) and real.startswith(os.path.realpath(_log_dir) + os.sep) else ''


def _preview_steps(plan_path):
    """预期 JSON 的步骤预览：修复会话进入工作台时先展示用例内容。"""
    if not plan_path or not os.path.isfile(plan_path):
        return []
    try:
        with open(plan_path, encoding='utf-8') as f:
            plan = json.load(f)
    except (OSError, ValueError):
        return []
    verbs = {'click': '点击', 'click_row': '点击行内', 'click_css': '点击', 'type': '录入',
             'select': '选择', 'upload': '上传', 'wait': '等待', 'recognize': '识别',
             'pick_date': '选择日期', 'scroll': '滚动', 'press': '按键',
             'table_select': '选择', 'table_type': '录入', 'table_upload': '上传',
             'hover': '悬停', 'click_force': '点击', 'click_role': '点击',
             'type_following': '录入', 'click_dispatch': '点击', 'assert_row': '校验',
             'while_row': '循环处理'}
    out = []
    for n in sorted(plan.get('nodes') or [], key=lambda x: x.get('seq', 0)):
        target = n.get('target') or f'节点 {n.get("seq")}'
        verb = verbs.get(n.get('action') or '', n.get('action') or '')
        out.append({'seq': n.get('seq'), 'text': f'{verb}「{target}」' if verb else target,
                    'status': 'pending'})
    return out


def _session_events(s):
    """会话最近一次任务的事件（后端重启后仍可回看）。只返回最近 200 条。"""
    try:
        items = json.loads(s.events or '[]')
    except ValueError:
        return []
    return items[-200:] if isinstance(items, list) else []


def session_json(s):
    shot = _failure_shot(s.error)
    return {
        'id': s.id, 'name': s.name, 'case_name': s.case_name,
        'project': s.project, 'env_key': s.env_key, 'account': s.account,
        'data_prefix': s.data_prefix, 'description': s.description,
        'case_id': s.case_id,
        'status': s.status, 'verify_ok': s.verify_ok, 'error': s.error,
        'failure_shot': shot,
        'events': _session_events(s),
        'chat': services.load_chat(s),
        'job_id': s.job_id,
        'preview_steps': _preview_steps(s.plan_path),
        'create_time': _dt(s.create_time), 'update_time': _dt(s.update_time),
    }


def case_json(c):
    return {
        'id': c.id, 'name': c.name, 'module': c.module, 'page': c.page,
        'type': 'formal',
        'plan_version': c.plan_version, 'step_count': c.step_count,
        'runner': c.runner, 'has_plan': bool(c.plan_path),
        'status': c.status, 'last_status': c.last_status,
        'last_run_at': _dt(c.last_run_at), 'last_duration_ms': c.last_duration_ms,
        'repair_count': c.repair_count, 'last_repair_at': _dt(c.last_repair_at),
        'create_time': _dt(c.create_time),
    }


def _temp_cases(qs=None):
    """临时用例：探索过、还没生成正式用例的会话（case_id=0 且有用例名）。

    同名多条只取最新一条，避免下拉里出现重复名称。
    """
    rows = ZPatrolSession.objects.filter(case_id=0).exclude(case_name='')
    seen, out = set(), []
    for s in rows.order_by('-id')[:500]:
        if s.case_name in seen:
            continue
        seen.add(s.case_name)
        if qs and qs.lower() not in s.case_name.lower():
            continue
        out.append({'name': s.case_name, 'type': 'temp', 'session_id': s.id,
                    'status': s.status, 'step_count': len(_preview_steps(s.plan_path)),
                    'plan_path': s.plan_path})
    return out


@require_http_methods(['GET'])
@require_valid_token
def case_name_search(request):
    """用例名称下拉搜索：正式用例 + 临时用例，按名称过滤。"""
    q = (request.GET.get('q') or '').strip()
    formals = ZPatrolCase.objects.all()
    if q:
        formals = formals.filter(name__icontains=q)
    out = [{'name': c.name, 'type': 'formal', 'case_id': c.id,
            'status': c.status, 'step_count': c.step_count} for c in formals[:200]]
    out += _temp_cases(q)
    # 正式用例优先，同名时不再列临时
    names = {x['name'] for x in out if x['type'] == 'formal'}
    out = [x for x in out if x['type'] == 'formal'] + \
          [x for x in out if x['type'] == 'temp' and x['name'] not in names]
    return _ok(out)


# ── 会话 ──────────────────────────────────────────────────────────────

@require_http_methods(['GET'])
@require_valid_token
def project_list(request):
    """项目列表及其前置条件展示字段（不返回登录邮箱等内部配置）。"""
    data = [{'name': name, **projects.resolve(name)} for name in projects.load_projects()]
    return _ok(data)


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def project_prepare(request):
    """检查项目前置条件（取 token → 无痕登录 → 确认进入业务页），返回任务 ID。"""
    body = _body(request) or {}
    project = (body.get('project') or '').strip()
    if not project or project not in projects.load_projects():
        return _err('项目不存在')
    return _ok({'job_id': services.prepare_project(project)}, '已开始检查前置条件')


@csrf_exempt
@require_http_methods(['GET', 'POST'])
@require_valid_token
def sessions(request):
    if request.method == 'GET':
        qs = ZPatrolSession.objects.all()
        status = (request.GET.get('status') or '').strip()
        if status:
            qs = qs.filter(status=status)
        return _ok([session_json(s) for s in qs[:100]])

    body = _body(request)
    if body is None:
        return _err('请求体格式错误')
    project = (body.get('project') or '').strip()
    conf = projects.resolve(project)
    case_id = int(body.get('case_id') or 0)
    name = (body.get('name') or '').strip()[:160]
    case = ZPatrolCase.objects.filter(pk=case_id).first() if case_id else None
    if case is None and name and not CASE_NAME_RE.match(name):
        return _err('用例名称需按「模块--页面--操作」三段填写，如：达人管理--达人列表--创建订单')
    if case is not None:
        # 修复会话：带入用例名称与预期 JSON 路径，工作台据此展示用例内容
        name = name or f'修复：{case.name}'
        project = project or ''
    session = ZPatrolSession.objects.create(
        name=name,
        project=project[:64],
        env_key=conf['env_key'][:32],
        account=conf['account'][:64],
        data_prefix=conf['data_prefix'][:32],
        case_id=case.id if case else 0,
        case_name=case.name if case else '',
        plan_path=(case.plan_path or '') if case else '',
        creator=_current_user_name(request),
    )
    return _ok(session_json(session), '已创建')


@require_http_methods(['GET'])
@require_valid_token
def session_lookup(request):
    """按用例名称判断该进入哪种流程（工作台用）。

    - 用例库已有同名用例：修复该用例；
    - 只有之前探索过、还没生成正式用例的临时会话：续探并展示已成功步骤；
    - 都没有：新探索。
    """
    name = (request.GET.get('name') or '').strip()
    if not CASE_NAME_RE.match(name):
        return _err('用例名称需按「模块--页面--操作」三段填写')
    case = ZPatrolCase.objects.filter(name=name).first()
    out = {'name': name, 'case': None, 'session': None}
    if case is not None:
        # 存在同名临时节点（*.repair.json）时，右侧优先展示临时节点步骤，状态视为「修复中」；
        # 没有临时节点则展示正式步骤，状态「待修复」
        temp_plan = services._temp_plan_path(name)
        has_temp = os.path.isfile(temp_plan)
        out['case'] = {**case_json(case),
                       'has_temp_plan': has_temp,
                       'preview_steps': _preview_steps(temp_plan if has_temp else case.plan_path)}
    # 最近一个同名且未关联正式用例的临时探索会话
    s = (ZPatrolSession.objects.filter(case_name=name, case_id=0)
         .order_by('-id').first())
    if s is not None:
        steps = _preview_steps(s.plan_path)
        out['session'] = {
            'id': s.id, 'status': s.status, 'step_count': len(steps),
            'description': s.description, 'preview_steps': steps,
        }
    return _ok(out)


@require_http_methods(['GET'])
@require_valid_token
def session_detail(request, pk):
    session = ZPatrolSession.objects.filter(pk=pk).first()
    if session is None:
        return _err('会话不存在', 404)
    services.reconcile_session(session)  # 任务已不在内存时收敛为 failed
    data = session_json(session)
    data['cases'] = [case_json(c) for c in ZPatrolCase.objects.filter(session_id=pk)]
    return _ok(data)


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def session_explore(request, pk):
    """提交描述启动探索；带 seq + supplement 时从该步续探。"""
    session = ZPatrolSession.objects.filter(pk=pk).first()
    if session is None:
        return _err('会话不存在', 404)
    body = _body(request) or {}
    description = (body.get('description') or '').strip()
    supplement = (body.get('supplement') or '').strip()
    seq = body.get('seq')
    if not description and not session.case_name:
        return _err('描述不能为空')
    if not description and not supplement:
        return _err('补充说明不能为空')
    job_id = services.start_explore(
        pk,
        description=description or None,
        seq=int(seq) if seq else None,
        supplement=supplement or None,
        image_paths=_save_hint_images(body.get('images') or body.get('image')),
    )
    return _ok({'job_id': job_id}, '已开始探索')


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def session_repair(request, pk):
    """在工作台会话中修复指定用例：回放定位 → 删除失败节点 → AI 探索 → 回放验证 → 替换原 plan。"""
    session = ZPatrolSession.objects.filter(pk=pk).first()
    if session is None:
        return _err('会话不存在', 404)
    body = _body(request) or {}
    case_id = int(body.get('case_id') or 0)
    if not ZPatrolCase.objects.filter(pk=case_id).exists():
        return _err('用例不存在', 404)
    job_id = services.start_repair(
        pk, case_id,
        supplement=(body.get('supplement') or '').strip() or None,
        image_paths=_save_hint_images(body.get('images') or body.get('image')),
    )
    return _ok({'job_id': job_id}, '已开始修复')


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def session_verify(request, pk):
    if not ZPatrolSession.objects.filter(pk=pk).exists():
        return _err('会话不存在', 404)
    return _ok({'job_id': services.verify_session(pk)}, '已开始回放验证')


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def session_generate(request, pk):
    try:
        case = services.generate_case(pk, creator=_current_user_name(request))
    except ZPatrolSession.DoesNotExist:
        return _err('会话不存在', 404)
    except ValueError as e:
        return _err(str(e), 409)
    return _ok(case_json(case), '已生成用例')


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def session_confirm(request, pk):
    """写入边界确认。"""
    from page_patrol import assistant
    session = ZPatrolSession.objects.filter(pk=pk).first()
    if session is None:
        return _err('会话不存在', 404)
    body = _body(request) or {}
    try:
        result = assistant.confirm_write(session.case_name, body.get('reply') or '确认',
                                         revoke=bool(body.get('revoke')))
    except (ValueError, FileNotFoundError) as e:
        return _err(str(e))
    return _ok(result, '已确认')


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def session_clear_chat(request, pk):
    """清空页面对话与提交给 AI 的上下文，并清掉会话保存的事件流。

    事件流也必须清：页面展示的对话 = chat + 历史事件，只清 chat 时刷新后旧事件又会带回整段对话。
    """
    session = ZPatrolSession.objects.filter(pk=pk).first()
    if session is None:
        return _err('会话不存在', 404)
    services.save_chat(session, [])
    # 内存任务的事件也要清：前端轮询的是内存任务，只清数据库会把历史带回来
    services.clear_session_jobs(pk)
    # 顺带清空事件与失败截图信息，刷新后不再带出历史对话
    ZPatrolSession.objects.filter(pk=pk).update(events='[]', error='', job_id='')
    return _ok({'chat': [], 'events': []}, '对话与上下文已清空')


@require_http_methods(['GET'])
@require_valid_token
def job_detail(request, job_id):
    snap = services.job_snapshot(job_id)
    if snap is None:
        return _err('任务不存在或已过期', 404)
    return _ok(snap)


# ── 用例库 ────────────────────────────────────────────────────────────

@require_http_methods(['GET'])
@require_valid_token
def cases(request):
    qs = ZPatrolCase.objects.all()
    module = (request.GET.get('module') or '').strip()
    status = (request.GET.get('status') or '').strip()
    if module:
        qs = qs.filter(module=module)
    if status:
        qs = qs.filter(last_status=status)
    return _ok([case_json(c) for c in qs[:300]])


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def case_run(request, pk):
    if not ZPatrolCase.objects.filter(pk=pk).exists():
        return _err('用例不存在', 404)
    body = _body(request) or {}
    # headed=True：有界面执行，便于人工验收；默认无界面
    return _ok({'job_id': services.run_case(pk, headless=not bool(body.get('headed')))}, '已开始执行')


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def case_repair(request, pk):
    if not ZPatrolCase.objects.filter(pk=pk).exists():
        return _err('用例不存在', 404)
    body = _body(request) or {}
    try:
        job_id = services.repair_case(pk, (body.get('supplement') or '').strip() or None)
    except ValueError as e:
        return _err(str(e), 409)
    return _ok({'job_id': job_id}, '已开始修复')


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def case_rollback(request, pk, version):
    try:
        case = services.rollback_case(pk, int(version))
    except ZPatrolCase.DoesNotExist:
        return _err('用例不存在', 404)
    except ValueError as e:
        return _err(str(e))
    return _ok(case_json(case), '已回滚')


@require_http_methods(['GET'])
@require_valid_token
def case_runs(request, pk):
    runs = ZPatrolRun.objects.filter(case_id=pk)[:30]
    out = []
    for r in runs:
        try:
            detail = json.loads(r.detail or '[]')
        except ValueError:
            detail = []
        # 兼容两种历史格式：早期存的是字符串数组（plan 执行计划），现在存 {steps, screenshot}
        if isinstance(detail, dict):
            raw_steps = detail.get('steps') or []
            screenshot = detail.get('screenshot') or ''
        else:
            raw_steps = detail or []
            screenshot = ''
        steps = []
        for i, s in enumerate(raw_steps, 1):
            if isinstance(s, str):
                steps.append({'seq': i, 'text': s, 'status': 'ok', 'detail': ''})
            elif isinstance(s, dict) and 'text' not in s:
                # 兼容早期存入的原始回调对象 {where, action, label, ok, detail}
                steps.append({
                    'seq': i,
                    'text': (s.get('where') or '') + services._describe_action(s.get('action'), s.get('label')),
                    'status': 'ok' if s.get('ok') else 'failed',
                    'detail': s.get('detail') or '',
                })
            else:
                steps.append(s)
        out.append({
            'id': r.id, 'status': r.status, 'message': r.message,
            'plan_version': r.plan_version, 'duration_ms': r.duration_ms,
            'create_time': _dt(r.create_time), 'steps': steps,
            'screenshot_url': (f'/api/patrol/screenshot/?path={quote(screenshot)}' if screenshot else ''),
        })
    return _ok(out)


@require_http_methods(['GET'])
@require_valid_token
def screenshot(request):
    """失败现场截图：只允许读取日志目录下的文件。"""
    from base_utils.logger_base import _log_dir
    path = (request.GET.get('path') or '').strip()
    real = os.path.realpath(path)
    if not path or not os.path.isfile(real) or os.path.commonpath([real, os.path.realpath(_log_dir)]) != os.path.realpath(_log_dir):
        return _err('截图不存在', 404)
    return FileResponse(open(real, 'rb'), content_type='image/png')


@require_http_methods(['GET'])
@require_valid_token
def cache_detail(request):
    """共享缓存（kol_sys.json）：用例之间传递的数据，详情页展示用。"""
    from base_utils.persist_base import PersistBase
    from page_patrol.patrol_core import CACHE_DIR
    data = PersistBase('kol_sys', persist_dir=CACHE_DIR).get('kol_sys') or {}
    last_order = PersistBase('kol_sys', persist_dir=CACHE_DIR).get('last_order') or {}
    return _ok({'kol_sys': data, 'last_order': last_order})


# ── 测试套 ────────────────────────────────────────────────────────────

@csrf_exempt
@require_http_methods(['GET', 'POST'])
@require_valid_token
def suites(request):
    if request.method == 'GET':
        out = []
        for s in ZPatrolSuite.objects.all()[:200]:
            out.append({
                'id': s.id, 'name': s.name, 'module': s.module,
                'stop_on_fail': s.stop_on_fail,
                'case_count': s.items.count(),
                'update_time': _dt(s.update_time),
            })
        return _ok(out)

    body = _body(request)
    if body is None:
        return _err('请求体格式错误')
    name = (body.get('name') or '').strip()
    if not name:
        return _err('测试套名称不能为空')
    suite = ZPatrolSuite.objects.create(name=name[:128], module=(body.get('module') or '')[:64],
                                        stop_on_fail=bool(body.get('stop_on_fail')),
                                        creator=_current_user_name(request))
    return _ok({'id': suite.id, 'name': suite.name}, '已创建')


def _suite_json(suite, items):
    return {
        'id': suite.id, 'name': suite.name, 'module': suite.module,
        'stop_on_fail': suite.stop_on_fail,
        'items': [{'case_id': it.case_id, 'sort_order': it.sort_order,
                   'name': it.case.name if it.case_id else '',
                   'last_status': it.case.last_status if it.case_id else ''}
                  for it in items],
    }


@csrf_exempt
@require_http_methods(['GET', 'PUT', 'DELETE'])
@require_valid_token
def suite_detail(request, pk):
    suite = ZPatrolSuite.objects.filter(pk=pk).first()
    if suite is None:
        return _err('测试套不存在', 404)
    if request.method == 'GET':
        _, items = services.suite_detail(pk)
        return _ok(_suite_json(suite, items))
    if request.method == 'DELETE':
        suite.delete()
        return _ok(None, '已删除')

    body = _body(request) or {}
    if 'name' in body:
        suite.name = (body['name'] or suite.name)[:128]
    if 'stop_on_fail' in body:
        suite.stop_on_fail = bool(body['stop_on_fail'])
    suite.save()
    if isinstance(body.get('case_ids'), list):
        services.save_suite_items(suite, [int(i) for i in body['case_ids']])
    _, items = services.suite_detail(pk)
    return _ok(_suite_json(suite, items), '已保存')


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def suite_run(request, pk):
    if not ZPatrolSuite.objects.filter(pk=pk).exists():
        return _err('测试套不存在', 404)
    body = _body(request) or {}
    return _ok({'job_id': services.run_suite(pk, headless=not bool(body.get('headed')))}, '已开始执行')
