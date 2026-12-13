import json
import logging

from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.http import JsonResponse

from apps.case_gen import case_edit, jobs, pipeline
from apps.case_govern.models import ZCaseGenAnalysis, ZCaseGenCorrection, ZCaseGovernCase
from apis.case_govern.views import _current_user_name
from apps.users.decorators import require_valid_token
from base_utils.time_base import format_datetime_utc8

logger = logging.getLogger('apis.case_gen')

MAX_REQUIREMENT_CHARS = 20000


def _parse_body(request):
    try:
        body = json.loads(request.body or b'{}')
    except json.JSONDecodeError:
        return None
    return body if isinstance(body, dict) else None


def _analysis_or_404(pk):
    return ZCaseGenAnalysis.objects.filter(pk=pk).first()


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def analyze(request):
    """提交需求分析：模块拆分 + 需求质检。结果停在待确认，确认后才生成测试点和用例。"""
    body = _parse_body(request)
    if body is None:
        return JsonResponse({'code': 400, 'message': '请求体格式错误'}, status=400)
    text = (body.get('requirement') or '').strip()
    if not text:
        return JsonResponse({'code': 400, 'message': '需求内容不能为空'}, status=400)
    if len(text) > MAX_REQUIREMENT_CHARS:
        return JsonResponse({'code': 400, 'message': f'需求内容超过 {MAX_REQUIREMENT_CHARS} 字符'}, status=400)
    name = ((body.get('name') or '').strip() or text.splitlines()[0][:40])[:128]
    job_id, analysis_id = jobs.start_analysis(name, text, creator=_current_user_name(request))
    return JsonResponse({'code': 0, 'message': '已提交需求分析', 'data': {'job_id': job_id, 'analysis_id': analysis_id}})


@require_http_methods(['GET'])
@require_valid_token
def analysis_detail(request, pk):
    """需求分析结果：模块拆分、质检问题、处理状态。"""
    record = _analysis_or_404(pk)
    if record is None:
        return JsonResponse({'code': 404, 'message': '分析记录不存在'}, status=404)
    if record.status == 'analyzing':
        return JsonResponse({'code': 0, 'message': 'running', 'data': {'analysis_id': record.id, 'status': 'analyzing'}})
    return JsonResponse({'code': 0, 'message': 'success', 'data': jobs.analysis_payload(record)})


@csrf_exempt
@require_http_methods(['PUT'])
@require_valid_token
def analysis_decisions(request, pk):
    """保存需求质检问题的处理方式。body: {"decisions": {"Q1": "已修正", ...}}。"""
    record = _analysis_or_404(pk)
    if record is None or record.status != 'pending':
        return JsonResponse({'code': 404, 'message': '分析记录不存在或不在待确认状态'}, status=404)
    body = _parse_body(request) or {}
    decisions = body.get('decisions') or {}
    if not isinstance(decisions, dict):
        return JsonResponse({'code': 400, 'message': 'decisions 格式错误'}, status=400)
    bad = [v for v in decisions.values() if v not in ('已修正', '忽略', '确认无误', '')]
    if bad:
        return JsonResponse({'code': 400, 'message': '处理方式仅支持：已修正 / 忽略 / 确认无误'}, status=400)
    all_done = jobs.save_decisions(record, decisions, operator=_current_user_name(request))
    return JsonResponse({'code': 0, 'message': '已保存', 'data': {'all_resolved': all_done}})


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def analysis_confirm(request, pk):
    """确认需求分析：所有质检问题都已处理后，开始生成测试点和用例。"""
    record = _analysis_or_404(pk)
    if record is None or record.status != 'pending':
        return JsonResponse({'code': 404, 'message': '分析记录不存在或不在待确认状态'}, status=404)
    issues = json.loads(record.issues_json or '[]')
    unresolved = [i['issue_id'] for i in issues if i.get('decision') not in ('已修正', '忽略', '确认无误')]
    if unresolved:
        return JsonResponse({'code': 400, 'message': f'还有 {len(unresolved)} 条质检问题未处理：{"、".join(unresolved)}'}, status=400)
    job_id = jobs.start_generate(record)
    return JsonResponse({'code': 0, 'message': '已开始生成测试点和用例', 'data': {'job_id': job_id}})


