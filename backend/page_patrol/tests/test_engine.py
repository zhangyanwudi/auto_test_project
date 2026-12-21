# -*- coding: utf-8 -*-
"""引擎逻辑测试：浏览器与 AI 用桩替换，不启动浏览器、不调用 AI。运行：venv/bin/python -m unittest page_patrol.tests.test_engine"""
import json
import os
import tempfile
import unittest
from contextlib import contextmanager
from unittest import mock

from page_patrol import engine, store


SPEC = """# 合同管理--新建合同

## 页面路径
订单管理--合同管理

## 操作步骤（自然语言）
1. 点击「新建合同」
2. 填写「合同名称」
3. 点击「保存」
"""


class ParseSpec(unittest.TestCase):
    def test_steps_and_boundary(self):
        with tempfile.NamedTemporaryFile('w', suffix='.md', delete=False, encoding='utf-8') as f:
            f.write(SPEC)
        try:
            page, steps = engine.parse_spec(f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual(page, '订单管理--合同管理')
        self.assertEqual([s['target'] for s in steps], ['新建合同', '合同名称', '保存'])
        self.assertEqual([s['action'] for s in steps], ['click', 'type', 'click'])
        self.assertFalse(engine.is_boundary(steps[0]))
        self.assertTrue(engine.is_boundary(steps[2]))


class FakeFail(Exception):
    pass


def _lib_with(methods):
    return {'page': '合同管理', 'module': '订单管理', 'methods': methods}


def _m(mid, target, action='click', spec=None):
    return {'id': mid, 'target': target, 'action': action, 'spec': spec or {'label': target},
            'anchor': {}, 'verify': {}, 'source': 'manual', 'status': 'active',
            'stats': {'success': 5, 'fail': 0, 'consec_locate_fail': 0, 'last_used': None}}


class _StubLocator:
    """测试用最小定位器：没有弹窗、没有标题，场景识别走 DOM 页面分支。"""
    def count(self):
        return 0

    @property
    def first(self):
        return self

    @property
    def last(self):
        return self

    def inner_text(self, timeout=None):
        return ''

    def locator(self, sel):
        return self


_ALL_TEXT_FOR_STUB = ['达人管理', '达人列表', '订单管理', '合同管理', '新建合同', '保存', '合同名称', '创建订单', '视频类型', '产品类型']


class _StubPage:
    url = 'https://stub/'

    def wait_for_timeout(self, ms):
        pass

    def inner_text(self, sel):
        # 测试桩：页面文字包含所有目标，等待规则立即通过（不真正等待）
        return '页面 ' * 3 + ' '.join(_ALL_TEXT_FOR_STUB)

    def locator(self, sel):
        return _StubLocator()


@contextmanager
def _noop_page(headless=True):
    yield _StubPage()


class Replay(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.spec = os.path.join(self.tmp, 'spec.md')
        with open(self.spec, 'w', encoding='utf-8') as f:
            f.write(SPEC)
        self.spec2 = os.path.join(self.tmp, 'spec2.md')
        with open(self.spec2, 'w', encoding='utf-8') as f:
            f.write(SPEC.replace('3. 点击「保存」\n', ''))
        self.plan_path = os.path.join(self.tmp, 'plan.json')
        self.lib_base = os.path.join(self.tmp, 'library')

    def _setup_plan(self, methods):
        lib = _lib_with(methods)
        store.save_library('订单管理', '合同管理', lib, base=self.lib_base)
        plan = {'goal': '订单管理--合同管理--新建合同', 'built_at': '', 'status': 'ready', 'spec': self.spec2,
                'library': {'module': '订单管理', 'page': '合同管理'},
                'nodes': [{'seq': 1, 'page': '订单管理--合同管理', 'target': '新建合同', 'action': 'click', 'method_id': 'm_1', 'params': {}},
                          {'seq': 2, 'page': '订单管理--合同管理', 'target': '合同名称', 'action': 'type', 'method_id': 'm_2', 'params': {}}]}
        store.save_plan(self.plan_path, plan)

    def test_replay_prefix_reports_each_completed_step(self):
        methods = [_m('m_1', '新建合同'), _m('m_2', '合同名称', 'type', {'label': '合同名称', 'value': 'x'})]
        self._setup_plan(methods)
        plan = store.load_plan(self.plan_path)
        lib = store.load_library('订单管理', '合同管理', base=self.lib_base)
        events = []
        with mock.patch.object(engine, 'exec_method'), mock.patch.object(store, 'record_result'):
            ok, seq, kind, message = engine.replay_prefix(
                _StubPage(), plan['nodes'], lib, {}, None, 'marker',
                progress=events.append, step_texts={1: '点击新建合同', 2: '录入合同名称'},
            )
        self.assertTrue(ok, message)
        self.assertIsNone(seq)
        self.assertIsNone(kind)
        self.assertEqual([(event['seq'], event['text'], event['status']) for event in events], [
            (1, '点击新建合同', 'ok'), (2, '录入合同名称', 'ok'),
        ])

    def test_replay_success_no_ai(self):
        self._setup_plan([_m('m_1', '新建合同'), _m('m_2', '合同名称', 'type', {'label': '合同名称', 'value': '${inputs.合同名称}'})])
        ai = mock.Mock()
        events = []
        with mock.patch.object(engine, 'fresh_page', _noop_page), \
             mock.patch.object(engine, 'exec_method'), \
             mock.patch.object(engine, 'ai_propose', ai), \
             mock.patch.object(store, 'LIBRARY_DIR', self.lib_base):
            code, msg = engine.replay(self.plan_path, inputs={'合同名称': 'x'}, log=lambda t: None,
                                      progress=events.append)
        self.assertEqual(code, 0, msg)
        self.assertEqual([(e['seq'], e['status']) for e in events], [
            (1, 'pending'), (2, 'pending'), (1, 'ok'), (2, 'ok'),
        ])
        self.assertEqual(ai.call_count, 0)  # 回放成功路径不调用 AI
        self.assertEqual(json.load(open(self.plan_path, encoding='utf-8'))['status'], 'ready')

    def test_node_failure_then_repair_via_ai_and_verify(self):
        # 节点 2 的旧方法 m_2 定位失败；AI 给出新动作，二次验证通过后晋升
        self._setup_plan([_m('m_1', '新建合同'), _m('m_2', '合同名称', 'type', {'label': '合同名称', 'value': '${inputs.合同名称}'})])
        calls = {'n': 0}

        def fake_exec(page, method, marker, inputs, upload=None):
            if method['id'] == 'm_2':
                raise FakeFail('定位失败')
        # 第一次回放 m_2 失败；修复后的前缀回放 m_1 成功；验证回放（新方法）成功
        def fake_exec2(page, method, marker, inputs, upload=None):
            calls['n'] += 1
            if method['id'] == 'm_2':
                raise FakeFail('定位失败')
        decision = {'reason': '输入框 placeholder 改了', 'actions': [{'action': 'type', 'label': '请输入合同名称', 'value': '${inputs.合同名称}'}], 'give_up': False}
        with mock.patch.object(engine, 'fresh_page', _noop_page), \
             mock.patch.object(engine, 'classify', lambda e: 'locate'), \
             mock.patch.object(engine, 'exec_method', side_effect=fake_exec2), \
             mock.patch.object(engine, 'exec_ai_action'), \
             mock.patch.object(engine, 'ai_propose', return_value=decision), \
             mock.patch.object(engine, 'parse_spec', wraps=engine.parse_spec), \
             mock.patch.object(store, 'LIBRARY_DIR', self.lib_base):
            code, msg = engine.replay(self.plan_path, inputs={'合同名称': 'x'}, log=lambda t: None)
        self.assertEqual(code, 0, msg)
        plan = json.load(open(self.plan_path, encoding='utf-8'))
        self.assertEqual(plan['status'], 'ready')
        new_id = plan['nodes'][1]['method_id']
        self.assertNotEqual(new_id, 'm_2')
        lib = store.load_library('订单管理', '合同管理', base=self.lib_base)
        self.assertEqual(store.find_method(lib, new_id)['source'], 'ai_explore')

    def test_repair_stops_when_ai_gives_up(self):
        self._setup_plan([_m('m_1', '新建合同'), _m('m_2', '合同名称', 'type', {'label': '合同名称', 'value': '${inputs.合同名称}'})])
        def fake_exec(page, method, marker, inputs, upload=None):
            if method['id'] == 'm_2':
                raise FakeFail('定位失败')
        with mock.patch.object(engine, 'fresh_page', _noop_page), \
             mock.patch.object(engine, 'classify', lambda e: 'locate'), \
             mock.patch.object(engine, 'exec_method', side_effect=fake_exec), \
             mock.patch.object(engine, 'ai_propose', return_value={'reason': '找不到', 'actions': [], 'give_up': True}), \
             mock.patch.object(store, 'LIBRARY_DIR', self.lib_base):
            code, msg = engine.replay(self.plan_path, inputs={'合同名称': 'x'}, log=lambda t: None)
        self.assertEqual(code, 1)
        self.assertIn('AI 放弃', msg)
        self.assertEqual(json.load(open(self.plan_path, encoding='utf-8'))['status'], 'broken')

    def test_env_failure_does_not_delete_nodes(self):
        self._setup_plan([_m('m_1', '新建合同'), _m('m_2', '合同名称', 'type', {'label': '合同名称', 'value': 'x'})])
        def boom(page, method, marker, inputs, upload=None):
            raise ConnectionError('网络断开')
        with mock.patch.object(engine, 'fresh_page', _noop_page), \
             mock.patch.object(engine, 'exec_method', side_effect=boom), \
             mock.patch.object(store, 'LIBRARY_DIR', self.lib_base):
            code, msg = engine.replay(self.plan_path, inputs={}, log=lambda t: None)
        self.assertEqual(code, 1)
        self.assertIn('环境失败', msg)
        self.assertEqual(len(json.load(open(self.plan_path, encoding='utf-8'))['nodes']), 2)

    def test_boundary_after_success_forbids_retry(self):
        # 提交类节点 seq=2 成功后，seq=3 失败 → 禁止重试
        lib_methods = [_m('m_1', '新建合同'), _m('m_2', '保存', 'click', {'label': '保存'}), _m('m_3', '合同名称', 'type', {'label': '合同名称', 'value': 'x'})]
        store.save_library('订单管理', '合同管理', _lib_with(lib_methods), base=self.lib_base)
        plan = {'goal': 'g', 'built_at': '', 'status': 'ready', 'spec': self.spec, 'write_confirmed': True,
                'library': {'module': '订单管理', 'page': '合同管理'},
                'nodes': [{'seq': 1, 'page': 'p', 'target': '新建合同', 'action': 'click', 'method_id': 'm_1', 'params': {}},
                          {'seq': 2, 'page': 'p', 'target': '保存', 'action': 'click', 'method_id': 'm_2', 'params': {}},
                          {'seq': 3, 'page': 'p', 'target': '合同名称', 'action': 'type', 'method_id': 'm_3', 'params': {}}]}
        store.save_plan(self.plan_path, plan)
        def fe(page, method, marker, inputs, upload=None):
            if method['id'] == 'm_3':
                raise FakeFail('定位失败')
        with mock.patch.object(engine, 'fresh_page', _noop_page), \
             mock.patch.object(engine, 'classify', lambda e: 'locate'), \
             mock.patch.object(engine, 'exec_method', side_effect=fe), \
             mock.patch.object(store, 'LIBRARY_DIR', self.lib_base):
            code, msg = engine.replay(self.plan_path, inputs={}, log=lambda t: None)
        self.assertEqual(code, 1)
        self.assertIn('禁止重试', msg)

    def test_unconfirmed_replay_never_runs_submit(self):
        store.save_library('订单管理', '合同管理', _lib_with([_m('m_1', '新建合同'), _m('m_2', '保存', 'click', {'label': '保存'})]), base=self.lib_base)
        plan = {'goal': 'g', 'built_at': '', 'status': 'ready', 'spec': self.spec, 'write_confirmed': False,
                'library': {'module': '订单管理', 'page': '合同管理'},
                'nodes': [{'seq': 1, 'page': 'p', 'target': '新建合同', 'action': 'click', 'method_id': 'm_1', 'params': {}},
                          {'seq': 2, 'page': 'p', 'target': '保存', 'action': 'click', 'method_id': 'm_2', 'params': {}},
                          {'seq': 3, 'page': 'p', 'target': '合同名称', 'action': 'type', 'method_id': 'm_1', 'params': {}}]}
        store.save_plan(self.plan_path, plan)
        ran = []
        def rec(page, method, marker, inputs, upload=None):
            ran.append(method['id'])
        with mock.patch.object(engine, 'fresh_page', _noop_page), \
             mock.patch.object(engine, 'exec_method', side_effect=rec), \
             mock.patch.object(store, 'LIBRARY_DIR', self.lib_base):
            code, msg = engine.replay(self.plan_path, inputs={}, log=lambda t: None)
        self.assertEqual(code, 2, msg)
        self.assertNotIn('m_2', ran)  # 未确认时提交/保存不执行

    def test_confirmed_explore_continues_across_save_and_post_write_step(self):
        post_spec = os.path.join(self.tmp, 'post_write.md')
        with open(post_spec, 'w', encoding='utf-8') as f:
            f.write(SPEC.replace('3. 点击「保存」\n',
                                 '3. 点击「保存」\n4. 点击「刷新列表」\n'))
        methods = [_m('m_1', '新建合同'),
                   _m('m_2', '合同名称', 'type', {'label': '合同名称', 'value': '${inputs.合同名称}'}),
                   _m('m_3', '保存', 'click', {'label': '保存'}),
                   _m('m_4', '刷新列表', 'click', {'label': '刷新列表'})]
        store.save_library('订单管理', '合同管理', _lib_with(methods), base=self.lib_base)
        plan = {
            'goal': '订单管理--合同管理--新建合同', 'built_at': '', 'status': 'awaiting_confirm',
            'spec': post_spec, 'write_confirmed': False,
            'library': {'module': '订单管理', 'page': '合同管理'},
            'nodes': [
                {'seq': 1, 'page': '订单管理--合同管理', 'target': '新建合同', 'action': 'click', 'method_id': 'm_1', 'params': {}},
                {'seq': 2, 'page': '订单管理--合同管理', 'target': '合同名称', 'action': 'type', 'method_id': 'm_2', 'params': {}},
            ],
        }
        store.save_plan(self.plan_path, plan)
        ran = []
        def advance(page, method, *_args, **_kwargs):
            ran.append(method['id'])
            if method['action'] == 'click':
                page.url += '#' + method['id']
        with mock.patch.object(engine, 'fresh_page', _noop_page), \
             mock.patch.object(engine, 'exec_method', side_effect=advance), \
             mock.patch.object(engine, 'wait_for_next_nav', return_value=0), \
             mock.patch.object(store, 'LIBRARY_DIR', self.lib_base):
            code, msg = engine.explore(
                '订单管理--合同管理--新建合同', post_spec, self.plan_path,
                inputs={'合同名称': 'x'}, confirm_boundary=True, log=lambda _t: None)
        self.assertEqual(code, 0, msg)
        self.assertEqual(ran.count('m_3'), 1)  # 确认后保存边界只执行一次
        self.assertIn('m_4', ran)  # 继续执行保存后的验证/列表步骤
        with open(self.plan_path, encoding='utf-8') as f:
            completed = json.load(f)
        self.assertEqual(completed['status'], 'ready')
        self.assertFalse(completed['write_confirmed'])

    def test_explore_stops_at_write_boundary_without_confirm(self):
        store.save_library('订单管理', '合同管理', _lib_with([
            _m('m_1', '新建合同'),
            _m('m_2', '合同名称', 'type', {'label': '合同名称', 'value': 'x'})]), base=self.lib_base)
        plan_path = os.path.join(self.tmp, 'new.json')
        page = _StubPage()
        def advance(p, method, marker, inputs, upload=None):
            # 测试桩：每次执行都让页面 URL 变化，使「点击后页面变化」的判断满足
            p.url = p.url + '#' + method['id']
        with mock.patch.object(engine, 'fresh_page', contextmanager(lambda headless=True: (yield page))), \
             mock.patch.object(engine, 'exec_method', side_effect=lambda p, m, *a, **k: advance(p, m, *a, **k)), \
             mock.patch.object(engine, 'ai_propose') as ai, \
             mock.patch.object(store, 'LIBRARY_DIR', self.lib_base):
            code, msg = engine.explore('订单管理--合同管理--新建合同', self.spec, plan_path, inputs={}, log=lambda t: None)
        self.assertEqual(code, 2)
        self.assertIn('写入边界', msg)
        self.assertEqual(ai.call_count, 0)


class PageEntry(unittest.TestCase):
    def test_nav_steps_first_and_targets(self):
        text = """# 订单履约--活动管理--新建活动管理tag

## 页面路径
订单履约 → 活动管理

## 页面进入
1. 点击「订单履约」
2. 点击「活动管理」

## 操作步骤
1. 在「活动管理」页签内，点击「新建」
2. 填写「活动名称」：{{ts}}
3. 点击「保存」
"""
        with tempfile.NamedTemporaryFile('w', suffix='.md', delete=False, encoding='utf-8') as f:
            f.write(text)
        try:
            page, steps = engine.parse_spec(f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual([s['kind'] for s in steps], ['nav', 'nav', 'op', 'op', 'op'])
        self.assertEqual([s['seq'] for s in steps], [1, 2, 3, 4, 5])
        self.assertEqual(steps[0]['target'], '订单履约')
        self.assertEqual(steps[2]['target'], '新建')          # 「活动管理」页签不作为元素目标
        self.assertEqual(steps[3]['target'], '活动名称')
        self.assertTrue(engine.is_boundary(steps[4]))

    def test_timestamp_token_resolved(self):
        out = engine.resolve_inputs({'活动名称': 'auto{{ts}}', '数量': 3})
        self.assertRegex(out['活动名称'], r'^auto\d{14}$')
        self.assertEqual(out['数量'], 3)


class Placeholders(unittest.TestCase):
    def test_unknown_placeholder_rejected(self):
        with self.assertRaises(ValueError):
            engine.check_placeholders('录入「活动名称」为 {{活动名称}}')
        engine.check_placeholders('自动化测试{{ts}} 与 {{user_name}}')


class ActionFields(unittest.TestCase):
    def test_wait_takes_ms_only_and_prompt_lists_fields(self):
        from page_patrol import store
        store.validate_ai_decision({'reason': 'x', 'actions': [{'action': 'wait', 'ms': 500}], 'give_up': False},
                                   allowed_fields=engine.ACTION_FIELDS)
        with self.assertRaises(ValueError):
            store.validate_ai_decision({'reason': 'x', 'actions': [{'action': 'wait', 'timeout': 5}], 'give_up': False},
                                       allowed_fields=engine.ACTION_FIELDS)
        self.assertIn('wait：ms', engine.ACTION_FIELDS_TEXT)


class NavWait(unittest.TestCase):
    def test_waits_until_next_menu_visible(self):
        class P:
            def __init__(self): self.n = 0
            def wait_for_timeout(self, ms): self.n += 1
        page = P()
        texts = iter(['订单履约 首页', '订单履约 活动管理'])
        with mock.patch.object(engine, '_body_text_safe', side_effect=lambda p: next(texts, '活动管理')):
            engine.wait_for_next_nav(page, '活动管理', timeout_ms=5000)  # 第二次轮询出现，不超时

    def test_timeout_when_menu_never_appears(self):
        class P:
            def wait_for_timeout(self, ms): pass
        with mock.patch.object(engine, '_body_text_safe', return_value='达人管理'):
            with self.assertRaises(TimeoutError):
                engine.wait_for_next_nav(P(), '活动管理', timeout_ms=300)


class DataTable(unittest.TestCase):
    def test_spec_data_and_whole_value_ref(self):
        from page_patrol import store
        text = """# x

## 数据约定
| 字段 | 来源 | 值 |
|---|---|---|
| 活动名称 | 描述中约定 | 自动化测试{{ts}} |
| 主推国家 | 描述中约定 | 美国 |
"""
        with tempfile.NamedTemporaryFile('w', suffix='.md', delete=False, encoding='utf-8') as f:
            f.write(text)
        try:
            data = engine.spec_data(f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual(data, {'活动名称': '自动化测试{{ts}}', '主推国家': '美国'})
        ok = {'reason': 'x', 'actions': [{'action': 'type', 'label': '活动名称', 'value': '${inputs.活动名称}'}], 'give_up': False}
        store.validate_ai_decision(ok, allowed_inputs=['活动名称'], allowed_fields=engine.ACTION_FIELDS)
        bad = {'reason': 'x', 'actions': [{'action': 'type', 'label': '活动名称', 'value': '自动化测试${inputs.活动名称}'}], 'give_up': False}
        with self.assertRaises(ValueError):
            store.validate_ai_decision(bad, allowed_inputs=['活动名称'], allowed_fields=engine.ACTION_FIELDS)


class NavTimeoutMessage(unittest.TestCase):
    def test_message_names_click_target_and_page(self):
        class P:
            url = 'https://x/order'
        with mock.patch.object(engine, '_body_text_safe', return_value='达人管理 线索平台'):
            msg = engine.nav_timeout_message(P(), '订单履约', '活动管理', None)
        self.assertIn('点击「订单履约」', msg)
        self.assertIn('等待下一级菜单「活动管理」', msg)
        self.assertIn('https://x/order', msg)
        self.assertIn('达人管理', msg)


class ActiveContract(unittest.TestCase):
    def test_ai_contract_uses_current_shared_nickname_cache(self):
        from page_patrol import description_flow

        text = engine._contract_text()
        self.assertIn('kol_sys.nickname', text)
        self.assertIn('${inputs.达人昵称}', text)
        self.assertIn('last_upload.nickname', text)  # 文中要求禁止使用旧键
        self.assertIn('写入边界', text)
        # AI 工作台拆解和页面动作探索都必须实际加载这份约定。
        decompose_system = description_flow.decompose_messages([])[0]['content']
        self.assertIn('kol_sys.nickname', decompose_system)
        self.assertIn('第 3 节需求拆解与多轮对话', description_flow.DECOMPOSE_PROMPT)
        self.assertIn('新输出不得使用字符串步骤或函数调用伪代码', description_flow.DECOMPOSE_PROMPT)

    def test_workbench_steps_use_supported_natural_language_grammar(self):
        good = '''## 操作步骤
1. 点击「达人管理」（导航）
2. 录入「达人昵称」为「${inputs.达人昵称}」
3. 点击行内「发起合作」
'''
        bad = '''## 操作步骤
1. click(label="达人管理")
2. type(label="达人昵称", value="${inputs.nickname}")
'''
        self.assertEqual(engine.check_draft_sentences(good), [])
        self.assertEqual(engine.check_draft_sentences(bad), [
            'click(label="达人管理")',
            'type(label="达人昵称", value="${inputs.nickname}")',
        ])


class MultimodalDecompose(unittest.TestCase):
    def test_user_screenshots_are_added_to_latest_user_message(self):
        from page_patrol import description_flow

        image_block = {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,test'}}
        with mock.patch.object(engine, '_hint_image_blocks', return_value=[image_block]) as encode:
            messages = description_flow.decompose_messages(
                [{'role': 'user', 'content': '图二'}], hint_images=['/logs/diagram-2.png'])

        encode.assert_called_once_with(['/logs/diagram-2.png'])
        self.assertEqual(messages[-1]['role'], 'user')
        self.assertIsInstance(messages[-1]['content'], list)
        self.assertIn({'type': 'text', 'text': '图二'}, messages[-1]['content'])
        self.assertIn(image_block, messages[-1]['content'])


class ActiveNavigation(unittest.TestCase):
    def test_retry_annotations_do_not_turn_nav_step_into_operation(self):
        spec_text = '''# 达人管理--达人库--发起合作

## 页面路径
达人管理--达人库

## 操作步骤
1. 点击「达人管理」（导航）（补充：按当前页面重新识别）（补充：按当前页面重新识别）
2. 点击「查询」
'''
        self.assertEqual(engine.check_draft_sentences(spec_text), [])
        _page, steps = engine.parse_spec_text(spec_text)
        self.assertEqual(steps[0]['kind'], 'nav')
        self.assertEqual(steps[0]['target'], '达人管理')
        self.assertEqual(steps[0]['text'], '点击「达人管理」（导航）')

    def test_nav_click_is_executed_and_recorded_without_page_change(self):
        page = _StubPage()
        lib = _lib_with([_m('m_0001', '达人管理', 'click', {'label': '达人管理'})])
        plan = {'nodes': []}
        step = {'seq': 1, 'kind': 'nav', 'page': '达人管理--达人库', 'target': '达人管理',
                'text': '点击「达人管理」（导航）', 'action': 'click', 'intent': False}
        events = []

        with mock.patch.object(engine, 'page_snapshot', return_value={'url': 'same', 'controls': set()}), \
             mock.patch.object(engine, 'exec_method') as click, \
             mock.patch.object(engine, 'ai_propose') as ai:
            status, _info, pending = engine.run_session(
                page, [step], plan, lib, {}, None, 'marker', 1, False, lambda _text: None,
                progress=events.append, scene_lib={'scenes': []})

        self.assertEqual(status, 'done')
        click.assert_called_once()
        self.assertEqual(pending, [])
        self.assertEqual(events[0]['status'], 'ok')
        self.assertEqual(events[0]['source'], '复用')
        self.assertIn('页面状态未变化', events[0]['detail'])
        self.assertEqual(plan['nodes'][0]['method_id'], 'm_0001')
        ai.assert_not_called()

    def test_ai_nav_click_no_change_is_accepted_and_recorded(self):
        page = _StubPage()
        lib = _lib_with([])
        plan = {'nodes': []}
        step = {'seq': 1, 'kind': 'nav', 'page': '达人管理--达人库', 'target': '达人管理',
                'text': '点击「达人管理」（导航）', 'action': 'click', 'intent': False}
        events = []
        decision = {'give_up': False, 'actions': [{'action': 'click', 'label': '达人管理'}]}

        with mock.patch.object(engine, 'page_snapshot', return_value={'url': 'same', 'controls': set()}), \
             mock.patch.object(engine, 'ai_propose', return_value=decision), \
             mock.patch.object(engine, 'exec_ai_action') as click:
            status, _info, pending = engine.run_session(
                page, [step], plan, lib, {}, None, 'marker', 1, False, lambda _text: None,
                progress=events.append, scene_lib={'scenes': []})

        self.assertEqual(status, 'done')
        click.assert_called_once()
        self.assertEqual(len(pending), 1)
        self.assertEqual(plan['nodes'][0]['target'], '达人管理')
        self.assertEqual(events[0]['status'], 'ok')
        self.assertIn('页面状态未变化', events[0]['detail'])


class HintImages(unittest.TestCase):
    def test_hint_image_is_encoded_as_gateway_compatible_data_url(self):
        from base_utils import logger_base

        with tempfile.TemporaryDirectory() as d:
            image_path = os.path.join(d, 'reference.png')
            with open(image_path, 'wb') as f:
                f.write(b'\x89PNG\r\n\x1a\nimage-data')
            with mock.patch.object(logger_base, '_log_dir', d):
                blocks = engine._hint_image_blocks([image_path])

        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]['type'], 'image_url')
        self.assertTrue(blocks[0]['image_url']['url'].startswith('data:image/png;base64,'))

    def test_hint_image_rejects_paths_outside_log_directory(self):
        from base_utils import logger_base

        with tempfile.TemporaryDirectory() as allowed, tempfile.TemporaryDirectory() as outside:
            image_path = os.path.join(outside, 'reference.png')
            with open(image_path, 'wb') as f:
                f.write(b'\x89PNG\r\n\x1a\nimage-data')
            with mock.patch.object(logger_base, '_log_dir', allowed):
                with self.assertRaisesRegex(ValueError, '路径无效'):
                    engine._hint_image_blocks([image_path])


class PickDate(unittest.TestCase):
    def test_pick_date_accepted_by_ai_whitelist(self):
        from page_patrol import store
        store.validate_ai_decision({'reason': 'x', 'actions': [{'action': 'pick_date', 'label': '开始日期', 'value': '2026-11-01'}], 'give_up': False},
                                   allowed_fields=engine.ACTION_FIELDS)
        self.assertIn('pick_date', engine.ACTION_FIELDS)

    def test_pick_date_rejects_non_iso_format(self):
        from apps.case_govern.case_runner import explorer
        class P: pass
        with self.assertRaises(explorer.ExploreError):
            explorer._pick_date(P(), '开始日期', '2026年11月1日')


if __name__ == '__main__':
    unittest.main()
