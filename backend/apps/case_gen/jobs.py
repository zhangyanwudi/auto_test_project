"""AI 生成用例的后台任务。

两段式流程：
1. 分析（analyze）：模块拆分 + 需求质检。结果写入 ZCaseGenAnalysis，状态为 pending（待确认）。
2. 生成（generate）：仅在分析记录全部确认后启动，生成测试点、用例并保存为草稿。

任务进度保存在内存中：服务重启后进行中的任务会丢失，但分析记录和已保存的草稿不受影响。
"""
import json
import logging
import threading
import time
import uuid

from django.db import close_old_connections

from apps.case_gen import analysis, patterns, pipeline
from apps.case_govern.models import ZCaseGenAnalysis

logger = logging.getLogger('apps.case_gen')

_LOCK = threading.Lock()
_JOBS = {}
_MAX_JOBS = 50


def _prune_locked():
    if len(_JOBS) <= _MAX_JOBS:
        return
    finished = sorted((j for j in _JOBS.values() if j['status'] in ('done', 'failed', 'pending')),
                      key=lambda j: j['updated_at'])
    for j in finished[: len(_JOBS) - _MAX_JOBS]:
        _JOBS.pop(j['id'], None)


def _new_job(kind, analysis_id=None):
    job_id = uuid.uuid4().hex
    now = time.time()
    with _LOCK:
        _JOBS[job_id] = {
            'id': job_id, 'kind': kind, 'analysis_id': analysis_id,
            'status': 'running', 'stage': '准备中', 'detail': '',
            'result': None, 'error': None,
            'created_at': now, 'updated_at': now,
        }
        _prune_locked()
    return job_id


def _update(job_id, **fields):
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return
        job.update(fields)
        job['updated_at'] = time.time()


def _progress_cb(job_id):
    def cb(stage, detail):
        _update(job_id, stage=stage, detail=detail)
    return cb


def _spawn(target, *args):
    def runner():
        try:
            target(*args)
        finally:
            close_old_connections()
    threading.Thread(target=runner, daemon=True).start()


# ---------- 分析 ----------

def start_analysis(name, text, creator=''):
    """创建分析任务：模块拆分 + 需求质检，结果停在待确认状态。"""
    record = ZCaseGenAnalysis.objects.create(
        name=name, requirement=text, status='analyzing', creator=creator,
    )
    job_id = _new_job('analyze', analysis_id=record.id)
    _spawn(_run_analysis, job_id, record.id)
    return job_id, record.id


def _run_analysis(job_id, record_id):
    record = ZCaseGenAnalysis.objects.get(pk=record_id)
    try:
        _update(job_id, stage='需求解析', detail='')
        reqs = pipeline.parse_requirement(record.requirement, progress=_progress_cb(job_id))
        _update(job_id, stage='模块归并', detail=f'{len(reqs)} 条需求')
        reqs = analysis.merge_modules(reqs)
        _update(job_id, stage='需求质检', detail=f'共 {len(reqs)} 条需求')
        issues = analysis.review_requirements(reqs)
        issues = analysis.attach_modules(issues, reqs)
        _update(job_id, stage='问题归类', detail=f'{len(issues)} 条问题')
        issues = patterns.classify(issues)
        issues = patterns.apply_auto(issues)
        for it in issues:
            if it.get('auto_skipped'):
                it['decision'] = '忽略'
        record.reqs_json = json.dumps(reqs, ensure_ascii=False)
        record.issues_json = json.dumps(issues, ensure_ascii=False)
        record.status = 'pending'
        record.error = ''
        record.save()
        _update(job_id, status='done', stage='待确认', detail='', result=_analysis_payload(record))
    except pipeline.GenerateError as e:
        logger.error('需求分析失败: %s', e)
        _fail_analysis(job_id, record, str(e))
    except Exception as e:
        logger.exception('需求分析异常')
        _fail_analysis(job_id, record, f'分析异常：{e}')


def _fail_analysis(job_id, record, msg):
    record.status = 'failed'
    record.error = msg[:512]
    record.save(update_fields=['status', 'error', 'update_time'])
    _update(job_id, status='failed', error=msg)


def analysis_payload(record):
    return _analysis_payload(record)


def _analysis_payload(record):
    reqs = json.loads(record.reqs_json or '[]')
    issues = json.loads(record.issues_json or '[]')
    return {
        'analysis_id': record.id,
        'name': record.name,
        'status': record.status,
        'module_tree': analysis.module_tree(reqs),
        'reqs': reqs,
        'issues': issues,
        'pending_count': sum(1 for i in issues if i.get('decision') not in analysis.VALID_DECISIONS),
    }


