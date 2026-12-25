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
from apps.patrol.models import ZPatrolSession
from apps.patrol import file_store
from apps.scheduled_task.models import ZScheduledTask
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
    nodes = {n.get('seq'): n for n in (plan.get('nodes') or [])}
    if plan.get('steps'):
        broken_seq = plan.get('broken_seq')
        boundary = plan.get('pending_boundary')
        boundary_seq = boundary.get('seq') if isinstance(boundary, dict) else None
        if boundary_seq is None and boundary:
            match = re.search(r'步骤\s*(\d+)', str(boundary))
            boundary_seq = int(match.group(1)) if match else None
        out = []
        for seq, item in enumerate(plan['steps'], 1):
            text = item.get('text', '') if isinstance(item, dict) else str(item)
            status = 'ok' if seq in nodes else 'pending'
            if broken_seq == seq:
                status = 'failed'
            if boundary_seq == seq:
                status = 'boundary'
            out.append({'seq': seq, 'text': text, 'status': status})
        return out
    # 旧计划兼容：没有 steps 字段时仅能从已有节点生成预览。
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
    effective_status, effective_verify_ok = services.session_verification_state(s)
    return {
        'id': s.id, 'name': s.name, 'case_name': s.case_name,
        'project': s.project, 'env_key': s.env_key, 'account': s.account,
        'data_prefix': s.data_prefix, 'description': s.description,
        'case_id': s.case_id,
        'status': effective_status, 'verify_ok': effective_verify_ok, 'error': s.error,
        'failure_shot': shot,
        'events': _session_events(s),
        'chat': services.load_chat(s),
        'job_id': s.job_id,
        'preview_steps': _preview_steps(s.plan_path),
        'create_time': _dt(s.create_time), 'update_time': _dt(s.update_time),
    }


