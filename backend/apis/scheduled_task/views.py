import json
import logging
import re
from datetime import timedelta

from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from apps.scheduled_task.executor import (
    CRON_5,
    execute_task_once,
    finalize_task_run,
    list_task_file_names,
    normalize_task_file_basename,
    parse_stored_run_detail,
    task_file_allowed,
    try_mark_task_running,
    validate_cron,
)
from apps.scheduled_task.models import ZScheduledTask, ZScheduledTaskRunLog
from apps.scheduled_task.notification import list_notification_robots
from apps.patrol import file_store as patrol_file_store
from apps.users.decorators import require_valid_token
from base_utils.time_base import format_datetime_utc8

logger = logging.getLogger(__name__)


def _serialize_run_log(run_log: ZScheduledTaskRunLog):
    """序列化执行日志（时间统一走 UTC+8，详情 JSON 解析后返回）。"""
    return {
        'id': run_log.id,
        'task_id': run_log.task_id,
        'trigger_type': run_log.trigger_type,
        'start_time': format_datetime_utc8(run_log.start_time),
        'end_time': format_datetime_utc8(run_log.end_time) if run_log.end_time else None,
        'duration_ms': run_log.duration_ms,
        'success': run_log.success,
        'message': run_log.message or '',
        'detail': parse_stored_run_detail(run_log.detail_json or '') or {},
    }


def _normalize_suite_ids(value, legacy_suite_id=''):
    if value is None:
        value = [legacy_suite_id] if legacy_suite_id else []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise ValueError('suite_ids 须为测试套ID数组')
    suite_ids = list(dict.fromkeys(str(item).strip() for item in value if str(item).strip()))
    return suite_ids


def _validate_suite_config(suite_ids, allow_business_writes):
    if not suite_ids:
        raise ValueError('测试套执行类型下至少选择一个测试套')
    from apps.patrol.services import validate_suite_for_execution

    for suite_id in suite_ids:
        validate_suite_for_execution(suite_id, confirm_effects=allow_business_writes)
    return suite_ids


def _stored_suite_ids(task):
    raw = getattr(task, 'suite_ids', '') or ''
    try:
        result = json.loads(raw) if raw else []
    except (json.JSONDecodeError, TypeError):
        result = []
    if not isinstance(result, list):
        result = []
    result = [str(item).strip() for item in result if str(item).strip()]
    if not result and getattr(task, 'suite_id', ''):
        result = [str(task.suite_id).strip()]
    return list(dict.fromkeys(result))


def _validate_notification_robot(robot_id, execution_type):
    robot_id = str(robot_id or '').strip()
    if execution_type != 'suite':
        return ''
    if robot_id and robot_id not in {item['id'] for item in list_notification_robots()}:
        raise ValueError('所选通知机器人不存在或未正确配置')
    return robot_id


def _serialize(t: ZScheduledTask):
    execution_type = getattr(t, 'execution_type', None) or 'file'
    suite_ids = _stored_suite_ids(t) if execution_type == 'suite' else []
    suites = []
    for suite_id in suite_ids:
        suite = patrol_file_store.get_suite(suite_id)
        suites.append({'suite_id': suite_id, 'suite_name': (suite or {}).get('name', '')})
    suite_id = suite_ids[0] if suite_ids else ''
    suite_name = suites[0]['suite_name'] if suites else ''
    return {
        'id': t.id,
        'task_name': t.task_name,
        'task_code': t.task_code,
        'description': t.description or '',
        'cron_expression': t.cron_expression,
        'execution_type': execution_type,
        'task_file_name': getattr(t, 'task_file_name', None) or '',
        'suite_id': suite_id,
        'suite_name': suite_name,
        'suite_ids': suite_ids,
        'suites': suites,
        'allow_business_writes': bool(getattr(t, 'allow_business_writes', False)),
        'notification_robot_id': getattr(t, 'notification_robot_id', '') or '',
        'status': t.status,
        'is_running': bool(t.is_running),
        'last_run_time': format_datetime_utc8(t.last_run_time) if t.last_run_time else None,
        'last_run_success': t.last_run_success,
        'last_run_message': t.last_run_message or '',
        'last_run_detail': parse_stored_run_detail(getattr(t, 'last_run_detail', None) or ''),
        'create_time': format_datetime_utc8(t.create_time) if t.create_time else None,
        'update_time': format_datetime_utc8(t.update_time) if t.update_time else None,
    }


