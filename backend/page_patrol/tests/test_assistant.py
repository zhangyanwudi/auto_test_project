# -*- coding: utf-8 -*-
"""页面 AI 助手封装与失败清理规则测试（浏览器与 AI 不启动）。运行：venv/bin/python -m unittest page_patrol.tests.test_assistant"""
import json
import os
import tempfile
import unittest
from unittest import mock

from page_patrol import assistant, engine, store

GOOD = """# 订单管理--合同管理--新建合同

## 页面路径
订单管理--合同管理

## 数据约定
| 字段 | 来源 | 值 |
|---|---|---|
| 写入边界 | 默认 | 不执行 |

"""


class Names(unittest.TestCase):
    def test_three_segments_required(self):
        self.assertEqual(assistant.check_name('订单管理--合同管理--新建合同'), '订单管理--合同管理--新建合同')
        for bad in ['订单管理--合同管理', '订单管理 -- 合同管理 -- x', '', 'a-b--c--d']:
            with self.assertRaises(ValueError, msg=bad):
                assistant.check_name(bad)


class Save(unittest.TestCase):
    def test_save_requires_user_confirmation(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(assistant, 'REQUIREMENTS_DIR', d):
            for reply in ['', '是活动管理', '直接保存']:
                with self.assertRaises(ValueError, msg=reply):
                    assistant.save_requirements('订单管理--合同管理--新建合同', GOOD, user_reply=reply)
            self.assertEqual(os.listdir(d), [])

    def test_internal_auto_save_still_validates_requirements(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(assistant, 'REQUIREMENTS_DIR', d):
            result = assistant.save_requirements('订单管理--合同管理--新建合同', GOOD,
                                                 overwrite=True, auto=True)
            self.assertTrue(os.path.isfile(result['path']))
            with self.assertRaises(ValueError):
                assistant.save_requirements('订单管理--合同管理--新建合同', '不合法草稿',
                                             overwrite=True, auto=True)

    def test_requirements_rejects_numbered_operation_steps(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(assistant, 'REQUIREMENTS_DIR', d):
            content = GOOD + '\n## 操作步骤（自然语言）\n1. 点击「新建合同」\n'
            with self.assertRaisesRegex(ValueError, '不记录操作步骤'):
                assistant.save_requirements('订单管理--合同管理--新建合同', content,
                                            user_reply='确认')
            self.assertEqual(os.listdir(d), [])

    def test_save_validates_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(assistant, 'REQUIREMENTS_DIR', d):
            path = assistant.save_requirements('订单管理--合同管理--新建合同', GOOD, user_reply='确认')
            self.assertTrue(os.path.isfile(path['path']))
            with self.assertRaises(ValueError):
                assistant.save_requirements('订单管理--合同管理--新建合同', GOOD, user_reply='确认')
            res = assistant.save_requirements('订单管理--合同管理--新建合同', GOOD, overwrite=True, user_reply='确认')
            self.assertTrue(res['overwritten'])
            self.assertFalse(res['cleared_plan'])

    def test_unfinished_plan_cleared_ready_plan_refused(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as pd, \
             mock.patch.object(assistant, 'REQUIREMENTS_DIR', d), mock.patch.object(assistant, 'PLANS_DIR', pd):
            plan_path = os.path.join(pd, '订单管理--合同管理--新建合同.json')
            with open(plan_path, 'w', encoding='utf-8') as f:
                json.dump({'goal': 'g', 'nodes': [], 'status': 'awaiting_confirm'}, f)
            res = assistant.save_requirements('订单管理--合同管理--新建合同', GOOD, user_reply='确认')
            self.assertTrue(res['cleared_plan'])
            self.assertFalse(os.path.exists(plan_path))
            with open(plan_path, 'w', encoding='utf-8') as f:
                json.dump({'goal': 'g', 'nodes': [], 'status': 'ready'}, f)
            with self.assertRaises(ValueError):
                assistant.save_requirements('订单管理--合同管理--新建合同', GOOD, overwrite=True, user_reply='确认')
            self.assertTrue(os.path.exists(plan_path))

    def test_bad_content_not_written(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(assistant, 'REQUIREMENTS_DIR', d):
            with self.assertRaises(ValueError):
                assistant.save_requirements('订单管理--合同管理--新建合同', '没有步骤的草稿', user_reply='确认')
            self.assertEqual(os.listdir(d), [])


class GenerateCase(unittest.TestCase):
    def test_generates_case_and_example_json_from_verified_plan(self):
        from page_patrol import validate_module
        from page_patrol.patrol_core import validate as validate_case

        name = '模块--页面--操作'
        with tempfile.TemporaryDirectory() as d:
            patrol_dir = os.path.join(d, 'page_patrol')
            requirements_dir = os.path.join(patrol_dir, 'requirements')
            plans_dir = os.path.join(patrol_dir, 'plans')
            library_dir = os.path.join(patrol_dir, 'library')
            examples_dir = os.path.join(patrol_dir, 'examples')
            os.makedirs(requirements_dir)
            os.makedirs(plans_dir)
            os.makedirs(library_dir)
            os.makedirs(examples_dir)
            shared_example = os.path.join(examples_dir, '模块.example.json')
            with open(shared_example, 'w', encoding='utf-8') as f:
                json.dump({'module': '模块', 'pages': {'其他页面': {'operations': {'其他用例': {}}}}}, f)
            spec_path = os.path.join(requirements_dir, f'{name}.md')
            with open(spec_path, 'w', encoding='utf-8') as f:
                f.write('''# 模块--页面--操作

## 页面路径
模块--页面

## 操作步骤
1. 点击「打开」（导航）
2. 录入「名称」为「自动化{{ts}}」
3. 点击「保存」
4. 点击「查询」

## 数据约定
| 字段 | 来源 | 值 |
|---|---|---|
| 名称 | 描述中约定 | 自动化{{ts}} |
| 写入边界 | 默认 | 不执行 |
''')
            methods = [
                {'id': 'm_0001', 'target': '打开', 'action': 'click', 'spec': {'label': '打开'},
                 'source': 'manual', 'status': 'active', 'stats': {}},
                {'id': 'm_0002', 'target': '名称', 'action': 'type',
                 'spec': {'label': '名称', 'value': '${inputs.名称}'},
                 'source': 'manual', 'status': 'active', 'stats': {}},
                {'id': 'm_0003', 'target': '保存', 'action': 'click', 'spec': {'label': '保存'},
                 'source': 'manual', 'status': 'active', 'stats': {}},
                {'id': 'm_0004', 'target': '查询', 'action': 'click', 'spec': {'label': '查询'},
                 'source': 'manual', 'status': 'active', 'stats': {}},
            ]
            store.save_library('模块', '页面', {'module': '模块', 'page': '页面', 'methods': methods},
                               base=library_dir)
            plan_path = os.path.join(plans_dir, f'{name}.json')
            plan = {
                'goal': name, 'status': 'awaiting_confirm', 'library': {'module': '模块', 'page': '页面'},
                'nodes': [
                    {'seq': 1, 'kind': 'nav', 'page': '模块--页面', 'target': '打开',
                     'action': 'click', 'method_id': 'm_0001', 'params': {}},
                    {'seq': 2, 'kind': 'op', 'page': '模块--页面', 'target': '名称',
                     'action': 'type', 'method_id': 'm_0002', 'params': {}},
                    {'seq': 3, 'kind': 'op', 'page': '模块--页面', 'target': '保存',
                     'action': 'click', 'method_id': 'm_0003', 'params': {}},
                    {'seq': 4, 'kind': 'op', 'page': '模块--页面', 'target': '查询',
                     'action': 'click', 'method_id': 'm_0004', 'params': {}},
                ],
            }
            store.save_plan(plan_path, plan)
            with mock.patch.object(assistant, 'PATROL_DIR', patrol_dir), \
                 mock.patch.object(assistant, 'REQUIREMENTS_DIR', requirements_dir), \
                 mock.patch.object(assistant, 'PLANS_DIR', plans_dir), \
                 mock.patch.object(store, 'LIBRARY_DIR', library_dir):
                paths = assistant.gen_case(name)

            self.assertTrue(os.path.isfile(paths['case_path']))
            self.assertTrue(os.path.isfile(paths['example_path']))
            self.assertEqual(os.path.basename(paths['example_path']), f'{name}.example.json')
            report = validate_module.validate_file(paths['example_path'])
            self.assertEqual(report.errors, [])
            with open(paths['example_path'], encoding='utf-8') as f:
                module_json = json.load(f)
            self.assertEqual(set(module_json['pages']['页面']['operations']), {'操作'})
            with open(shared_example, encoding='utf-8') as f:
                self.assertIn('其他用例', json.dumps(json.load(f), ensure_ascii=False))
            operation = module_json['pages']['页面']['operations']['操作']
            self.assertEqual(operation['steps'][-2]['label'], '保存')
            self.assertEqual(operation['steps'][-1]['label'], '查询')
            self.assertEqual(operation['data']['名称'], '自动化{{user_name}}')

            import importlib.util
            spec = importlib.util.spec_from_file_location('generated_case_test', paths['case_path'])
            case_module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(case_module)
            runnable = case_module.build(module_json)
            _plan_lines, errors = validate_case(runnable)
            self.assertEqual(errors, [])
            self.assertEqual(runnable['pages']['页面']['operations']['操作']['kind'], 'read')
            safe_steps = runnable['pages']['页面']['operations']['操作']['steps']
            self.assertNotIn('保存', [s.get('label') for s in safe_steps])
            self.assertNotIn('查询', [s.get('label') for s in safe_steps])


class DecomposeFormat(unittest.TestCase):
    def test_structured_actions_normalize_to_engine_steps_and_cache_alias(self):
        from page_patrol import description_flow

        payload = {
            'reply': '按描述拆解操作。',
            'name': '达人管理--达人库--发起合作',
            'steps': [
                {'action': 'click', 'target': '达人管理', 'navigation': True},
                {'action': 'click', 'target': '达人库', 'navigation': True},
                {'action': 'type', 'target': '达人昵称', 'value': '${inputs.nickname}'},
                {'action': 'click', 'target': '查询'},
                {'action': 'click_row', 'target': '发起合作', 'row': '${inputs.nickname}'},
            ],
        }
        name, steps, _reply = description_flow.parse_decompose(json.dumps(payload, ensure_ascii=False))
        self.assertEqual(name, payload['name'])
        self.assertEqual(steps, [
            '点击「达人管理」（导航）',
            '点击「达人库」（导航）',
            '录入「达人昵称」为「${inputs.达人昵称}」',
            '点击「查询」',
            '点击「${inputs.达人昵称}」那一行内的「发起合作」',
        ])
        with tempfile.NamedTemporaryFile('w', suffix='.md', encoding='utf-8', delete=False) as f:
            f.write(description_flow.build_spec(name, steps))
            spec_path = f.name
        try:
            _page, parsed = engine.parse_spec(spec_path)
        finally:
            os.unlink(spec_path)
        self.assertEqual(parsed[-1]['action'], 'click_row')
        self.assertEqual(parsed[-1]['target'], '发起合作')
        self.assertEqual(parsed[-1]['row'], '${inputs.达人昵称}')
        method = {'action': 'click_row', 'spec': {'label': '发起合作'}}
        self.assertEqual(engine.with_row_params(method, parsed[-1])['spec']['row'], '${inputs.达人昵称}')

    def test_legacy_action_call_strings_are_safely_normalized(self):
        from page_patrol import description_flow

        payload = {
            'reply': '已拆解。',
            'name': '达人管理--达人库--发起合作',
            'steps': [
                'click(label="达人管理"); click(label="达人库"); '
                'type(label="达人昵称", value="${inputs.nickname}"); '
                'click(label="查询"); '
                'click_row(row="${inputs.nickname}", label="发起合作")',
            ],
        }
        _name, steps, _reply = description_flow.parse_decompose(json.dumps(payload, ensure_ascii=False))
        self.assertEqual(len(steps), 5)
        self.assertEqual(steps[2], '录入「达人昵称」为「${inputs.达人昵称}」')
        self.assertEqual(steps[4], '点击「${inputs.达人昵称}」那一行内的「发起合作」')

    def test_legacy_action_parser_rejects_non_whitelisted_code(self):
        from page_patrol import description_flow

        payload = {
            'reply': '已拆解。',
            'name': '达人管理--达人库--发起合作',
            'steps': ['click(label="达人管理"); __import__("os").system("bad")'],
        }
        with self.assertRaisesRegex(ValueError, '白名单动作调用'):
            description_flow.parse_decompose(json.dumps(payload, ensure_ascii=False))


class Confirm(unittest.TestCase):
    def test_rejects_without_user_confirmation(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(store, 'PLANS_DIR', d), \
             mock.patch.object(assistant, 'PLANS_DIR', d):
            with open(os.path.join(d, 'a--b--c.json'), 'w', encoding='utf-8') as f:
                json.dump({'goal': 'a--b--c', 'nodes': [], 'status': 'awaiting_confirm', 'write_confirmed': False}, f)
            with self.assertRaises(ValueError):
                assistant.confirm_write('a--b--c', '')
            with self.assertRaises(ValueError):
                assistant.confirm_write('a--b--c', '也许吧')
            res = assistant.confirm_write('a--b--c', '确认')
            self.assertTrue(res['write_confirmed'])


class BoundaryRule(unittest.TestCase):
    def test_before_boundary_rule(self):
        plan = {'nodes': [{'seq': 1, 'action': 'click', 'target': '新建合同'},
                          {'seq': 2, 'action': 'click', 'target': '保存'}]}
        self.assertTrue(engine.before_boundary(plan, 2))   # 失败在保存步骤本身：提交之前
        self.assertFalse(engine.before_boundary(plan, 3))  # 保存已执行之后


class StepEvents(unittest.TestCase):
    def test_format_event_statuses(self):
        ok = assistant.format_event({'seq': 1, 'text': '点击「活动管理」', 'status': 'ok', 'source': '复用', 'method_id': 'm_0003', 'detail': ''})
        self.assertIn('✅ 复用：方法 m_0003', ok)
        ai = assistant.format_event({'seq': 2, 'text': '点击「新建」', 'status': 'ok', 'source': 'AI', 'method_id': 'm_0004', 'detail': '新方法'})
        self.assertIn('✅ AI：方法 m_0004（新方法）', ai)
        bad = assistant.format_event({'seq': 4, 'text': '选择「主推国家」', 'status': 'failed', 'source': 'AI', 'detail': 'AI 放弃'})
        self.assertIn('❌ AI 放弃', bad)
        b = assistant.format_event({'seq': 8, 'text': '点击「保存」', 'status': 'boundary', 'source': None, 'detail': ''})
        self.assertIn('⏸ 写入边界', b)

    def test_explore_forwards_each_step_to_progress(self):
        events = []
        def fake_engine_explore(name, spec, plan, inputs=None, headless=True, budget_minutes=0, log=print, progress=None,
                                hint_images=None):
            progress({'seq': 1, 'text': '点击「活动管理」', 'status': 'ok', 'source': '复用', 'method_id': 'm_1', 'detail': ''})
            log('内部日志')
            return 0, '探索完成'
        with tempfile.TemporaryDirectory() as d, mock.patch.object(assistant, 'REQUIREMENTS_DIR', d), \
             mock.patch.object(assistant, 'PLANS_DIR', d), mock.patch.object(engine, 'explore', fake_engine_explore):
            open(os.path.join(d, 'a--b--c.md'), 'w', encoding='utf-8').write('x')
            res = assistant.explore('a--b--c', progress=events.append)
        self.assertEqual(res['code'], 0)
        self.assertEqual(len(events), 1)
        self.assertIn('✅ 复用', events[0])

    def test_explore_forwards_session_paths_images_and_raw_events(self):
        with tempfile.TemporaryDirectory() as d:
            spec_path = os.path.join(d, 'session.md')
            plan_path = os.path.join(d, 'session.json')
            with open(spec_path, 'w', encoding='utf-8') as f:
                f.write('spec')
            events = []
            captured = {}

            def fake_engine_explore(name, spec, plan, **kwargs):
                captured.update({'name': name, 'spec': spec, 'plan': plan, **kwargs})
                kwargs['progress']({'seq': 1, 'text': '点击「保存」', 'status': 'boundary',
                                    'source': None, 'method_id': None, 'detail': ''})
                return 2, '等待确认'

            hints = [os.path.join(d, 'hint.png')]
            with mock.patch.object(assistant, 'REQUIREMENTS_DIR', d), \
                 mock.patch.object(assistant, 'PLANS_DIR', d), \
                 mock.patch.object(engine, 'explore', fake_engine_explore):
                result = assistant.explore('a--b--c', progress=events.append, raw_progress=True,
                                           hint_images=hints, plan_path=plan_path, spec_path=spec_path)

            self.assertEqual(result['code'], 2)
            self.assertEqual(captured['spec'], spec_path)
            self.assertEqual(captured['plan'], plan_path)
            self.assertEqual(captured['hint_images'], hints)
            self.assertEqual(captured['inputs'], {})
            self.assertIsInstance(events[0], dict)
            self.assertEqual(events[0]['status'], 'boundary')

    def test_replay_forwards_custom_plan_path_and_raw_events(self):
        with tempfile.TemporaryDirectory() as d:
            plan_path = os.path.join(d, 'repair.json')
            with open(plan_path, 'w', encoding='utf-8') as f:
                f.write('{}')
            captured = {}
            events = []

            def fake_engine_replay(plan, **kwargs):
                captured.update({'plan': plan, **kwargs})
                kwargs['progress']({'seq': 2, 'text': '点击「新建」', 'status': 'failed',
                                    'source': '复用', 'method_id': 'm_1', 'detail': '未找到'})
                return 1, '回放失败'

            with mock.patch.object(assistant, 'PLANS_DIR', d), \
                 mock.patch.object(engine, 'replay', fake_engine_replay):
                result = assistant.replay('a--b--c', progress=events.append, raw_progress=True,
                                          plan_path=plan_path)

            self.assertEqual(result['code'], 1)
            self.assertEqual(captured['plan'], plan_path)
            self.assertIsInstance(events[0], dict)
            self.assertEqual(events[0]['seq'], 2)


if __name__ == '__main__':
    unittest.main()
