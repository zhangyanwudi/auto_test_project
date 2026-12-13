"""需求 → 测试点 → 用例 → 自检 的生成流水线（多阶段调用，每步输出 JSON 并校验）。

- 模型调用走智能体网关（apps.ai_helper.gateway.call_agent_gateway），模型由 config/ai_helper_config.json 决定。
- 长需求按段切分分别解析；测试点和用例按批次生成，避免单次输出超过长度上限。
- 历史人工修正（z_case_gen_correction）会注入到生成提示词中，约束模型避免同类错误。
- 自检分两层：程序化检查（覆盖、缺失字段、不可判定的预期结果）和模型自检（遗漏、矛盾）。
- 生成结果保存为草稿用例（is_draft=1），人工确认后再转为正式用例。
"""
import json
import logging
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

from django.db import transaction

from apps.ai_helper.gateway import OutputTruncatedError, call_agent_gateway
from apps.case_govern.models import ZCaseGenCorrection, ZCaseGovernCase, ZCaseGovernCaseNode

logger = logging.getLogger('apps.case_gen')

DRAFT_MODULE = 'AI草稿'
UNGROUPED = '未关联需求'
CHUNK_CHARS = 4000          # 需求按段切分的最大字符数
REQ_BATCH_SIZE = 10         # 每次为多少个需求条目生成测试点
BATCH_SIZE = 10             # 每次为多少个测试点生成用例
OUTPUT_TOKENS = 8000        # 单次生成的输出上限
CORRECTION_LIMIT = 20       # 注入提示词的历史修正条数
VAGUE_WORDS = ('显示正常', '正常显示', '显示正确', '正确显示', '正常', '正确', '合理', '适当')
PRIORITY_LABEL = {1: 'P1', 2: 'P2', 3: 'P3'}


MODULE_WORKERS = 4          # 模块之间的并发数（同一模块内的批次仍串行）


def _report(progress, stage, detail=''):
    if progress:
        progress(stage, detail)


def _run_modules(groups, fn, progress, stage):
    """按模块并行执行 fn(module, items)，结果按模块原顺序返回。任一模块失败则取消未开始的任务并抛出。"""
    results = [None] * len(groups)
    ex = ThreadPoolExecutor(max_workers=MODULE_WORKERS)
    try:
        futs = {ex.submit(fn, m, items): i for i, (m, items) in enumerate(groups)}
        done = 0
        for f in as_completed(futs):
            results[futs[f]] = f.result()
            done += 1
            _report(progress, stage, f'已完成 {done}/{len(groups)} 个模块')
    except BaseException:
        ex.shutdown(wait=False, cancel_futures=True)
        raise
    ex.shutdown(wait=True)
    return results


class GenerateError(RuntimeError):
    """生成失败（模型无输出、JSON 不完整或格式不对、未解析出需求等）。"""


def _ask(prompt, stage=''):
    try:
        reply = call_agent_gateway([{'role': 'user', 'content': prompt}], max_tokens=OUTPUT_TOKENS)
    except OutputTruncatedError:
        raise
    except RuntimeError as e:
        raise GenerateError(f'{stage}：{e}' if stage else str(e))
    if not reply or not str(reply).strip():
        raise GenerateError(f'{stage}：模型未返回内容' if stage else '模型未返回内容')
    return str(reply)


def _run_batch(items, build_prompt, parse_items, stage):
    """对一批输入调用模型。输出被截断时把批次对半拆开重试，直到能完成或只剩一条。

    build_prompt(batch) -> prompt；parse_items(obj) -> list。返回合并后的结果列表。
    """
    try:
        reply = _ask(build_prompt(items), stage)
    except OutputTruncatedError:
        if len(items) <= 1:
            raise GenerateError(f'{stage}：单条输出仍超过长度上限，请把该需求拆成更小的段落后重试')
        half = (len(items) + 1) // 2
        logger.info('%s 输出截断，批次拆分为 %d + %d 重试', stage, half, len(items) - half)
        return (_run_batch(items[:half], build_prompt, parse_items, stage)
                + _run_batch(items[half:], build_prompt, parse_items, stage))
    return parse_items(_parse_json(reply))


