# -*- coding: utf-8 -*-
"""文件型巡检用例、执行记录与测试套存储。"""
import importlib.util
import json
import os
import re
import threading
import uuid
from types import SimpleNamespace

PATROL_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'page_patrol'))
CASES_DIR = os.path.join(PATROL_DIR, 'cases')
EXAMPLES_DIR = os.path.join(PATROL_DIR, 'examples')
RUNS_DIR = os.path.join(PATROL_DIR, 'runs')
SUITES_DIR = os.path.join(PATROL_DIR, 'suites')
MAX_RUNS_PER_CASE = 100
_LOCK = threading.RLock()


def _inside(path, base):
    real_path, real_base = os.path.realpath(path), os.path.realpath(base)
    return os.path.commonpath([real_path, real_base]) == real_base


def _slug(value):
    return re.sub(r'[^\w.-]+', '_', str(value or ''), flags=re.UNICODE).strip('._')


def case_key(name):
    return _slug(name)


def _script_for_key(key):
    for name in os.listdir(CASES_DIR):
        if not name.endswith('.py'):
            continue
        path = os.path.join(CASES_DIR, name)
        if not _inside(path, CASES_DIR):
            continue
        try:
            mod = load_script(path)
        except Exception:
            continue
        if case_key(getattr(mod, 'CASE_NAME', '') or os.path.splitext(name)[0]) == key:
            return path
    return None


def load_script(path):
    if not _inside(path, CASES_DIR) or not path.endswith('.py'):
        raise ValueError('用例脚本路径不合法')
    name = f'_patrol_case_{uuid.uuid5(uuid.NAMESPACE_URL, os.path.realpath(path)).hex}'
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def resolve_case(key):
    path = _script_for_key(key)
    if not path:
        return None
    mod = load_script(path)
    name = getattr(mod, 'CASE_NAME', os.path.splitext(os.path.basename(path))[0])
    if case_key(name) != key:
        raise ValueError('用例名称与标识不匹配')
    json_rel = getattr(mod, 'JSON_PATH_IN_EXAMPLES', '')
    json_path = ''
    if json_rel:
        expected_rel = f'examples/{name}.example.json'
        if json_rel != expected_rel:
            raise ValueError(f'每个用例必须使用同名独立 JSON：{expected_rel}')
        json_path = os.path.realpath(os.path.join(PATROL_DIR, json_rel))
        if not _inside(json_path, EXAMPLES_DIR):
            raise ValueError('用例 JSON 路径不在 examples 目录内')
    target_parts = (getattr(mod, 'TARGET', '') or '').split('--')
    name_parts = name.split('--')
    if len(target_parts) == 3:
        module, page, operation = target_parts
    elif len(target_parts) == 2:
        module, operation = target_parts
        page = operation
        if json_path and os.path.isfile(json_path):
            with open(json_path, encoding='utf-8') as f:
                module_data = json.load(f)
            page = next((page_name for page_name, page_data in (module_data.get('pages') or {}).items()
                         if operation in (page_data.get('operations') or {})), page)
    elif len(name_parts) == 3:
        module, page, operation = name_parts
    else:
        raise ValueError(f'用例缺少合法 TARGET 元数据：{name}')
    step_count = 0
    if json_path and os.path.isfile(json_path):
        with open(json_path, encoding='utf-8') as f:
            data = json.load(f)
        op = (((data.get('pages') or {}).get(page) or {}).get('operations') or {}).get(operation) or {}
        step_count = len(op.get('steps') or [])
    return SimpleNamespace(
        id=key, key=key, name=name, module=module, page=page, operation=operation,
        runner='module', plan_path=json_path, json_path=json_path, step_count=step_count,
        has_plan=bool(json_path and os.path.isfile(json_path)), script_path=path,
        session_id=0, plan_version=1, repair_count=0, last_repair_at=None,
        creator='', status='active',
    ), mod


