"""工作台应先理解修复说明，再执行可能启动浏览器的前置检查。"""
import os
import tempfile
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django
django.setup()

from apps.patrol import services


class RepairPreconditionOrder(unittest.TestCase):
    def test_workbench_parses_steps_with_engine_text_parser(self):
        parsed = services._parse_steps_of('达人管理--达人库--发起合作', [
            '点击「达人管理」（导航）',
            '点击「达人库」（导航）',
            '录入「达人昵称」为「${inputs.达人昵称}」',
            '点击「查询」',
            '点击「${inputs.达人昵称}」那一行内的「发起合作」',
        ])
        self.assertEqual([step['action'] for step in parsed],
                         ['click', 'click', 'type', 'click', 'click_row'])
        self.assertEqual(parsed[-1]['target'], '发起合作')
        self.assertEqual(parsed[-1]['row'], '${inputs.达人昵称}')

    def _session_and_case(self):
        session = SimpleNamespace(
            id=12, case_id=34, case_name='达人管理--达人库--发起合作', project='project',
            plan_path='', status='clarify', error='',
            save=mock.Mock(),
        )
        case = SimpleNamespace(id=34, name=session.case_name, session_id=12)
        return session, case

    def _common_patches(self, session, case):
        return [
            mock.patch.object(services.ZPatrolSession.objects, 'get', return_value=session),
            mock.patch.object(services.file_store, 'get_case', return_value=case),
            mock.patch.object(services, '_ensure_repair_copy',
                              return_value=('/tmp/repair.md', '/tmp/repair.json', False)),
            mock.patch.object(services, '_load_pending', return_value=None),
            mock.patch.object(services, '_emit_chat'),
            mock.patch.object(services, '_repair_reply'),
            mock.patch.object(services, 'emit'),
            mock.patch.object(services, 'update_job'),
            mock.patch.object(services, '_project_of_case', return_value='project'),
        ]

    def test_unclear_user_reply_returns_clarification_without_precheck(self):
        session, case = self._session_and_case()
        patches = self._common_patches(session, case)
        patches.append(mock.patch.object(services, 'resolve_repair_target', return_value={
            'confident': False, 'question': '你说的“1”指哪一步？', 'seq': None,
        }))
        precheck_patcher = mock.patch.object(services, 'precheck')
        patches.append(precheck_patcher)
        with ExitStack() as stack:
            entered = [stack.enter_context(patcher) for patcher in patches]
            precheck_mock = entered[-1]
            services._repair_session_worker('job', session.id, case.id, '1')
        precheck_mock.assert_not_called()
        self.assertEqual(session.status, 'clarify')

    def _new_session(self):
        return SimpleNamespace(
            id=56, case_id=0, case_name='', name='达人管理--达人库--发起合作', project='project',
            plan_path='', spec_path='', description='', chat='[]', status='clarify', error='',
            save=mock.Mock(),
        )

    def test_unclear_new_description_returns_without_precheck(self):
        session = self._new_session()
        patches = [
            mock.patch.object(services.ZPatrolSession.objects, 'get', return_value=session),
            mock.patch.object(services, '_emit_chat'),
            mock.patch.object(services, '_load_decomp', return_value=None),
            mock.patch.object(services, 'decompose', return_value=('', [], '请补充页面和操作目标。')),
            mock.patch.object(services, 'precheck'),
            mock.patch.object(services, 'emit'),
            mock.patch.object(services, 'update_job'),
        ]
        with ExitStack() as stack:
            entered = [stack.enter_context(patcher) for patcher in patches]
            precheck_mock = entered[4]
            services._explore_worker('job', session.id, '1', None, None)
        precheck_mock.assert_not_called()
        self.assertEqual(session.status, 'clarify')

    def test_understood_new_description_runs_precheck_after_ai(self):
        session = self._new_session()
        order = []

        def understand(*_args, **_kwargs):
            order.append('understood')
            return '达人管理--达人库--发起合作', ['点击「查询」'], '我理解为查询达人。'

        decompose_mock = mock.Mock(side_effect=understand)
        patches = [
            mock.patch.object(services.ZPatrolSession.objects, 'get', return_value=session),
            mock.patch.object(services, '_emit_chat'),
            mock.patch.object(services, '_load_decomp', return_value=None),
            mock.patch.object(services, 'decompose', decompose_mock),
            mock.patch.object(services, '_parse_steps_of', return_value=[{'seq': 1}]),
            mock.patch.object(services, '_library_covers', return_value=(True, [])),
            mock.patch.object(services, 'precheck',
                              side_effect=lambda *a, **k: order.append('precheck') or False),
            mock.patch.object(services, 'emit'),
            mock.patch.object(services, 'update_job'),
        ]
        with ExitStack() as stack:
            for patcher in patches:
                stack.enter_context(patcher)
            services._explore_worker('job', session.id, '查询达人', None, None,
                                     image_paths=['/logs/diagram-2.png'])
        self.assertEqual(order, ['understood', 'precheck'])
        self.assertEqual(decompose_mock.call_args.kwargs['hint_images'], ['/logs/diagram-2.png'])
        self.assertEqual(session.status, 'failed')

    def test_retry_button_hint_does_not_modify_requirement_step(self):
        session = SimpleNamespace(
            id=77, case_id=0, case_name='达人管理--达人库--发起合作', name='发起合作', project='project',
            plan_path='', spec_path='', description='', chat='[]', status='failed', error='',
            save=mock.Mock(),
        )
        patches = [
            mock.patch.object(services.ZPatrolSession.objects, 'get', return_value=session),
            mock.patch.object(services, '_emit_chat'),
            mock.patch.object(services, '_apply_supplement'),
            mock.patch.object(services, 'precheck', return_value=False),
            mock.patch.object(services, 'emit'),
            mock.patch.object(services, 'update_job'),
        ]
        with ExitStack() as stack:
            entered = [stack.enter_context(patcher) for patcher in patches]
            apply_mock = entered[2]
            services._explore_worker('job', session.id, None, 1, '按当前页面重新识别')
        apply_mock.assert_not_called()

    def test_workbench_resets_stale_write_confirmation(self):
        import json
        with tempfile.NamedTemporaryFile('w', suffix='.json', encoding='utf-8', delete=False) as f:
            json.dump({'goal': 'x', 'built_at': '', 'nodes': [], 'status': 'awaiting_confirm',
                       'write_confirmed': True}, f)
            path = f.name
        try:
            services._reset_plan_write_confirmation(path)
            with open(path, encoding='utf-8') as f:
                self.assertFalse(json.load(f)['write_confirmed'])
        finally:
            os.unlink(path)

    def test_boundary_result_is_pending_not_full_verification(self):
        self.assertEqual(services._verification_outcome(0)[0:2], ('verified', True))
        self.assertEqual(services._verification_outcome(2)[0:2], ('awaiting_confirm', False))
        self.assertEqual(services._verification_outcome(1)[0:2], ('failed', False))

    def test_generate_rejects_plan_stopped_at_write_boundary(self):
        session = SimpleNamespace(
            id=99, case_name='订单履约--活动管理--新建活动', status='verified', verify_ok=True,
        )
        fd, plan_path = tempfile.mkstemp(suffix='.json')
        os.close(fd)
        try:
            with mock.patch.object(services.ZPatrolSession.objects, 'get', return_value=session), \
                 mock.patch.object(services, '_temp_plan_path', return_value=plan_path), \
                 mock.patch.object(services.store, 'load_plan', return_value={'status': 'awaiting_confirm'}):
                with self.assertRaisesRegex(ValueError, '整流程回放未通过'):
                    services.generate_case(session.id)
        finally:
            os.unlink(plan_path)

    def test_dropdown_repair_target_is_deterministic_for_named_fields(self):
        from unittest import mock
        with tempfile.NamedTemporaryFile('w', suffix='.md', encoding='utf-8', delete=False) as f:
            f.write('''# 订单履约--活动管理--新建活动

## 页面路径
订单履约--活动管理

## 操作步骤
1. 录入「主推国家」为「美国」
2. 录入「产品」为「Block Blast Lite」
''')
            path = f.name
        try:
            note = '主推国家和产品输入后都显示下拉列表，失焦后值消失，需要点选候选项'
            with mock.patch.object(services, '_ai_repair_target') as ai:
                target = services.resolve_repair_target('订单履约--活动管理--新建活动', note, spec_path=path)
            ai.assert_not_called()
            self.assertEqual(target['seq'], 1)
            self.assertEqual(target['change'], ['录入', '选择'])
            self.assertTrue(target['confident'])
        finally:
            os.unlink(path)

    def test_dropdown_feedback_rewrites_type_intent_to_select(self):
        from page_patrol import engine
        with tempfile.NamedTemporaryFile('w', suffix='.md', encoding='utf-8', delete=False) as f:
            f.write('''# 订单履约--活动管理--新建活动

## 页面路径
订单履约--活动管理

## 操作步骤
1. 录入「主推国家」为「美国」
''')
            path = f.name
        try:
            services._apply_supplement(
                '订单履约--活动管理--新建活动', 1,
                '主推国家输入后要从下拉列表点选「美国」', spec_path=path)
            _, steps = engine.parse_spec(path)
            self.assertTrue(steps[0]['text'].startswith('选择「主推国家」'))
            self.assertEqual(steps[0]['action'], 'select')
            self.assertTrue(steps[0]['intent'])
        finally:
            os.unlink(path)

    def test_retry_annotations_preserve_nav_kind(self):
        with tempfile.NamedTemporaryFile('w', suffix='.md', encoding='utf-8', delete=False) as f:
            f.write('''# 达人管理--达人库--发起合作

## 页面路径
达人管理--达人库

## 操作步骤
1. 点击「达人管理」（导航）（补充：按当前页面重新识别）（补充：按当前页面重新识别）
2. 点击「查询」
''')
            path = f.name
        try:
            self.assertEqual(services._spec_steps(path)[0], '点击「达人管理」（导航）')
            services._apply_supplement('达人管理--达人库--发起合作', 1,
                                       '无额外步骤修正', spec_path=path,
                                       change=['达人管理', '达人管理'])
            with open(path, encoding='utf-8') as f:
                text = f.read()
            self.assertIn('1. 点击「达人管理」（导航）', text)
            self.assertNotIn('按当前页面重新识别', text)
        finally:
            os.unlink(path)

    def test_understood_repair_reply_is_shown_before_precheck(self):
        session, case = self._session_and_case()
        order = []
        patches = self._common_patches(session, case)
        patches[5] = mock.patch.object(services, '_repair_reply',
                                       side_effect=lambda *a, **k: order.append('understood'))
        patches.extend([
            mock.patch.object(services, 'resolve_repair_target', return_value={
                'confident': True, 'seq': 1, 'step_text': '点击「发起合作」',
                'change': ['发起合作', '创建合作'],
            }),
            mock.patch.object(services, 'precheck', side_effect=lambda *a, **k: order.append('precheck') or False),
        ])
        with ExitStack() as stack:
            for patcher in patches:
                stack.enter_context(patcher)
            services._repair_session_worker('job', session.id, case.id, '把发起合作改成创建合作')
        self.assertEqual(order, ['understood', 'precheck'])
        self.assertEqual(session.status, 'failed')


if __name__ == '__main__':
    unittest.main()