def _parse_json(text):
    """取出输出中最外层的 JSON。外层不完整时直接报错，不再截取内部片段，避免把子对象误当成结果。"""
    s = re.sub(r'^```(?:json)?\s*|\s*```$', '', text.strip())
    start = next((i for i, ch in enumerate(s) if ch in '[{'), None)
    if start is None:
        raise GenerateError('模型输出中没有 JSON')
    try:
        obj, _ = json.JSONDecoder().raw_decode(s[start:])
    except json.JSONDecodeError:
        raise GenerateError('模型输出的 JSON 不完整（可能超出输出长度），请缩短需求后重试')
    return obj


def _as_list(obj):
    """期望得到数组。若模型包了一层对象（如 {"items": [...]}），且只有一个数组字段，则取出该数组。"""
    if isinstance(obj, dict):
        lists = [v for v in obj.values() if isinstance(v, list)]
        if len(lists) == 1:
            return lists[0]
    if not isinstance(obj, list):
        raise GenerateError('模型输出的 JSON 不是数组')
    return obj


def _str_list(value):
    if not isinstance(value, list):
        return []
    return [str(x).strip() for x in value if str(x).strip()]


def _chunk_text(text, limit=CHUNK_CHARS):
    """按行切分需求文本，每段不超过 limit 字符。超长单行按字符硬切。"""
    chunks, cur = [], ''
    for line in text.splitlines(keepends=True):
        while len(line) > limit:
            if cur:
                chunks.append(cur)
                cur = ''
            chunks.append(line[:limit])
            line = line[limit:]
        if cur and len(cur) + len(line) > limit:
            chunks.append(cur)
            cur = ''
        cur += line
    if cur.strip():
        chunks.append(cur)
    return [c for c in chunks if c.strip()]


def _correction_hint():
    """把最近的人工修正整理成提示词约束。没有修正记录时返回空串。"""
    rows = list(ZCaseGenCorrection.objects.order_by('-id')[:CORRECTION_LIMIT])
    if not rows:
        return ''
    lines = []
    for r in rows:
        line = f'- [{r.issue_type}] 错误写法：{r.original_text}；正确写法：{r.corrected_text}'
        if r.note:
            line += f'（{r.note}）'
        lines.append(line)
    return '\n\n历史人工修正（本次生成必须避免同类错误）：\n' + '\n'.join(lines)


UNCLASSIFIED_MODULE = '未分类'


def _group_by_module(items):
    """按出现顺序把条目按 module 分组，返回 [(模块名, [条目...]), ...]。"""
    order, groups = [], {}
    for it in items:
        m = it.get('module') or UNCLASSIFIED_MODULE
        if m not in groups:
            groups[m] = []
            order.append(m)
        groups[m].append(it)
    return [(m, groups[m]) for m in order]


def parse_requirement(text, progress=None):
    """阶段一：需求解析。每条需求标注所属模块；长需求分段顺序解析，段间复用已出现的模块名。"""
    known = []

    def build(chunks):
        names = '、'.join(known) if known else '（暂无）'
        return (
            '你是资深测试分析师。把下面的需求片段拆解为结构化条目。'
            '仅返回 JSON 数组，每项为 {"module":"所属功能模块","title":"功能点名称",'
            '"text":"需求原文片段（逐字摘录，不改写）","rules":["业务规则、字段校验、状态流转等，一条一项"],'
            '"roles":["涉及角色"],"preconditions":["前置条件"]}。'
            '模块按功能域划分，如「登录」「视频列表」「批量导入」；同一功能域使用同一名称。'
            f'已出现的模块名（优先复用）：{names}。'
            '只拆解片段中明确写出的内容，不得添加需求中没有的功能。不要输出其它文字。'
            + _correction_hint() + '\n\n需求片段：\n' + '\n'.join(chunks)
        )

    def parse(obj):
        out = []
        for it in _as_list(obj):
            if not isinstance(it, dict):
                continue
            out.append({
                'module': str(it.get('module') or '').strip() or UNCLASSIFIED_MODULE,
                'title': str(it.get('title') or '').strip(),
                'text': str(it.get('text') or '').strip(),
                'rules': _str_list(it.get('rules')),
                'roles': _str_list(it.get('roles')),
                'preconditions': _str_list(it.get('preconditions')),
            })
        return out

    chunks = _chunk_text(text)
    reqs = []
    for i, chunk in enumerate(chunks, 1):
        _report(progress, '需求解析', f'第 {i}/{len(chunks)} 段')
        part = _run_batch([chunk], build, parse, '需求解析')
        reqs += part
        for r in part:
            if r['module'] not in known:
                known.append(r['module'])
    if not reqs:
        raise GenerateError('需求解析：未解析出需求条目')
    for i, r in enumerate(reqs, 1):
        r['req_id'] = f'R{i}'
        r['title'] = r['title'] or f'功能点{i}'
    return reqs