def _parse_body(request):
    try:
        return json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return None


@csrf_exempt
@require_http_methods(['GET'])
@require_valid_token
def task_list(request):
    """定时任务列表（按 id 倒序）。"""
    qs = ZScheduledTask.objects.all().order_by('-id')
    return JsonResponse({'code': 0, 'data': [_serialize(t) for t in qs]})


@csrf_exempt
@require_http_methods(['GET'])
@require_valid_token
def task_notification_robots(request):
    """返回可选通知机器人名称和 ID，不返回任何凭据。"""
    return JsonResponse({'code': 0, 'data': list_notification_robots()})


@csrf_exempt
@require_http_methods(['GET'])
@require_valid_token
def task_file_names(request):
    """列出 backend/task_file 目录下文件名（仅一层，不含子目录）。"""
    return JsonResponse({'code': 0, 'data': list_task_file_names()})


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def task_create(request):
    """新增定时任务。"""
    body = _parse_body(request)
    if body is None:
        return JsonResponse({'code': 400, 'message': '请求体格式错误'}, status=400)
    task_name = (body.get('task_name') or '').strip()
    task_code = (body.get('task_code') or '').strip()
    cron_expression = (body.get('cron_expression') or '').strip()
    if not task_name or not task_code:
        return JsonResponse({'code': 400, 'message': '任务名称与任务编码不能为空'}, status=400)
    err = validate_cron(cron_expression)
    if err:
        return JsonResponse({'code': 400, 'message': err}, status=400)
    if ZScheduledTask.objects.filter(task_code=task_code).exists():
        return JsonResponse({'code': 400, 'message': '任务编码已存在'}, status=400)
    execution_type = (body.get('execution_type') or 'file').strip() or 'file'
    if execution_type not in ('file', 'suite', 'other'):
        return JsonResponse({'code': 400, 'message': 'execution_type 须为 file、suite 或 other'}, status=400)
    task_file_name = normalize_task_file_basename((body.get('task_file_name') or '').strip())
    try:
        suite_ids = _normalize_suite_ids(body.get('suite_ids'), body.get('suite_id'))
    except ValueError as e:
        return JsonResponse({'code': 400, 'message': str(e)}, status=400)
    suite_id = suite_ids[0] if suite_ids else ''
    allow_business_writes = body.get('allow_business_writes') in (True, 1, '1', 'true')
    try:
        notification_robot_id = _validate_notification_robot(body.get('notification_robot_id'), execution_type)
    except ValueError as e:
        return JsonResponse({'code': 400, 'message': str(e)}, status=400)
    if execution_type == 'file':
        if not task_file_name:
            return JsonResponse({'code': 400, 'message': '文件执行类型下请选择执行文件'}, status=400)
        if not task_file_allowed(task_file_name):
            return JsonResponse({'code': 400, 'message': '执行文件不存在或非法'}, status=400)
        suite_id = ''
        suite_ids = []
        allow_business_writes = False
    elif execution_type == 'suite':
        try:
            _validate_suite_config(suite_ids, allow_business_writes)
        except ValueError as e:
            return JsonResponse({'code': 400, 'message': str(e)}, status=400)
        task_file_name = ''
    else:
        task_file_name = ''
        suite_id = ''
        suite_ids = []
        allow_business_writes = False
    t = ZScheduledTask.objects.create(
        task_name=task_name,
        task_code=task_code,
        description=(body.get('description') or '').strip(),
        cron_expression=cron_expression,
        execution_type=execution_type,
        task_file_name=task_file_name,
        suite_id=suite_id,
        suite_ids=json.dumps(suite_ids, ensure_ascii=False),
        allow_business_writes=allow_business_writes,
        notification_robot_id=notification_robot_id,
        status=int(body.get('status') if body.get('status') is not None else 1),
    )
    return JsonResponse({'code': 0, 'message': '创建成功', 'data': _serialize(t)})