def case_json(c):
    key = getattr(c, 'key', getattr(c, 'id', ''))
    runs = file_store.get_runs(key) if key else []
    latest = runs[0] if runs else {}
    return {
        'id': key, 'case_key': key, 'name': c.name, 'module': c.module, 'page': c.page,
        'type': 'formal', 'plan_version': getattr(c, 'plan_version', 1),
        'step_count': getattr(c, 'step_count', 0), 'runner': 'module',
        'has_plan': bool(getattr(c, 'json_path', '')),
        'status': 'active', 'last_status': latest.get('status', 'never'),
        'last_run_at': latest.get('create_time', ''),
        'last_duration_ms': latest.get('duration_ms', 0),
        'repair_count': 0, 'last_repair_at': '', 'create_time': '',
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
    formals = [c for c in file_store.list_cases() if not q or q.lower() in c['name'].lower()]
    out = [{'name': c['name'], 'type': 'formal', 'case_key': c['case_key'],
            'status': c['status'], 'step_count': c['step_count']} for c in formals[:200]]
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
    name = (body.get('name') or '').strip()[:160]
    case_key = (body.get('case_key') or '').strip()
    case = file_store.get_case(case_key) if case_key else None
    if case is None and name and not CASE_NAME_RE.match(name):
        return _err('用例名称需按「模块--页面--操作」三段填写，如：达人管理--达人列表--创建订单')
    if case is not None:
        name = name or case.name
    session = ZPatrolSession.objects.create(
        name=name,
        project=project[:64],
        env_key=conf['env_key'][:32],
        account=conf['account'][:64],
        data_prefix=conf['data_prefix'][:32],
        case_id=0,
        case_name=case.name if case else '',
        plan_path=services._plan_path(case.name) if case else '',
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
    case = file_store.get_case(file_store.case_key(name))
    out = {'name': name, 'case': None, 'session': None}
    if case is not None:
        temp_plan = services._temp_plan_path(name)
        has_temp = os.path.isfile(temp_plan)
        out['case'] = {**case_json(case), 'has_temp_plan': has_temp,
                       'preview_steps': _preview_steps(temp_plan if has_temp else services._plan_path(name))}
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
    file_case = file_store.get_case(file_store.case_key(session.case_name)) if session.case_name else None
    data['cases'] = [case_json(file_case)] if file_case else []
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
    return _err('文件型用例请在用例巡检页面编辑关联的数据 JSON，再重新执行', 409)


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
    """用户明确确认后，从已通过前缀续接执行写入边界和后续结果校验。"""
    from page_patrol import assistant
    session = ZPatrolSession.objects.filter(pk=pk).first()
    if session is None:
        return _err('会话不存在', 404)
    effective_status, _ = services.session_verification_state(session)
    if effective_status != 'awaiting_confirm':
        return _err('当前没有待确认的保存/提交边界', 409)
    body = _body(request) or {}
    if not assistant.is_confirm_reply(body.get('reply')):
        return _err('请明确回复「确认」后再执行保存/提交', 400)
    try:
        job_id = services.continue_after_boundary_confirmation(pk)
    except (ValueError, FileNotFoundError) as e:
        return _err(str(e), 409)
    return _ok({'job_id': job_id}, '确认收到，开始执行写入并校验结果')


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
    rows = file_store.list_cases()
    module = (request.GET.get('module') or '').strip()
    status = (request.GET.get('status') or '').strip()
    if module:
        rows = [row for row in rows if row['module'] == module]
    if status:
        rows = [row for row in rows if row['last_status'] == status]
    return _ok(rows[:300])


def _case_expected_json_path(case_key):
    """仅从可信用例脚本元数据解析 JSON 路径，不接受客户端文件路径。"""
    resolved = file_store.resolve_case(case_key)
    if not resolved:
        raise ValueError('未找到用例脚本')
    case, mod = resolved
    if hasattr(mod, 'run_review'):
        raise ValueError('该自定义脚本没有可编辑的预期 JSON')
    if not case.json_path:
        raise ValueError('用例未声明预期 JSON 文件')
    if not os.path.isfile(case.json_path):
        raise ValueError('预期 JSON 文件不存在')
    return case.json_path


@csrf_exempt
@require_http_methods(['GET', 'PUT'])
@require_valid_token
def case_expected_json(request, case_key):
    """仅读取或保存用例目标 operation.data，操作步骤与校验规则保持服务端原样。"""
    try:
        path = _case_expected_json_path(case_key)
        resolved = file_store.resolve_case(case_key)
        if not resolved:
            raise ValueError('用例不存在')
        case, mod = resolved
    except Exception as e:  # noqa: BLE001 - 用例脚本元数据异常需返回可读错误
        return _err(str(e), 400)

    if request.method == 'GET':
        try:
            with open(path, encoding='utf-8') as f:
                document = json.load(f)
            operation = (((document.get('pages') or {}).get(case.page) or {}).get('operations') or {}).get(
                case.operation)
            if not isinstance(operation, dict) or not isinstance(operation.get('data'), dict):
                raise ValueError('用例没有可编辑的 data 数据对象')
        except (OSError, ValueError, AttributeError) as e:
            return _err(f'读取用例数据失败：{e}', 400)
        return _ok({'data': operation['data'], 'file_name': os.path.basename(path)})

    if len(request.body) > 1024 * 1024:
        return _err('用例数据不能超过 1 MiB')
    body = _body(request)
    content = body.get('data') if body else None
    if not isinstance(content, str):
        return _err('data 必须是 JSON 文本')
    try:
        edited_data = json.loads(
            content, parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f'非法数值：{value}')))
        if not isinstance(edited_data, dict):
            raise ValueError('data 必须是 JSON 对象')
        with open(path, encoding='utf-8') as f:
            document = json.load(f)
        operation = (((document.get('pages') or {}).get(case.page) or {}).get('operations') or {}).get(
            case.operation)
        if not isinstance(operation, dict) or not isinstance(operation.get('data'), dict):
            raise ValueError('用例没有可编辑的 data 数据对象')
        operation['data'] = edited_data

        # 仅用服务端原有步骤与规则验证整体用例；客户端无法覆盖这些执行定义。
        from page_patrol import patrol_core
        from apps.case_govern.case_runner import node_cache
        validation_data = json.loads(json.dumps(document))
        target = getattr(mod, 'TARGET', '')
        target_operation = (((validation_data.get('pages') or {}).get(case.page) or {}).get('operations') or {}).get(
            case.operation) or {}
        inputs = {name: 'validation' for name in node_cache.required_inputs(target_operation.get('steps') or [])}
        validation_data['run'] = {'target': target, 'inputs': inputs, 'filters': {}}
        _plan, errors = patrol_core.validate(validation_data)
        if errors:
            raise ValueError('用例校验失败：' + '；'.join(errors))
        # 检查完整文件仍可安全序列化，执行定义来自磁盘原文，只更新 data 节点。
        json.dumps(document, ensure_ascii=False, allow_nan=False)
    except Exception as e:  # noqa: BLE001 - 数据格式或用例校验错误反馈给编辑器
        return _err(f'用例数据不合法：{e}')

    import tempfile
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=os.path.dirname(path),
                                         prefix='.expected_', suffix='.tmp', delete=False) as f:
            json.dump(document, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write('\n')
            temp_path = f.name
        os.replace(temp_path, path)
    except OSError as e:
        try:
            if 'temp_path' in locals() and os.path.exists(temp_path):
                os.remove(temp_path)
        except OSError:
            pass
        return _err(f'保存用例数据失败：{e}', 500)
    return _ok({'file_name': os.path.basename(path)}, '用例数据已保存')


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def case_run(request, case_key):
    if file_store.get_case(case_key) is None:
        return _err('用例文件不存在', 404)
    body = _body(request) or {}
    try:
        job_id = services.run_case(
            case_key, headless=not bool(body.get('headed')),
            confirm_effects=bool(body.get('confirm_effects')))
    except ValueError as e:
        return _err(str(e), 400)
    return _ok({'job_id': job_id}, '已开始执行')


def _serialize_case_run(run):
    try:
        detail = json.loads(run.get('detail') or '[]')
    except ValueError:
        detail = []
    if isinstance(detail, dict):
        raw_steps = detail.get('steps') or []
        screenshot = detail.get('screenshot') or ''
    else:
        raw_steps, screenshot = detail or [], ''
    steps = []
    for i, item in enumerate(raw_steps, 1):
        if isinstance(item, str):
            steps.append({'seq': i, 'text': item, 'status': 'ok', 'detail': ''})
        elif isinstance(item, dict):
            nested = item.get('text')
            if isinstance(nested, str) and nested.lstrip().startswith('{'):
                try:
                    parsed = json.loads(nested)
                    nested = parsed if isinstance(parsed, dict) else nested
                except ValueError:
                    pass
            if isinstance(nested, dict) and 'text' in nested:
                steps.append({
                    **item, **nested,
                    'seq': item.get('seq') or nested.get('seq') or i,
                    'text': str(nested.get('text') or ''),
                    'status': nested.get('status') or item.get('status') or 'ok',
                    'detail': nested.get('detail') or item.get('detail') or '',
                })
            else:
                steps.append(item if 'text' in item else {
                    'seq': i, 'text': (item.get('where') or '') + services._describe_action(
                        item.get('action'), item.get('label')),
                    'status': 'ok' if item.get('ok') else 'failed',
                    'detail': item.get('detail') or '',
                })
    return {
        **run,
        'steps': steps,
        'screenshot_url': f'/api/patrol/screenshot/?path={quote(screenshot)}' if screenshot else '',
    }


@require_http_methods(['GET'])
@require_valid_token
def case_runs(request, case_key):
    if file_store.get_case(case_key) is None:
        return _err('用例文件不存在', 404)
    return _ok([_serialize_case_run(run) for run in file_store.get_runs(case_key)[:30]])


@require_http_methods(['GET'])
@require_valid_token
def case_run_detail(request, case_key, run_id):
    """按 case_key 与 run_id 精确读取一次执行的步骤及失败截图。"""
    if file_store.get_case(case_key) is None:
        return _err('用例文件不存在', 404)
    run = next((item for item in file_store.get_runs(case_key) if item.get('id') == run_id), None)
    if run is None:
        return _err('用例执行报告不存在或已过期', 404)
    return _ok(_serialize_case_run(run))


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


@csrf_exempt
@require_http_methods(['GET', 'PUT'])
@require_valid_token
def cache_detail(request):
    """读取或保存共享缓存文件 kol_sys.json；写入只接受 JSON 对象并采用原子替换。"""
    from page_patrol.patrol_core import CACHE_DIR

    path = os.path.join(CACHE_DIR, 'kol_sys.json')
    if request.method == 'GET':
        try:
            if os.path.isfile(path):
                with open(path, encoding='utf-8') as f:
                    content = json.load(f)
            else:
                content = {}
            if not isinstance(content, dict):
                raise ValueError('缓存根节点必须是 JSON 对象')
        except (OSError, ValueError) as e:
            return _err(f'读取共享缓存失败：{e}', 400)
        return _ok({
            'content': content,
            'kol_sys': content.get('kol_sys') if isinstance(content.get('kol_sys'), dict) else {},
            'last_order': content.get('last_order') if isinstance(content.get('last_order'), dict) else {},
        })

    if len(request.body) > 1024 * 1024:
        return _err('共享缓存不能超过 1 MiB')
    body = _body(request)
    raw = body.get('content') if body else None
    if not isinstance(raw, str):
        return _err('content 必须是 JSON 文本')
    try:
        content = json.loads(
            raw, parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f'非法数值：{value}')))
        if not isinstance(content, dict):
            raise ValueError('缓存根节点必须是 JSON 对象')
        for key in ('kol_sys', 'last_order'):
            if key in content and not isinstance(content[key], dict):
                raise ValueError(f'{key} 必须是 JSON 对象')
        json.dumps(content, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as e:
        return _err(f'共享缓存格式不合法：{e}')

    import tempfile
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=CACHE_DIR,
                                         prefix='.kol_sys_', suffix='.tmp', delete=False) as f:
            json.dump(content, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write('\n')
            temp_path = f.name
        os.replace(temp_path, path)
    except OSError as e:
        try:
            if 'temp_path' in locals() and os.path.exists(temp_path):
                os.remove(temp_path)
        except OSError:
            pass
        return _err(f'保存共享缓存失败：{e}', 500)
    return _ok({'content': content}, '共享缓存已保存')


# ── 测试套 ────────────────────────────────────────────────────────────

def _suite_name_exists(name, exclude_id=''):
    normalized = str(name or '').strip().casefold()
    return any(
        item.get('id') != exclude_id and str(item.get('name') or '').strip().casefold() == normalized
        for item in file_store.list_suites()
    )


@csrf_exempt
@require_http_methods(['GET', 'POST'])
@require_valid_token
def suites(request):
    if request.method == 'GET':
        return _ok(file_store.list_suites()[:200])
    body = _body(request)
    if body is None:
        return _err('请求体格式错误')
    name = (body.get('name') or '').strip()
    if not name:
        return _err('测试套名称不能为空')
    name = name[:128]
    if _suite_name_exists(name):
        return _err(f'测试套名称「{name}」已存在，请使用唯一名称')
    suite = file_store.save_suite({
        'id': __import__('uuid').uuid4().hex, 'name': name,
        'module': (body.get('module') or '')[:64],
        'stop_on_fail': bool(body.get('stop_on_fail')), 'case_keys': [],
        'update_time': services.store.now_str(),
    })
    return _ok({'id': suite['id'], 'name': suite['name']}, '已创建')


def _suite_json(suite, items):
    return {
        'id': suite['id'], 'name': suite.get('name', ''), 'module': suite.get('module', ''),
        'stop_on_fail': bool(suite.get('stop_on_fail')),
        'items': [{'case_id': item['case_key'], 'case_key': item['case_key'],
                   'sort_order': item['sort_order'], 'name': item['case'].name,
                   'last_status': (file_store.get_runs(item['case_key']) or [{}])[0].get('status', 'never')}
                  for item in items],
    }


@csrf_exempt
@require_http_methods(['GET', 'PUT', 'DELETE'])
@require_valid_token
def suite_detail(request, pk):
    suite = file_store.get_suite(pk)
    if suite is None:
        return _err('测试套不存在', 404)
    if request.method == 'GET':
        _, items = services.suite_detail(pk)
        return _ok(_suite_json(suite, items))
    if request.method == 'DELETE':
        linked_tasks = list(
            ZScheduledTask.objects.filter(execution_type='suite', suite_id=pk)
            .order_by('id').values_list('task_name', flat=True)
        )
        if linked_tasks:
            task_names = '、'.join(str(name) for name in linked_tasks)
            return _err(f'该测试套已被定时任务引用，不能删除。关联任务：{task_names}')
        file_store.delete_suite(pk)
        return _ok(None, '已删除')
    body = _body(request) or {}
    if 'name' in body:
        name = (body.get('name') or '').strip()
        if not name:
            return _err('测试套名称不能为空')
        name = name[:128]
        if _suite_name_exists(name, exclude_id=pk):
            return _err(f'测试套名称「{name}」已存在，请使用唯一名称')
        suite['name'] = name
    if 'stop_on_fail' in body:
        suite['stop_on_fail'] = bool(body['stop_on_fail'])
    if isinstance(body.get('case_ids'), list):
        try:
            services.save_suite_items(suite, [str(key) for key in body['case_ids']])
        except ValueError as e:
            return _err(str(e))
    suite['update_time'] = services.store.now_str()
    file_store.save_suite(suite)
    _, items = services.suite_detail(pk)
    return _ok(_suite_json(suite, items), '已保存')


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def suite_run(request, pk):
    if file_store.get_suite(pk) is None:
        return _err('测试套不存在', 404)
    body = _body(request) or {}
    try:
        job_id = services.run_suite(
            pk, headless=not bool(body.get('headed')),
            confirm_effects=bool(body.get('confirm_effects')))
    except ValueError as e:
        return _err(str(e), 400)
    return _ok({'job_id': job_id}, '已开始执行')