def _parse_points(obj):
    out = []
    for it in _as_list(obj):
        if isinstance(it, dict) and str(it.get('title') or '').strip():
            out.append({
                'title': str(it['title']).strip(),
                'type': str(it.get('type') or '功能').strip(),
                'req_ids': _str_list(it.get('req_ids')),
            })
    return out


def gen_points(reqs, progress=None):
    """阶段二：按模块并行生成测试点。模块内分批串行，测试点编号 P1, P2, ... 按模块顺序全局递增。"""
    def for_module(module, mreqs):
        def build(batch):
            return (
                f'当前模块：{module}。根据该模块的结构化需求列出测试点。'
                '维度包括：功能、边界值、异常、权限、状态流转、兼容性、性能。与需求无关的维度不要生成。'
                '仅返回 JSON 数组，每项为 {"title":"测试点描述，写清输入条件和期望行为",'
                '"type":"功能|边界|异常|权限|状态|兼容性|性能","req_ids":["R1"]}。'
                '每个测试点必须关联至少一个 req_id，且只能使用本模块的 req_id，不得编造需求外的功能。不要输出其它文字。'
                + _correction_hint() + '\n\n结构化需求：\n' + json.dumps(batch, ensure_ascii=False)
            )
        out = []
        for start in range(0, len(mreqs), REQ_BATCH_SIZE):
            items = _run_batch(mreqs[start:start + REQ_BATCH_SIZE], build, _parse_points, '测试点生成')
            out += [dict(p, module=module) for p in items]
        return out

    per_module = _run_modules(_group_by_module(reqs), for_module, progress, '测试点生成')
    raw = [p for group in per_module for p in group]
    if not raw:
        raise GenerateError('测试点生成：未生成任何测试点')
    return [dict(p, point_id=f'P{i}') for i, p in enumerate(raw, 1)]


def _parse_cases(obj):
    out = []
    for it in _as_list(obj):
        if not isinstance(it, dict) or not str(it.get('title') or '').strip():
            continue
        try:
            priority = int(it.get('priority') or 2)
        except (TypeError, ValueError):
            priority = 2
        out.append({
            'point_id': str(it.get('point_id') or '').strip(),
            'title': str(it['title']).strip(),
            'priority': priority if priority in (1, 2, 3) else 2,
            'preconditions': _str_list(it.get('preconditions')),
            'steps': _str_list(it.get('steps')),
            'expect': str(it.get('expect') or '').strip(),
        })
    return out


def gen_cases(points, reqs, progress=None):
    """阶段三：按模块并行生成用例。每个测试点展开为一条用例，模块内分批串行。"""
    req_index = {r['req_id']: r for r in reqs}

    def for_module(module, mpoints):
        def build(batch):
            related = {}
            for p in batch:
                for rid in p['req_ids']:
                    if rid in req_index:
                        related[rid] = req_index[rid]
            return (
                f'当前模块：{module}。为每个测试点设计一条用例。仅返回 JSON 数组，每项为 '
                '{"point_id":"P1","title":"用例标题","priority":1,"preconditions":["前置条件"],'
                '"steps":["具体的操作步骤"],"expect":"可判定的预期结果"}。'
                'priority 取值 1 高、2 中、3 低。每条用例只验证一个测试点。'
                '预期结果必须依据需求且可判定，不得写「正常」「正确」「合理」这类模糊描述。'
                '不要输出其它文字。'
                + _correction_hint() + '\n\n测试点：\n' + json.dumps(batch, ensure_ascii=False)
                + '\n\n相关需求：\n' + json.dumps(list(related.values()), ensure_ascii=False)
            )
        out = []
        for start in range(0, len(mpoints), BATCH_SIZE):
            out += _run_batch(mpoints[start:start + BATCH_SIZE], build, _parse_cases, '用例生成')
        return out

    per_module = _run_modules(_group_by_module(points), for_module, progress, '用例生成')
    return [c for group in per_module for c in group]