def save_decisions(record, decisions, operator=''):
    """保存每条质检问题的处理方式。decisions: {issue_id: decision}。返回是否全部处理。

    人工「忽略 / 确认无误」计入模式确认次数；撤销自动忽略（decision 为空）让模式降级。
    """
    issues = json.loads(record.issues_json or '[]')
    ids = {i['issue_id'] for i in issues}
    for issue_id, decision in decisions.items():
        if issue_id not in ids:
            continue
        if decision == '' :
            for i in issues:
                if i['issue_id'] == issue_id and i.get('auto_skipped'):
                    patterns.record_revoke(i, record.id, operator)
                    i['auto_skipped'] = False
                    i['decision'] = ''
            continue
        if decision not in analysis.VALID_DECISIONS:
            continue
        for i in issues:
            if i['issue_id'] == issue_id:
                i['decision'] = decision
                if not i.get('auto_skipped'):
                    patterns.record_decision(i, decision, record.id, operator)
    record.issues_json = json.dumps(issues, ensure_ascii=False)
    record.save(update_fields=['issues_json', 'update_time'])
    return analysis.all_resolved(issues)


EDITABLE_REQ_FIELDS = ('title', 'text', 'rules')


def edit_requirement(record, req_id, fields):
    """人工修改一条需求的标题、原文或规则。req_id 不可改。

    修改后，引用该需求的质检问题标记为 needs_review=True（需复核），并撤销其已有处理结果，
    由人重新确认是否仍然有效。返回 (更新后的需求, 受影响的问题数)。
    """
    reqs = json.loads(record.reqs_json or '[]')
    target = next((r for r in reqs if r['req_id'] == req_id), None)
    if target is None:
        raise ValueError('需求不存在')
    changed = False
    for key in EDITABLE_REQ_FIELDS:
        if key not in fields:
            continue
        value = fields[key]
        if key == 'rules':
            value = [str(x).strip() for x in (value or []) if str(x).strip()]
        else:
            value = str(value or '').strip()
        if key == 'title' and not value:
            raise ValueError('需求标题不能为空')
        if target.get(key) != value:
            target[key] = value
            changed = True

    affected = 0
    if changed:
        issues = json.loads(record.issues_json or '[]')
        for i in issues:
            if req_id in i.get('req_ids', []):
                i['needs_review'] = True
                i['decision'] = ''
                i['auto_skipped'] = False
                affected += 1
        record.issues_json = json.dumps(issues, ensure_ascii=False)
        record.reqs_json = json.dumps(reqs, ensure_ascii=False)
        record.save(update_fields=['reqs_json', 'issues_json', 'update_time'])
    return target, affected


# ---------- 生成（确认后） ----------

def start_generate(record):
    """分析已确认：生成测试点和用例，保存为草稿。"""
    job_id = _new_job('generate', analysis_id=record.id)
    _spawn(_run_generate, job_id, record.id)
    return job_id


def _run_generate(job_id, record_id):
    from apps.case_gen.pipeline import save_draft
    record = ZCaseGenAnalysis.objects.get(pk=record_id)
    try:
        reqs = json.loads(record.reqs_json or '[]')
        cb = _progress_cb(job_id)
        points = pipeline.gen_points(reqs, cb)
        cases = pipeline.gen_cases(points, reqs, cb)
        _update(job_id, stage='模型自检', detail='')
        issues = pipeline.self_check(reqs, points, cases)
        # 已处理的需求质检问题也写进草稿，便于后续查看
        qa = json.loads(record.issues_json or '[]')
        result = {'reqs': reqs, 'points': points, 'cases': cases,
                  'issues': issues, 'requirement_issues': qa}
        _update(job_id, stage='保存草稿', detail='')
        case = save_draft(record.name or reqs[0]['title'], result, creator=record.creator)
        record.status = 'confirmed'
        record.save(update_fields=['status', 'update_time'])
        _update(job_id, status='done', stage='完成', detail='', result={
            'id': case.id,
            'case_name': case.case_name,
            'requirement_count': len(reqs),
            'point_count': len(points),
            'case_count': len(cases),
            'issues': issues,
        })
    except pipeline.GenerateError as e:
        logger.error('生成用例失败: %s', e)
        _update(job_id, status='failed', error=str(e))
    except Exception as e:
        logger.exception('生成用例异常')
        _update(job_id, status='failed', error=f'生成异常：{e}')


# ---------- 查询 ----------

def get(job_id):
    with _LOCK:
        job = _JOBS.get(job_id)
        return dict(job) if job else None
