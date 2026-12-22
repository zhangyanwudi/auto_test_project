import json
from datetime import date

from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from apps.users.decorators import require_valid_token
from apps.gantt.models import ZGanttTask


def _body(request):
    try:
        value = json.loads(request.body or '{}')
        return value if isinstance(value, dict) else None
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


def _serialize(task):
    today = timezone.localdate()
    if today < task.start_date:
        status = '未进行'
    elif today > task.end_date:
        status = '已完成'
    else:
        status = '进行中'
    return {
        'id': task.id,
        'name': task.name,
        'owner': task.owner,
        'group_name': task.group_name,
        'start_date': task.start_date.isoformat(),
        'end_date': task.end_date.isoformat(),
        'dev_start_date': task.dev_start_date.isoformat() if task.dev_start_date else '',
        'dev_end_date': task.dev_end_date.isoformat() if task.dev_end_date else '',
        'progress': task.progress,
        'status': status,
        'color': task.color,
        'description': task.description,
    }


def _validated(body):
    name = str(body.get('name') or '').strip()
    if not name:
        return None, '任务名称不能为空'
    try:
        start = date.fromisoformat(str(body.get('start_date') or ''))
        end = date.fromisoformat(str(body.get('end_date') or ''))
        progress = int(body.get('progress', 0))
    except (TypeError, ValueError):
        return None, '日期或进度格式无效'
    if end < start:
        return None, '结束日期不能早于开始日期'
    raw_dev_start = body.get('dev_start_date') or ''
    raw_dev_end = body.get('dev_end_date') or ''
    if bool(raw_dev_start) != bool(raw_dev_end):
        return None, '开发时间请同时填写开始和结束日期'
    try:
        dev_start = date.fromisoformat(str(raw_dev_start)) if raw_dev_start else None
        dev_end = date.fromisoformat(str(raw_dev_end)) if raw_dev_end else None
    except (TypeError, ValueError):
        return None, '开发时间格式无效'
    if dev_start and dev_end < dev_start:
        return None, '开发结束时间不能早于开始时间'
    if progress < 0 or progress > 100:
        return None, '进度须在 0 到 100 之间'
    color = str(body.get('color') or '#4f8df7')
    if len(color) != 7 or not color.startswith('#') or any(c not in '0123456789abcdefABCDEF' for c in color[1:]):
        color = '#4f8df7'
    return {
        'name': name[:160],
        'owner': str(body.get('owner') or '').strip()[:80],
        'group_name': str(body.get('group_name') or '项目任务').strip()[:100] or '项目任务',
        'start_date': start,
        'end_date': end,
        'dev_start_date': dev_start,
        'dev_end_date': dev_end,
        'progress': progress,
        'color': color,
        'description': str(body.get('description') or '').strip()[:1000],
    }, None


@csrf_exempt
@require_http_methods(['GET', 'POST'])
@require_valid_token
def task_list_create(request):
    if request.method == 'GET':
        tasks = ZGanttTask.objects.all().order_by('start_date', 'id')
        return JsonResponse({'code': 0, 'data': [_serialize(item) for item in tasks]})
    body = _body(request)
    if body is None:
        return JsonResponse({'code': 400, 'message': '请求体格式错误'}, status=400)
    fields, error = _validated(body)
    if error:
        return JsonResponse({'code': 400, 'message': error}, status=400)
    task = ZGanttTask.objects.create(**fields)
    return JsonResponse({'code': 0, 'message': '创建成功', 'data': _serialize(task)})


@csrf_exempt
@require_http_methods(['PUT', 'DELETE'])
@require_valid_token
def task_detail(request, pk):
    try:
        task = ZGanttTask.objects.get(pk=pk)
    except ZGanttTask.DoesNotExist:
        return JsonResponse({'code': 404, 'message': '任务不存在'}, status=404)
    if request.method == 'DELETE':
        task.delete()
        return JsonResponse({'code': 0, 'message': '已删除'})
    body = _body(request)
    if body is None:
        return JsonResponse({'code': 400, 'message': '请求体格式错误'}, status=400)
    fields, error = _validated(body)
    if error:
        return JsonResponse({'code': 400, 'message': error}, status=400)
    for key, value in fields.items():
        setattr(task, key, value)
    task.save()
    return JsonResponse({'code': 0, 'message': '保存成功', 'data': _serialize(task)})