def list_cases():
    out = []
    if not os.path.isdir(CASES_DIR):
        return out
    for filename in sorted(os.listdir(CASES_DIR), key=str.casefold):
        if not filename.endswith('.py') or filename.startswith('_'):
            continue
        path = os.path.join(CASES_DIR, filename)
        if not _inside(path, CASES_DIR):
            continue
        try:
            mod = load_script(path)
            name = getattr(mod, 'CASE_NAME', os.path.splitext(filename)[0])
            case, _ = resolve_case(case_key(name))
            if case is None:
                continue
            data = {}
            if case.json_path and os.path.isfile(case.json_path):
                with open(case.json_path, encoding='utf-8') as f:
                    data = json.load(f)
            operation = ((data.get('pages') or {}).get(case.page) or {}).get('operations', {}).get(case.operation, {})
            runs = get_runs(case.key)
            last = runs[0] if runs else {}
            step_count = len(operation.get('steps') or [])
            if not case.has_plan and last:
                try:
                    last_detail = json.loads(last.get('detail') or '[]')
                    last_steps = (last_detail.get('steps') or []) if isinstance(last_detail, dict) else last_detail
                    step_count = len(last_steps) if isinstance(last_steps, list) else 0
                except (TypeError, ValueError):
                    step_count = 0
            out.append({
                'id': case.key, 'case_key': case.key, 'name': case.name,
                'module': case.module, 'page': case.page, 'type': 'formal',
                'runner': 'module', 'plan_version': 1,
                'step_count': step_count,
                'has_plan': case.has_plan,
                'editable': bool(case.json_path and isinstance(operation, dict) and isinstance(operation.get('data'), dict)),
                'status': 'active', 'last_status': last.get('status', 'never'),
                'requires_confirmation': bool(getattr(mod, 'SAVE_ENABLED', False)),
                'confirmation_message': str(getattr(mod, 'SAVE_CONFIRMATION_MESSAGE', '') or ''),
                'last_run_at': last.get('create_time', ''),
                'last_duration_ms': last.get('duration_ms', 0),
                'repair_count': 0, 'last_repair_at': '', 'create_time': '',
            })
        except Exception:
            # 单条坏脚本不能阻止其它用例加载；错误在日志中可查。
            import logging
            logging.getLogger('apps.patrol.file_store').exception('加载巡检用例失败：%s', path)
    return out


def get_case(key):
    result = resolve_case(key)
    return result[0] if result else None


def get_runs(key):
    path = os.path.join(RUNS_DIR, f'{_slug(key)}.json')
    if not _inside(path, RUNS_DIR) or not os.path.isfile(path):
        return []
    try:
        with open(path, encoding='utf-8') as f:
            rows = json.load(f)
        return rows if isinstance(rows, list) else []
    except (OSError, ValueError):
        return []


def append_run(key, run):
    os.makedirs(RUNS_DIR, exist_ok=True)
    path = os.path.join(RUNS_DIR, f'{_slug(key)}.json')
    if not _inside(path, RUNS_DIR):
        raise ValueError('用例历史文件路径不合法')
    with _LOCK:
        if os.path.isfile(path):
            with open(path, encoding='utf-8') as f:
                rows = json.load(f)
            if not isinstance(rows, list):
                raise ValueError(f'执行历史格式错误，拒绝覆盖：{path}')
        else:
            rows = []
        rows.insert(0, run)
        rows = rows[:MAX_RUNS_PER_CASE]
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(rows, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)


def list_suites():
    os.makedirs(SUITES_DIR, exist_ok=True)
    suites = []
    for filename in sorted(os.listdir(SUITES_DIR)):
        if not filename.endswith('.json'):
            continue
        path = os.path.join(SUITES_DIR, filename)
        if not _inside(path, SUITES_DIR):
            continue
        try:
            with open(path, encoding='utf-8') as f:
                item = json.load(f)
            if isinstance(item, dict) and item.get('id') == filename[:-5]:
                item['case_count'] = len(item.get('case_keys') or [])
                suites.append(item)
        except (OSError, ValueError):
            continue
    return suites


def get_suite(suite_id):
    if not re.fullmatch(r'[a-f0-9]{32}', str(suite_id or '')):
        return None
    path = os.path.join(SUITES_DIR, suite_id + '.json')
    if not _inside(path, SUITES_DIR) or not os.path.isfile(path):
        return None
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save_suite(suite):
    os.makedirs(SUITES_DIR, exist_ok=True)
    suite = dict(suite)
    if not re.fullmatch(r'[a-f0-9]{32}', str(suite.get('id') or '')):
        raise ValueError('测试套标识不合法')
    path = os.path.join(SUITES_DIR, suite['id'] + '.json')
    if not _inside(path, SUITES_DIR):
        raise ValueError('测试套文件路径不合法')
    with _LOCK:
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(suite, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    return suite


def delete_suite(suite_id):
    suite = get_suite(suite_id)
    if suite is None:
        return False
    os.remove(os.path.join(SUITES_DIR, suite_id + '.json'))
    return True