@require_http_methods(['GET'])
@require_valid_token
def job_status(request, job_id):
    """查询后台任务进度。status: running / done / failed。"""
    job = jobs.get(job_id)
    if job is None:
        return JsonResponse({'code': 404, 'message': '任务不存在或已过期'}, status=404)
    return JsonResponse({'code': 0, 'message': 'success', 'data': {
        'kind': job['kind'],
        'analysis_id': job['analysis_id'],
        'status': job['status'],
        'stage': job['stage'],
        'detail': job['detail'],
        'result': job['result'],
        'error': job['error'],
    }})


@require_http_methods(['GET'])
@require_valid_token
def draft_list(request):
    """草稿用例列表。"""
    drafts = ZCaseGovernCase.objects.filter(is_draft=True).order_by('-update_time', '-id')
    data = [{
        'id': c.id,
        'case_name': c.case_name,
        'creator': c.creator,
        'update_time': format_datetime_utc8(c.update_time),
    } for c in drafts]
    return JsonResponse({'code': 0, 'message': 'success', 'data': data})


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def draft_promote(request, pk):
    """草稿转正式用例。同名正式用例存在则覆盖其节点，转换后删除草稿。"""
    draft = ZCaseGovernCase.objects.filter(pk=pk, is_draft=True).first()
    if draft is None:
        return JsonResponse({'code': 404, 'message': '草稿不存在'}, status=404)
    formal = pipeline.promote_draft(draft)
    return JsonResponse({'code': 0, 'message': '已转为正式用例', 'data': {'id': formal.id, 'case_name': formal.case_name}})


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def correction_create(request):
    """记录一条人工修正。修正会在之后的生成中作为约束注入提示词。"""
    body = _parse_body(request)
    if body is None:
        return JsonResponse({'code': 400, 'message': '请求体格式错误'}, status=400)
    issue_type = (body.get('issue_type') or '').strip()[:64]
    original = (body.get('original_text') or '').strip()
    corrected = (body.get('corrected_text') or '').strip()
    if not issue_type or not original or not corrected:
        return JsonResponse({'code': 400, 'message': '问题类型、错误写法、正确写法均不能为空'}, status=400)
    row = ZCaseGenCorrection.objects.create(
        issue_type=issue_type, original_text=original, corrected_text=corrected,
        note=(body.get('note') or '').strip()[:512],
    )
    return JsonResponse({'code': 0, 'message': '已记录，下次生成时生效', 'data': {'id': row.id}})


@require_http_methods(['GET'])
@require_valid_token
def correction_list(request):
    """最近的人工修正记录。"""
    rows = ZCaseGenCorrection.objects.order_by('-id')[:50]
    data = [{
        'id': r.id,
        'issue_type': r.issue_type,
        'original_text': r.original_text,
        'corrected_text': r.corrected_text,
        'note': r.note,
        'create_time': format_datetime_utc8(r.create_time),
    } for r in rows]
    return JsonResponse({'code': 0, 'message': 'success', 'data': data})


def _get_draft(pk):
    return ZCaseGovernCase.objects.filter(pk=pk, is_draft=True).first()


@require_http_methods(['GET'])
@require_valid_token
def draft_cases(request, pk):
    """草稿下的全部用例。"""
    draft = _get_draft(pk)
    if draft is None:
        return JsonResponse({'code': 404, 'message': '草稿不存在'}, status=404)
    return JsonResponse({'code': 0, 'message': 'success', 'data': case_edit.list_cases(draft)})


