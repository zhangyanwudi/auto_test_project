"""需求质检问题模式库：把每条质检问题归到稳定的模式编号，按人工确认积累决定是否自动处理。

规则（由程序强制，不交给模型）：
- 类别为「矛盾」的模式永远询问，不会自动忽略。
- 升级为自动忽略：确认次数 >= AUTO_MIN_CONFIRMS，且确认来自 >= AUTO_MIN_DOCS 份不同文档。
- 自动忽略被撤销一次：立即降回询问，并清零确认计数，重新积累。
- 模型只负责归类；归到不存在的编号视为新模式。
"""
import json
import logging

from apps.case_gen import pipeline
from apps.case_govern.models import ZCaseGenIssuePattern, ZCaseGenIssuePatternLog

logger = logging.getLogger('apps.case_gen')

AUTO_MIN_CONFIRMS = 3
AUTO_MIN_DOCS = 2
SYSTEM = 'system'
NEVER_AUTO_KINDS = ('矛盾',)
MAX_PATTERNS_IN_PROMPT = 200


def _source_docs(p):
    return {x for x in (p.source_docs or '').split(',') if x}


def can_auto(p):
    """模式能否自动忽略。仅依据程序规则，不依据模型意见。"""
    if p.kind in NEVER_AUTO_KINDS:
        return False
    return p.confirm_count >= AUTO_MIN_CONFIRMS and p.doc_count >= AUTO_MIN_DOCS


def _log(code, action, analysis_id=None, summary='', operator=SYSTEM):
    ZCaseGenIssuePatternLog.objects.create(
        pattern_code=code, analysis_id=analysis_id, action=action,
        issue_summary=(summary or '')[:512], operator=operator,
    )


def _next_code():
    last = ZCaseGenIssuePattern.objects.order_by('-id').first()
    n = int(last.code.split('-')[1]) + 1 if last else 1
    return f'P-{n:03d}'


def classify(issues):
    """把本次质检问题归到模式库。模型只返回编号或 null；程序校验编号存在，不存在则新建模式。

    返回 issues，每条增加 pattern_code 字段。
    """
    patterns = list(ZCaseGenIssuePattern.objects.order_by('code')[:MAX_PATTERNS_IN_PROMPT])
    if not issues:
        return issues
    if patterns:
        catalog = '\n'.join(f'{p.code} [{p.kind}] {p.description}' for p in patterns)
        for it in issues:
            try:
                reply = pipeline._ask(
                    '把「问题」归入下面的「问题模式」之一：同一类缺陷（如术语未定义、同一取值多处不一致、'
                    '边界未说明）即归入同一模式，只看缺陷类型，不看具体业务词。'
                    '没有合适的模式则返回 null。仅返回 JSON 对象 {"pattern": "P-001" 或 null}。不要输出其它文字。\n\n'
                    f'问题模式：\n{catalog}\n\n问题：'
                    + json.dumps({'kind': it['kind'], 'summary': it['summary']}, ensure_ascii=False),
                    '问题归类',
                )
                obj = pipeline._parse_json(reply)
                code = obj.get('pattern') if isinstance(obj, dict) else None
            except (pipeline.GenerateError, RuntimeError) as e:
                logger.warning('问题归类失败，按新模式处理: %s', e)
                code = None
            it['pattern_code'] = code if code and any(p.code == code and p.kind == it['kind'] for p in patterns) else ''
    else:
        for it in issues:
            it['pattern_code'] = ''

    # 没有归到已有模式的，新建模式（同类别、同摘要只建一次）
    for it in issues:
        if it['pattern_code']:
            continue
        exist = ZCaseGenIssuePattern.objects.filter(kind=it['kind'], example=it['summary'][:512]).first()
        if exist is None:
            exist = ZCaseGenIssuePattern.objects.create(
                code=_next_code(), kind=it['kind'], description=it['summary'][:255],
                example=it['summary'][:512], level=ZCaseGenIssuePattern.LEVEL_ASK,
            )
            _log(exist.code, 'new', summary=it['summary'])
        it['pattern_code'] = exist.code
    return issues


def apply_auto(issues):
    """按模式级别自动处理：可自动的模式直接标记为自动忽略，并写日志。"""
    cache = {}
    for it in issues:
        code = it.get('pattern_code')
        if not code:
            continue
        p = cache.get(code) or ZCaseGenIssuePattern.objects.filter(code=code).first()
        cache[code] = p
        if p is None:
            continue
        it.setdefault('auto_skipped', False)
        if p.level == ZCaseGenIssuePattern.LEVEL_AUTO and can_auto(p):
            it['auto_skipped'] = True
            it['decision'] = '忽略'
            _log(code, 'auto_skip', summary=it['summary'])
    return issues


def record_decision(issue, decision, analysis_id, operator):
    """人工判定后累计计数。仅「忽略」「确认无误」计入；「已修正」不计入（需求已改，问题不应再现）。"""
    code = issue.get('pattern_code')
    if not code or decision not in ('忽略', '确认无误'):
        return
    p = ZCaseGenIssuePattern.objects.filter(code=code).first()
    if p is None:
        return
    p.confirm_count += 1
    docs = _source_docs(p)
    docs.add(str(analysis_id))
    p.source_docs = ','.join(sorted(docs))
    p.doc_count = len(docs)
    before = p.level
    if before == ZCaseGenIssuePattern.LEVEL_ASK and can_auto(p):
        p.level = ZCaseGenIssuePattern.LEVEL_AUTO
    p.save()
    _log(code, 'confirm', analysis_id, issue['summary'], operator)
    if before != p.level:
        _log(code, 'promote', analysis_id, issue['summary'], SYSTEM)


def record_revoke(issue, analysis_id, operator):
    """撤销自动忽略：降回询问，并清零计数重新积累。"""
    code = issue.get('pattern_code')
    if not code:
        return
    p = ZCaseGenIssuePattern.objects.filter(code=code).first()
    if p is None:
        return
    p.revoke_count += 1
    p.level = ZCaseGenIssuePattern.LEVEL_ASK
    p.confirm_count = 0
    p.doc_count = 0
    p.source_docs = ''
    p.save()
    _log(code, 'revoke', analysis_id, issue['summary'], operator)
    _log(code, 'demote', analysis_id, issue['summary'], SYSTEM)