def _program_checks(reqs, points, cases):
    """程序化检查：不依赖模型，覆盖关系和字段完整性。"""
    issues = []
    point_index = {p['point_id']: p for p in points}
    covered = {rid for p in points for rid in p['req_ids']}
    for r in reqs:
        if r['req_id'] not in covered:
            issues.append(f"需求 {r['req_id']}「{r['title']}」没有对应测试点")
    for p in points:
        if not p['req_ids']:
            issues.append(f"测试点 {p['point_id']}「{p['title']}」未关联需求")
    case_points = {c['point_id'] for c in cases}
    for p in points:
        if p['point_id'] not in case_points:
            issues.append(f"测试点 {p['point_id']}「{p['title']}」没有对应用例")
    for c in cases:
        if c['point_id'] not in point_index:
            issues.append(f"用例「{c['title']}」关联的测试点 {c['point_id']} 不存在")
        if not c['steps']:
            issues.append(f"用例「{c['title']}」缺少操作步骤")
        if not c['expect']:
            issues.append(f"用例「{c['title']}」缺少预期结果")
        elif len(c['expect']) < 15 and any(w in c['expect'] for w in VAGUE_WORDS):
            issues.append(f"用例「{c['title']}」的预期结果不可判定：{c['expect']}")
    for title, n in Counter(c['title'] for c in cases).items():
        if n > 1:
            issues.append(f"用例标题重复 {n} 次：{title}")
    return issues


def _model_check(reqs, points, cases):
    """模型自检：遗漏规则、矛盾。失败不影响草稿生成，只记为一条问题。"""
    try:
        prompt = (
            '检查下面的测试用例是否存在以下问题：遗漏需求中的规则、重复用例、预期结果与需求矛盾。'
            '仅返回 JSON 数组，每项为一句话描述一个问题；没有问题则返回 []。不要输出其它文字。\n\n'
            '需求：\n' + json.dumps(reqs, ensure_ascii=False) + '\n\n'
            '测试点：\n' + json.dumps(points, ensure_ascii=False) + '\n\n'
            '用例：\n' + json.dumps(cases, ensure_ascii=False)
        )
        return [str(x).strip() for x in _as_list(_parse_json(_ask(prompt, '模型自检'))) if str(x).strip()]
    except (GenerateError, RuntimeError) as e:
        logger.warning('LLM 自检未完成: %s', e)
        return [f'模型自检未完成：{e}']


def self_check(reqs, points, cases):
    """阶段四：程序化检查 + 模型自检，返回问题文本列表。"""
    return _program_checks(reqs, points, cases) + _model_check(reqs, points, cases)


def generate(text, progress=None):
    """依次执行四个阶段，返回结构化结果。progress(stage, detail) 用于报告进度。"""
    reqs = parse_requirement(text, progress)
    points = gen_points(reqs, progress)
    cases = gen_cases(points, reqs, progress)
    _report(progress, '模型自检', '')
    issues = self_check(reqs, points, cases)
    return {'reqs': reqs, 'points': points, 'cases': cases, 'issues': issues}