@csrf_exempt
@require_http_methods(['PUT'])
@require_valid_token
def draft_case_update(request, pk, node_id):
    """保存单条用例的修改。"""
    draft = _get_draft(pk)
    node = case_edit.get_case_node(draft, node_id) if draft else None
    if node is None:
        return JsonResponse({'code': 404, 'message': '用例不存在'}, status=404)
    body = _parse_body(request)
    if body is None:
        return JsonResponse({'code': 400, 'message': '请求体格式错误'}, status=400)
    fields = {
        'title': body.get('title'),
        'priority': body.get('priority', 2),
        'type': (body.get('type') or '').strip(),
        'preconditions': body.get('preconditions') or [],
        'steps': body.get('steps') or [],
        'expect': body.get('expect') or '',
    }
    try:
        fields['priority'] = int(fields['priority'])
    except (TypeError, ValueError):
        return JsonResponse({'code': 400, 'message': '优先级须为 1/2/3'}, status=400)
    err = case_edit.validate_fields(fields)
    if err:
        return JsonResponse({'code': 400, 'message': err}, status=400)
    case_edit.save_case(node, fields)
    return JsonResponse({'code': 0, 'message': '已保存', 'data': case_edit._serialize(node, node.parent.title if node.parent else '')})


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def draft_case_rewrite(request, pk, node_id):
    """AI 局部重写：只返回建议内容，不落库；用户采用后再调用保存接口。"""
    draft = _get_draft(pk)
    node = case_edit.get_case_node(draft, node_id) if draft else None
    if node is None:
        return JsonResponse({'code': 404, 'message': '用例不存在'}, status=404)
    body = _parse_body(request)
    instruction = ((body or {}).get('instruction') or '').strip()
    if not instruction:
        return JsonResponse({'code': 400, 'message': '请填写修改意见'}, status=400)
    current = case_edit._serialize(node, node.parent.title if node.parent else '')
    try:
        proposed = case_edit.rewrite_case(current, current['group'], instruction)
    except (pipeline.GenerateError, RuntimeError) as e:
        logger.error('AI 局部重写失败: %s', e)
        return JsonResponse({'code': 500, 'message': str(e)}, status=500)
    return JsonResponse({'code': 0, 'message': '已生成建议，确认后再保存', 'data': {
        'proposed': proposed,
        'issues': case_edit.case_issues(proposed),
    }})


@require_http_methods(['GET'])
@require_valid_token
def pattern_list(request):
    """问题模式库：每个模式的级别、确认次数、文档数、撤销次数。"""
    from apps.case_govern.models import ZCaseGenIssuePattern
    rows = ZCaseGenIssuePattern.objects.order_by('code')
    data = [{
        'code': p.code, 'kind': p.kind, 'description': p.description, 'example': p.example,
        'level': p.level, 'confirm_count': p.confirm_count, 'doc_count': p.doc_count,
        'revoke_count': p.revoke_count,
    } for p in rows]
    return JsonResponse({'code': 0, 'message': 'success', 'data': data})


@csrf_exempt
@require_http_methods(['PUT'])
@require_valid_token
def analysis_requirement_update(request, pk, req_id):
    """人工修改一条需求（标题 / 原文 / 规则）。受影响的质检问题会被标记为需复核。"""
    record = _analysis_or_404(pk)
    if record is None or record.status != 'pending':
        return JsonResponse({'code': 404, 'message': '分析记录不存在或不在待确认状态'}, status=404)
    body = _parse_body(request)
    if body is None:
        return JsonResponse({'code': 400, 'message': '请求体格式错误'}, status=400)
    try:
        target, affected = jobs.edit_requirement(record, req_id, body)
    except ValueError as e:
        return JsonResponse({'code': 400, 'message': str(e)}, status=400)
    return JsonResponse({'code': 0, 'message': f'已保存，{affected} 条相关问题需复核', 'data': {
        'requirement': target, 'affected_issues': affected,
    }})