@csrf_exempt
@require_http_methods(['PUT'])
@require_valid_token
def task_update(request, pk):
    """更新定时任务（任务编码不可改）。"""
    body = _parse_body(request)
    if body is None:
        return JsonResponse({'code': 400, 'message': '请求体格式错误'}, status=400)
    try:
        t = ZScheduledTask.objects.get(pk=pk)
    except ZScheduledTask.DoesNotExist:
        return JsonResponse({'code': 404, 'message': '任务不存在'}, status=404)
    task_name = (body.get('task_name') or '').strip()
    cron_expression = (body.get('cron_expression') or '').strip()
    if not task_name:
        return JsonResponse({'code': 400, 'message': '任务名称不能为空'}, status=400)
    err = validate_cron(cron_expression)
    if err:
        return JsonResponse({'code': 400, 'message': err}, status=400)
    execution_type = body.get('execution_type')
    if execution_type is not None:
        execution_type = str(execution_type).strip() or 'file'
        if execution_type not in ('file', 'suite', 'other'):
            return JsonResponse({'code': 400, 'message': 'execution_type 须为 file、suite 或 other'}, status=400)
        t.execution_type = execution_type
    task_file_name = body.get('task_file_name')
    if task_file_name is not None:
        task_file_name = normalize_task_file_basename(str(task_file_name).strip())
    et = t.execution_type or 'file'
    if et == 'file':
        raw_name = task_file_name if task_file_name is not None else (t.task_file_name or '')
        name = normalize_task_file_basename(str(raw_name).strip())
        if not name:
            return JsonResponse({'code': 400, 'message': '文件执行类型下请选择执行文件'}, status=400)
        if not task_file_allowed(name):
            return JsonResponse({'code': 400, 'message': '执行文件不存在或非法'}, status=400)
        t.task_file_name = name
        t.suite_id = ''
        t.suite_ids = '[]'
        t.allow_business_writes = False
        t.notification_robot_id = ''
    elif et == 'suite':
        try:
            if body.get('suite_ids') is not None or body.get('suite_id') is not None:
                suite_ids = _normalize_suite_ids(body.get('suite_ids'), body.get('suite_id'))
            else:
                suite_ids = _stored_suite_ids(t)
        except ValueError as e:
            return JsonResponse({'code': 400, 'message': str(e)}, status=400)
        suite_id = suite_ids[0] if suite_ids else ''
        allow_business_writes = body.get('allow_business_writes')
        if allow_business_writes is None:
            allow_business_writes = bool(t.allow_business_writes)
        else:
            allow_business_writes = allow_business_writes in (True, 1, '1', 'true')
        try:
            _validate_suite_config(suite_ids, allow_business_writes)
        except ValueError as e:
            return JsonResponse({'code': 400, 'message': str(e)}, status=400)
        notification_robot_id = body.get('notification_robot_id')
        if notification_robot_id is None:
            notification_robot_id = getattr(t, 'notification_robot_id', '')
        try:
            t.notification_robot_id = _validate_notification_robot(notification_robot_id, et)
        except ValueError as e:
            return JsonResponse({'code': 400, 'message': str(e)}, status=400)
        t.task_file_name = ''
        t.suite_id = suite_id
        t.suite_ids = json.dumps(suite_ids, ensure_ascii=False)
        t.allow_business_writes = allow_business_writes
    else:
        t.task_file_name = ''
        t.suite_id = ''
        t.suite_ids = '[]'
        t.allow_business_writes = False
        t.notification_robot_id = ''
    t.task_name = task_name
    t.description = (body.get('description') or '').strip()
    t.cron_expression = cron_expression
    t.save()
    return JsonResponse({'code': 0, 'message': '保存成功', 'data': _serialize(t)})


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def task_status(request, pk):
    """启用 / 停用：body { \"status\": 0|1 }"""
    body = _parse_body(request)
    if body is None:
        return JsonResponse({'code': 400, 'message': '请求体格式错误'}, status=400)
    try:
        t = ZScheduledTask.objects.get(pk=pk)
    except ZScheduledTask.DoesNotExist:
        return JsonResponse({'code': 404, 'message': '任务不存在'}, status=404)
    st = body.get('status')
    if st not in (0, 1) and st not in ('0', '1'):
        return JsonResponse({'code': 400, 'message': 'status 须为 0 或 1'}, status=400)
    t.status = int(st)
    t.save()
    return JsonResponse({'code': 0, 'message': '已更新', 'data': _serialize(t)})


