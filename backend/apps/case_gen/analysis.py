"""需求分析阶段：模块拆分 + 需求质检。确认后才进入测试点和用例生成。

质检结果是给人看的问题清单（矛盾、重复或歧义、缺失或不可执行），每条问题引用具体需求编号。
用户可对每条问题标记处理方式，全部处理后才能继续生成。
"""
import json
import logging

from apps.case_gen import pipeline

logger = logging.getLogger('apps.case_gen')

ISSUE_KINDS = ('矛盾', '重复或歧义', '缺失或不可执行')
VALID_DECISIONS = ('已修正', '忽略', '确认无误')


def _issue_prompt(reqs):
    return (
        '你是资深需求分析师。检查下面的结构化需求，找出需求本身的问题，不要生成测试用例。'
        '问题只分三类：'
        '「矛盾」指两条需求相互冲突（如同一状态的取值不一致、同一规则的数值不同）；'
        '「重复或歧义」指同一规则描述了多次且可能不一致，或描述含糊、可有多种理解；'
        '「缺失或不可执行」指关键规则、字段校验、异常处理未说明，或描述无法据此判定结果。'
        '仅返回 JSON 数组，每项为 {"kind":"矛盾|重复或歧义|缺失或不可执行","req_ids":["R1","R2"],'
        '"summary":"一句话说明问题","suggestion":"建议需求方补充或修正的内容"}。'
        '没有问题则返回 []。只报告有依据的问题，不要猜测。不要输出其它文字。'
        + '\n\n结构化需求：\n' + json.dumps(reqs, ensure_ascii=False)
    )


def _parse_issues(obj):
    out = []
    for it in pipeline._as_list(obj):
        if not isinstance(it, dict):
            continue
        summary = str(it.get('summary') or '').strip()
        if not summary:
            continue
        kind = str(it.get('kind') or '').strip()
        out.append({
            'kind': kind if kind in ISSUE_KINDS else '重复或歧义',
            'req_ids': pipeline._str_list(it.get('req_ids')),
            'summary': summary,
            'suggestion': str(it.get('suggestion') or '').strip(),
        })
    return out


def review_requirements(reqs):
    """需求质检：返回问题列表（每条带 issue_id）。长需求按模块分批检查，避免单次输出过长。"""
    issues = []
    for module, mreqs in pipeline._group_by_module(reqs):
        def build(batch, module=module):
            return (
                f'当前模块：{module}。' + _issue_prompt(batch)
            )
        # 同模块内分批；跨模块的矛盾由模块级检查覆盖不到，留给下面的全局检查
        for start in range(0, len(mreqs), pipeline.REQ_BATCH_SIZE):
            issues += pipeline._run_batch(mreqs[start:start + pipeline.REQ_BATCH_SIZE],
                                          build, _parse_issues, '需求质检')
    # 全局检查：跨模块的矛盾（只看规则摘要，控制长度）
    if len(reqs) > 1:
        digest = [{'req_id': r['req_id'], 'module': r['module'], 'title': r['title'], 'rules': r['rules']} for r in reqs]
        issues += pipeline._run_batch(
            [digest],
            lambda b: '跨模块检查：下面的需求来自不同模块，只找跨模块的矛盾或重复规则。' + _issue_prompt(b[0]),
            _parse_issues, '需求质检',
        )
    seen, unique = set(), []
    for it in issues:
        key = (it['kind'], tuple(sorted(it['req_ids'])), it['summary'])
        if key in seen:
            continue
        seen.add(key)
        it['issue_id'] = f'Q{len(unique) + 1}'
        it['decision'] = ''
        unique.append(it)
    return unique


def attach_modules(issues, reqs):
    """给每条质检问题补上所属一级模块、子模块（取其涉及需求的第一个模块），便于页面按模块归类。"""
    by_id = {r['req_id']: r for r in reqs}
    for it in issues:
        hit = next((by_id[rid] for rid in it['req_ids'] if rid in by_id), None)
        it['parent_module'] = (hit or {}).get('parent_module') or '其它'
        it['child_module'] = (hit or {}).get('child_module') or ''
    return issues


def all_resolved(issues):
    return all(i.get('decision') in VALID_DECISIONS for i in issues)


MERGE_MAX_MODULES = 60  # 单次归并的模块名上限，超出则分批归并后再合并


def _module_stats(reqs):
    counts = {}
    for r in reqs:
        counts[r['module']] = counts.get(r['module'], 0) + 1
    return counts


def merge_modules(reqs):
    """模块归并：把解析阶段产生的碎片模块名，归并为「一级模块 / 功能子模块」两层。

    返回新的 reqs（只改 module 字段），并附带 module_tree 供页面展示。
    模型只负责给出映射（原模块名 → 一级 / 子模块），程序负责落地，避免模型改写需求内容。
    """
    counts = _module_stats(reqs)
    names = list(counts.keys())
    mapping = {}
    for start in range(0, len(names), MERGE_MAX_MODULES):
        batch = names[start:start + MERGE_MAX_MODULES]

        def build(b):
            return (
                '下面是需求解析得到的功能模块名（括号内为条目数）。请把它们归并成两层结构：'
                '一级模块是产品上的业务对象或大功能（如「UGC视频」「矩阵号/官号视频」「角色与菜单」）；'
                '二级是该一级模块下的功能页面或操作（如「页面列表」「批量上传」「筛选」「详情」「编辑」「删除」）。'
                '同一功能的不同叫法要合并，例如「UGC视频」「UGC管理」应归到同一一级模块。'
                '一级模块不超过 8 个。与需求无关的通用说明可归到「通用规则」一级模块。'
                '仅返回 JSON 数组，每项为 {"source":"原模块名","parent":"一级模块","child":"二级模块"}，'
                '每个原模块名必须出现且只出现一次。不要输出其它文字。\n\n'
                + '\n'.join(f'- {n}（{counts[n]} 条）' for n in b)
            )

        def parse(obj):
            out = []
            for it in pipeline._as_list(obj):
                if isinstance(it, dict) and it.get('source'):
                    parent = str(it.get('parent') or '').strip() or '其它'
                    child = str(it.get('child') or '').strip() or parent
                    out.append((str(it['source']).strip(), parent, child))
            return out

        for src, parent, child in pipeline._run_batch(batch, build, parse, '模块归并'):
            mapping.setdefault(src, (parent, child))

    new_reqs = []
    for r in reqs:
        parent, child = mapping.get(r['module'], ('其它', r['module']))
        nr = dict(r)
        nr['module'] = f'{parent} / {child}' if parent != child else parent
        nr['parent_module'] = parent
        nr['child_module'] = child
        new_reqs.append(nr)
    return new_reqs


def module_tree(reqs):
    """两层模块树：[{parent, count, children: [{child, req_ids}]}]，保持出现顺序。"""
    tree, index = [], {}
    for r in reqs:
        p = r.get('parent_module') or r['module']
        c = r.get('child_module') or r['module']
        if p not in index:
            index[p] = {'parent': p, 'count': 0, 'children': [], '_c': {}}
            tree.append(index[p])
        node = index[p]
        node['count'] += 1
        if c not in node['_c']:
            node['_c'][c] = {'child': c, 'req_ids': []}
            node['children'].append(node['_c'][c])
        node['_c'][c]['req_ids'].append(r['req_id'])
    for node in tree:
        del node['_c']
    return tree
