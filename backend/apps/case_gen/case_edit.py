"""草稿用例的单条查看、编辑和 AI 局部重写。

草稿结构：根节点 → 需求分组（module）→ 用例（case，标题形如「P1 [功能] 标题」）→ 前置条件 / 步骤 / 预期结果。
局部重写只返回建议内容，不写库；用户确认后通过保存接口落库。
"""
import json
import re

from django.db import transaction

from apps.case_gen import pipeline
from apps.case_govern.models import ZCaseGovernCaseNode

CASE_TITLE_RE = re.compile(r'^(P[123]) (?:\[([^\]]+)\] )?(.*)$', re.S)
REWRITE_FIELDS = ('title', 'priority', 'type', 'preconditions', 'steps', 'expect')
SKIP_GROUPS = ('自检结果',)


def _serialize(node, group_title=''):
    m = CASE_TITLE_RE.match(node.title)
    if m:
        priority, typ, title = int(m.group(1)[1]), m.group(2) or '', m.group(3)
    else:
        priority, typ, title = 2, '', node.title
    children = list(node.children.order_by('sort_order', 'id'))
    return {
        'id': node.id,
        'group': group_title,
        'priority': priority,
        'type': typ,
        'title': title,
        'preconditions': [c.title for c in children if c.node_type == 'precondition'],
        'steps': [c.title for c in children if c.node_type == 'step'],
        'expect': next((c.title for c in children if c.node_type == 'expect'), ''),
    }


def _walk(draft, node, path, out):
    """深度优先遍历：模块节点递归进入，用例节点收集；分组路径如「登录 / R1 登录功能」。"""
    for child in ZCaseGovernCaseNode.objects.filter(case=draft, parent=node).order_by('sort_order', 'id'):
        if child.node_type == 'module':
            if child.title in SKIP_GROUPS:
                continue
            _walk(draft, child, path + [child.title], out)
        elif child.node_type == 'case':
            out.append(_serialize(child, ' / '.join(path)))


def list_cases(draft):
    """草稿下全部用例（按模块、需求分组的顺序）。兼容旧结构（需求分组直接挂在根节点下）。"""
    root = ZCaseGovernCaseNode.objects.filter(case=draft, parent=None).order_by('sort_order', 'id').first()
    if root is None:
        return []
    out = []
    _walk(draft, root, [], out)
    return out


def get_case_node(draft, node_id):
    return ZCaseGovernCaseNode.objects.select_related('parent').filter(
        id=node_id, case=draft, node_type='case',
    ).first()


def validate_fields(fields):
    """校验用例字段，返回错误文本；通过返回 None。"""
    if not str(fields.get('title') or '').strip():
        return '用例标题不能为空'
    if fields.get('priority') not in (1, 2, 3):
        return '优先级须为 1/2/3'
    if not _clean_list(fields.get('steps')):
        return '至少需要一个操作步骤'
    if not str(fields.get('expect') or '').strip():
        return '预期结果不能为空'
    return None


def _clean_list(value):
    if not isinstance(value, list):
        return []
    return [str(x).strip() for x in value if str(x).strip()]


def case_issues(fields):
    """单条用例的程序化检查，与生成时的规则一致。"""
    issues = []
    if not fields.get('steps'):
        issues.append('缺少操作步骤')
    expect = str(fields.get('expect') or '').strip()
    if not expect:
        issues.append('缺少预期结果')
    elif len(expect) < 15 and any(w in expect for w in pipeline.VAGUE_WORDS):
        issues.append(f'预期结果不可判定：{expect}')
    return issues


def save_case(node, fields):
    """保存用例字段：重写标题前缀和全部子节点。"""
    prefix = f"{pipeline.PRIORITY_LABEL[fields['priority']]} "
    if fields.get('type'):
        prefix += f"[{fields['type']}] "
    with transaction.atomic():
        node.title = prefix + str(fields['title']).strip()
        node.save(update_fields=['title', 'update_time'])
        node.children.all().delete()
        for k, text in enumerate(_clean_list(fields['preconditions'])):
            ZCaseGovernCaseNode.objects.create(
                case=node.case, parent=node, node_type='precondition', title=text, sort_order=k)
        for k, text in enumerate(_clean_list(fields['steps'])):
            ZCaseGovernCaseNode.objects.create(
                case=node.case, parent=node, node_type='step', title=text, sort_order=k)
        ZCaseGovernCaseNode.objects.create(
            case=node.case, parent=node, node_type='expect', title=str(fields['expect']).strip(), sort_order=0)
        node.case.save(update_fields=['update_time'])
    return node


def rewrite_case(current, group_title, instruction):
    """按修改意见让模型改写单条用例，返回建议字段（不落库）。"""
    prompt = (
        '按修改意见改写这一条测试用例。只改动需要改的部分，其余保持不变。'
        '仅返回一个 JSON 对象，字段为 {"title":"用例标题","priority":1,"preconditions":["前置条件"],'
        '"steps":["具体的操作步骤"],"expect":"可判定的预期结果"}。priority 取 1、2、3。'
        '预期结果必须依据需求且可判定，不得写「正常」「正确」等模糊描述。不要输出其它文字。'
        + pipeline._correction_hint()
        + '\n\n所属需求分组：' + group_title
        + '\n当前用例：' + json.dumps(current, ensure_ascii=False)
        + '\n修改意见：' + instruction
    )
    obj = pipeline._parse_json(pipeline._ask(prompt))
    if isinstance(obj, list):
        obj = obj[0] if obj and isinstance(obj[0], dict) else None
    if not isinstance(obj, dict):
        raise pipeline.GenerateError('模型返回的内容不是用例对象')
    try:
        priority = int(obj.get('priority', current['priority']))
    except (TypeError, ValueError):
        priority = current['priority']
    return {
        'title': str(obj.get('title') or current['title']).strip(),
        'priority': priority if priority in (1, 2, 3) else current['priority'],
        'type': current['type'],
        'preconditions': _clean_list(obj['preconditions']) if 'preconditions' in obj else current['preconditions'],
        'steps': _clean_list(obj['steps']) if _clean_list(obj.get('steps')) else current['steps'],
        'expect': str(obj.get('expect') or current['expect']).strip(),
    }