def _write_tree(case, root, result):
    """思维导图结构：模块 → 需求分组 → 用例 → 前置条件 / 步骤 / 预期结果；末尾为自检结果。"""
    reqs, points, cases, issues = result['reqs'], result['points'], result['cases'], result['issues']
    point_index = {p['point_id']: p for p in points}
    group_nodes = {}
    module_count = 0
    for module, mreqs in _group_by_module(reqs):
        mnode = ZCaseGovernCaseNode.objects.create(
            case=case, parent=root, node_type='module', title=module, sort_order=module_count,
        )
        module_count += 1
        for i, r in enumerate(mreqs):
            group_nodes[r['req_id']] = ZCaseGovernCaseNode.objects.create(
                case=case, parent=mnode, node_type='module',
                title=f"{r['req_id']} {r['title']}", sort_order=i,
            )
    other_node = None
    next_order = {}
    for c in cases:
        point = point_index.get(c['point_id'])
        req_ids = point['req_ids'] if point else []
        parent = next((group_nodes[rid] for rid in req_ids if rid in group_nodes), None)
        if parent is None:
            if other_node is None:
                other_node = ZCaseGovernCaseNode.objects.create(
                    case=case, parent=root, node_type='module', title=UNGROUPED, sort_order=module_count,
                )
                module_count += 1
            parent = other_node
        order = next_order.get(parent.id, 0)
        next_order[parent.id] = order + 1
        type_tag = f"[{point['type']}] " if point else ''
        case_node = ZCaseGovernCaseNode.objects.create(
            case=case, parent=parent, node_type='case',
            title=f"{PRIORITY_LABEL[c['priority']]} {type_tag}{c['title']}", sort_order=order,
        )
        for k, text in enumerate(c['preconditions']):
            ZCaseGovernCaseNode.objects.create(
                case=case, parent=case_node, node_type='precondition', title=text, sort_order=k,
            )
        for k, text in enumerate(c['steps']):
            ZCaseGovernCaseNode.objects.create(
                case=case, parent=case_node, node_type='step', title=text, sort_order=k,
            )
        if c['expect']:
            ZCaseGovernCaseNode.objects.create(
                case=case, parent=case_node, node_type='expect', title=c['expect'], sort_order=0,
            )

    check_node = ZCaseGovernCaseNode.objects.create(
        case=case, parent=root, node_type='module', title='自检结果', sort_order=module_count + 1,
    )
    for k, text in enumerate(issues or ['未发现遗漏、重复或矛盾']):
        ZCaseGovernCaseNode.objects.create(
            case=case, parent=check_node, node_type='result', title=text, sort_order=k,
        )


def save_draft(case_name, result, creator=''):
    """把生成结果保存为草稿用例。同名草稿会被覆盖（清空原节点后重写）。"""
    with transaction.atomic():
        case = ZCaseGovernCase.objects.filter(
            case_name=case_name, module=DRAFT_MODULE, is_draft=True,
        ).first()
        if case is None:
            case = ZCaseGovernCase.objects.create(
                case_name=case_name, module=DRAFT_MODULE, is_draft=True, creator=creator,
                description='AI 生成的草稿，待人工确认后转为正式用例',
            )
            root = ZCaseGovernCaseNode.objects.create(
                case=case, parent=None, node_type='module', title=case_name, sort_order=0,
            )
        else:
            root = ZCaseGovernCaseNode.objects.filter(case=case, parent=None).order_by('sort_order', 'id').first()
            if root is None:
                root = ZCaseGovernCaseNode.objects.create(
                    case=case, parent=None, node_type='module', title=case_name, sort_order=0,
                )
            else:
                ZCaseGovernCaseNode.objects.filter(case=case, parent=root).delete()
            case.save(update_fields=['update_time'])
        _write_tree(case, root, result)
    return case


def _copy_children(src_parent, dst_case, dst_parent):
    for node in ZCaseGovernCaseNode.objects.filter(parent=src_parent).order_by('sort_order', 'id'):
        new_node = ZCaseGovernCaseNode.objects.create(
            case=dst_case, parent=dst_parent, node_type=node.node_type,
            title=node.title, sort_order=node.sort_order,
        )
        _copy_children(node, dst_case, new_node)


def promote_draft(draft):
    """草稿转正式：同名正式用例存在则覆盖其节点（保留正式用例本身），否则新建。转换后删除草稿。"""
    with transaction.atomic():
        formal = ZCaseGovernCase.objects.filter(
            case_name=draft.case_name, is_draft=False,
        ).order_by('-update_time', '-id').first()
        draft_root = ZCaseGovernCaseNode.objects.filter(case=draft, parent=None).order_by('sort_order', 'id').first()
        if formal is None:
            formal = ZCaseGovernCase.objects.create(
                case_name=draft.case_name, module='', is_draft=False, creator=draft.creator,
                description=draft.description,
            )
            root = ZCaseGovernCaseNode.objects.create(
                case=formal, parent=None, node_type='module', title=draft.case_name, sort_order=0,
            )
        else:
            root = ZCaseGovernCaseNode.objects.filter(case=formal, parent=None).order_by('sort_order', 'id').first()
            if root is None:
                root = ZCaseGovernCaseNode.objects.create(
                    case=formal, parent=None, node_type='module', title=draft.case_name, sort_order=0,
                )
            else:
                ZCaseGovernCaseNode.objects.filter(case=formal, parent=root).delete()
            formal.save(update_fields=['update_time'])
        if draft_root is not None:
            _copy_children(draft_root, formal, root)
        draft.delete()
    return formal