def _run_task_in_background(task_id, task_file_name_override=None):
    """后台线程执行任务：抢占运行标记 → 执行 → 落结果/日志并清除运行标记。"""
    import threading
    from django.db import close_old_connections

    def _run():
        close_old_connections()
        try:
            task = ZScheduledTask.objects.get(pk=task_id)
        except ZScheduledTask.DoesNotExist:
            return
        try:
            ok, msg, detail = execute_task_once(task, task_file_name_override=task_file_name_override)
        except Exception as exc:
            logger.exception('立即运行任务异常：id=%s', task_id)
            ok, msg, detail = False, f'任务执行异常：{exc}', {
                'execution_type': task.execution_type,
                'suite_id': task.suite_id,
            }
        task = ZScheduledTask.objects.get(pk=task_id)
        finalize_task_run(task, ok, msg, detail, trigger_type=ZScheduledTaskRunLog.TRIGGER_MANUAL)

    threading.Thread(target=_run, daemon=True).start()


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def task_run_now(request, pk):
    """
    立即运行一次（异步）：文件类型执行 task_file 下脚本，测试套类型执行已保存的巡检测试套。
    文件类型可选 POST JSON：{"task_file_name": "test_run_task.py"} 覆盖本次文件名；测试套类型不接受覆盖。
    执行期间任务 is_running=1，前端轮询刷新展示「运行中」，跑完后落日志并可查看详情。
    """
    try:
        t = ZScheduledTask.objects.get(pk=pk)
    except ZScheduledTask.DoesNotExist:
        return JsonResponse({'code': 404, 'message': '任务不存在'}, status=404)
    body = _parse_body(request) or {}
    override = body.get('task_file_name')
    if override is not None and str(override).strip() == '':
        override = None
    if (t.execution_type or 'file') == 'suite' and override is not None:
        return JsonResponse({'code': 400, 'message': '测试套任务使用已保存的测试套配置，不接受文件覆盖'}, status=400)
    if not try_mark_task_running(t.id):
        return JsonResponse({'code': 409, 'message': '任务正在执行中，请稍后再试'}, status=409)
    _run_task_in_background(t.id, task_file_name_override=override)
    t.refresh_from_db()
    return JsonResponse({'code': 0, 'message': '已开始执行', 'data': _serialize(t)})


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def task_delete(request, pk):
    """删除任务。"""
    try:
        t = ZScheduledTask.objects.get(pk=pk)
    except ZScheduledTask.DoesNotExist:
        return JsonResponse({'code': 404, 'message': '任务不存在'}, status=404)
    t.delete()
    return JsonResponse({'code': 0, 'message': '已删除'})


# 执行日志页面仅展示近 N 天（更早的日志仍在数据库中保留，只是不再下发到页面）
LOG_RETENTION_DAYS = 10


@csrf_exempt
@require_http_methods(['GET'])
@require_valid_token
def task_run_logs(request, pk):
    """查询指定任务的执行日志列表（按执行时间倒序）。

    仅返回近 LOG_RETENTION_DAYS 天的日志；更早的日志保留在数据库，不在页面展示。
    支持分页：传 page / page_size 时返回 { list, total }；
    不传时保持旧行为，返回数组（最多 100 条），兼容旧前端。
    """
    try:
        ZScheduledTask.objects.get(pk=pk)
    except ZScheduledTask.DoesNotExist:
        return JsonResponse({'code': 404, 'message': '任务不存在'}, status=404)

    # 只取近 10 天的日志（按执行开始时间 start_time 过滤）
    cutoff = timezone.now() - timedelta(days=LOG_RETENTION_DAYS)
    qs = ZScheduledTaskRunLog.objects.filter(task_id=pk, start_time__gte=cutoff).order_by('-id')
    log_id = request.GET.get('log_id')
    if log_id is not None:
        try:
            log_id = int(log_id)
        except (TypeError, ValueError):
            return JsonResponse({'code': 400, 'message': 'log_id 必须为整数'}, status=400)
        run_log = ZScheduledTaskRunLog.objects.filter(task_id=pk, pk=log_id).first()
        if run_log is None:
            return JsonResponse({'code': 404, 'message': '执行日志不存在'}, status=404)
        return JsonResponse({'code': 0, 'data': _serialize_run_log(run_log)})

    page = request.GET.get('page')
    page_size = request.GET.get('page_size')
    if page is not None or page_size is not None:
        try:
            page = max(1, int(page or 1))
            page_size = min(100, max(1, int(page_size or 10)))
        except (TypeError, ValueError):
            return JsonResponse({'code': 400, 'message': 'page/page_size 必须为整数'}, status=400)
        total = qs.count()
        offset = (page - 1) * page_size
        items = [_serialize_run_log(rl) for rl in qs[offset:offset + page_size]]
        return JsonResponse({'code': 0, 'data': {'list': items, 'total': total}})

    items = [_serialize_run_log(rl) for rl in qs[:100]]
    return JsonResponse({'code': 0, 'data': items})
