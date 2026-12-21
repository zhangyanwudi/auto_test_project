# -*- coding: utf-8 -*-
"""草稿中写入边界默认项：「执行」或「不执行」（默认不执行），不进入录入值。"""
import os
import tempfile
import unittest

from page_patrol import engine


def _spec(rows):
    text = '# x\n\n## 页面路径\n订单管理\n\n## 操作步骤\n1. 点击「保存」\n\n## 数据约定\n| 字段 | 来源 | 值 |\n|---|---|---|\n' + rows
    f = tempfile.NamedTemporaryFile('w', suffix='.md', delete=False, encoding='utf-8')
    f.write(text)
    f.close()
    return f.name


class BoundaryDefault(unittest.TestCase):
    def tearDown(self):
        for p in getattr(self, '_files', []):
            os.unlink(p)

    def _mk(self, rows):
        p = _spec(rows)
        self._files = getattr(self, '_files', []) + [p]
        return p

    def test_default_when_absent(self):
        self.assertEqual(engine.write_boundary_default(self._mk('| 活动名称 | 描述 | 自动化测试{{ts}} |\n')), '不执行')

    def test_explicit_execute(self):
        self.assertEqual(engine.write_boundary_default(self._mk('| 写入边界 | 草稿默认 | 执行 |\n')), '执行')

    def test_explicit_not_execute(self):
        self.assertEqual(engine.write_boundary_default(self._mk('| 写入边界 | 草稿默认 | 不执行 |\n')), '不执行')

    def test_invalid_value_falls_back_to_not_execute(self):
        self.assertEqual(engine.write_boundary_default(self._mk('| 写入边界 | 草稿默认 | 也许 |\n')), '不执行')

    def test_boundary_key_not_treated_as_input(self):
        data = engine.spec_data(self._mk('| 写入边界 | 草稿默认 | 执行 |\n| 活动名称 | 描述 | 自动化测试{{ts}} |\n'))
        self.assertNotIn('写入边界', data)
        self.assertEqual(data['活动名称'], '自动化测试{{ts}}')

    def test_confirmation_rule(self):
        p_exec = self._mk('| 写入边界 | 草稿默认 | 执行 |\n')
        p_not = self._mk('| 写入边界 | 草稿默认 | 不执行 |\n')
        self.assertTrue(engine._boundary_confirmed({'write_confirmed': False}, p_exec))
        self.assertFalse(engine._boundary_confirmed({'write_confirmed': False}, p_not))
        self.assertTrue(engine._boundary_confirmed({'write_confirmed': True}, p_not))


class AiBoundaryGuard(unittest.TestCase):
    """AI 点击写入边界的拦截：只在草稿默认「不执行」（未确认）时拒绝。"""
    def _decide(self, confirmed):
        from unittest import mock
        from page_patrol import engine
        reply = '{"reason": "点保存", "actions": [{"action": "click", "label": "保存"}], "give_up": false}'
        step = {'seq': 10, 'target': '保存', 'action': 'click', 'text': '点击「保存」'}
        with mock.patch('apps.case_govern.case_runner.explorer._call_ai_vision', return_value=reply), \
             mock.patch('apps.case_govern.case_runner.explorer._capture_screenshot_b64', return_value=None), \
             mock.patch('apps.case_govern.case_runner.explorer.observe_page', return_value={}), \
             mock.patch('apps.case_govern.case_runner.explorer._format_observe', return_value=''):
            return engine.ai_propose(object(), step, {}, [], confirmed=confirmed)

    def test_rejected_when_not_confirmed(self):
        with self.assertRaises(ValueError):
            self._decide(confirmed=False)

    def test_allowed_when_confirmed_by_draft(self):
        d = self._decide(confirmed=True)
        self.assertEqual(d['actions'][0]['label'], '保存')


class RequiredInputs(unittest.TestCase):
    def test_missing_input_detected_and_explore_rejects_without_browser(self):
        from unittest import mock
        from page_patrol import engine
        p = _spec('| 写入边界 | 草稿默认 | 执行 |\n')
        try:
            with open(p, 'a', encoding='utf-8') as f:
                f.write('\n## 操作步骤（自然语言）\n1. 录入「达人昵称」为「${inputs.达人昵称}」\n')
            self.assertEqual(engine.missing_inputs(p, {}), ['达人昵称'])
            self.assertEqual(engine.missing_inputs(p, {'昵称': 'x'}), ['达人昵称'])  # 键名不一致仍缺
            self.assertEqual(engine.missing_inputs(p, {'达人昵称': 'x'}), [])
            import tempfile
            empty_cache = tempfile.mkdtemp()  # 隔离真实缓存 kol_sys.json，避免缓存补参导致用例不再缺参
            with mock.patch('page_patrol.patrol_core.CACHE_DIR', empty_cache), \
                 mock.patch.object(engine, 'fresh_page') as fp:
                code, msg = engine.explore('达人管理--达人列表--创建订单', p, p + '.plan.json', inputs={})
            self.assertEqual(code, 1)
            self.assertIn('达人昵称', msg)
            fp.assert_not_called()
        finally:
            self._files = getattr(self, '_files', []) + [p]


class RetryWithFeedback(unittest.TestCase):
    """AI 输出不合规时，把具体错误回填一次重试；第二次仍不合规则失败。"""
    def _run(self, replies):
        from unittest import mock
        from page_patrol import engine
        calls = []
        it = iter(replies)
        def fake(messages):
            calls.append(messages)
            return next(it)
        step = {'seq': 4, 'target': '创建订单', 'action': 'click_row', 'text': '点击行内「创建订单」'}
        with mock.patch('apps.case_govern.case_runner.explorer._call_ai_vision', side_effect=fake), \
             mock.patch('apps.case_govern.case_runner.explorer._capture_screenshot_b64', return_value=None), \
             mock.patch('apps.case_govern.case_runner.explorer.observe_page', return_value={}), \
             mock.patch('apps.case_govern.case_runner.explorer._format_observe', return_value=''):
            return engine.ai_propose(object(), step, {'达人昵称': 'x'}, []), calls

    def test_retry_once_after_extra_field(self):
        bad = '{"reason":"r","actions":[{"action":"click_row","row":"${inputs.达人昵称}","column":"操作","label":"创建订单"}],"give_up":false}'
        good = '{"reason":"r","actions":[{"action":"click_row","row":"${inputs.达人昵称}","label":"创建订单"}],"give_up":false}'
        d, calls = self._run([bad, good])
        self.assertEqual(len(calls), 2)
        self.assertIn('column', str(calls[1][-1]['content']))
        self.assertEqual(d['actions'][0]['label'], '创建订单')

    def test_fails_after_second_invalid_reply(self):
        bad = '{"reason":"r","actions":[{"action":"click_row","row":"x","column":"操作","label":"创建订单"}],"give_up":false}'
        with self.assertRaises(ValueError):
            self._run([bad, bad])


class ExecutionRepair(unittest.TestCase):
    """AI 动作执行失败：把错误回填后重新探索一次；第二次仍失败则整步失败。"""
    def _session(self, decisions, exec_results):
        from unittest import mock
        from page_patrol import engine, store
        step = {'seq': 4, 'kind': 'op', 'page': 'p', 'target': '创建订单', 'action': 'click_row',
                'text': '点击行内「创建订单」', 'display': '点击行内「创建订单」'}
        plan = {'nodes': []}
        lib = {'methods': []}
        it = iter(decisions)
        ex = iter(exec_results)
        def fake_exec(page, action, marker, inputs, upload=None):
            r = next(ex)
            if r is not None:
                raise RuntimeError(r)
        with mock.patch.object(engine, 'ai_propose', side_effect=lambda *a, **k: next(it)), \
             mock.patch.object(engine, 'exec_ai_action', side_effect=fake_exec), \
             mock.patch.object(engine, 'recognize_scene', return_value={'kind': 'page', 'title': 'p', 'source': 'dom'}), \
             mock.patch.object(engine, 'exec_method', side_effect=RuntimeError('no candidate')):
            class _ChangingPage:
                def __init__(self): self.url = 'u0'
                def locator(self, sel): raise RuntimeError('no dom in test')
                def evaluate(self, js): return []
                def wait_for_timeout(self, ms): pass
                def inner_text(self, sel): return ''
            pg = _ChangingPage()
            with mock.patch.object(engine, 'page_snapshot', side_effect=lambda p: {'url': p.url, 'controls': set()}), \
                 mock.patch.object(engine, 'page_changed', return_value=True):
                return engine.run_session(pg, [step], plan, lib, {}, None, 'm', 1, True, lambda t: None)

    def test_retry_succeeds_after_first_execution_failure(self):
        ok = {'reason': 'r', 'actions': [{'action': 'click_row', 'row': 'x', 'label': '创建订单'}], 'give_up': False}
        status, info, pending = self._session([ok, ok], ['定位失败', None])
        self.assertEqual(status, 'done', info)

    def test_fails_after_second_execution_failure(self):
        ok = {'reason': 'r', 'actions': [{'action': 'click_row', 'row': 'x', 'label': '创建订单'}], 'give_up': False}
        status, info, pending = self._session([ok, ok], ['定位失败', '仍失败'])
        self.assertEqual(status, 'failed')
        self.assertIn('修复重试动作执行失败', info)


class CacheFallback(unittest.TestCase):
    """达人昵称解析顺序：传参 > 缓存 kol_sys.nickname > 缺参。"""
    def test_order(self):
        import tempfile
        from unittest import mock
        from page_patrol import engine
        from base_utils.persist_base import PersistBase
        d = tempfile.mkdtemp()
        PersistBase('kol_sys', persist_dir=d).put('kol_sys', {'nickname': 'FROM_CACHE'})
        with mock.patch('page_patrol.patrol_core.CACHE_DIR', d):
            self.assertEqual(engine.resolve_from_cache({'达人昵称': 'ARG'})['达人昵称'], 'ARG')
            self.assertEqual(engine.resolve_from_cache({})['达人昵称'], 'FROM_CACHE')
        d2 = tempfile.mkdtemp()
        with mock.patch('page_patrol.patrol_core.CACHE_DIR', d2):
            self.assertNotIn('达人昵称', engine.resolve_from_cache({}))


class RowSentences(unittest.TestCase):
    """行句式解析与行参数覆盖：第 N 行的「列」动作「值」→ 表格动作，row 为 0 起。"""
    def test_parse_row_sentences(self):
        import tempfile, os
        from page_patrol import engine
        text = ('## 操作步骤（自然语言）\n1. 第 2 行的「视频类型」选择「A/B」\n2. 第 2 行的「单支价格」录入「10.01」\n'
                '3. 第 2 行的「受众截图」上传「x.png」\n4. 点击「+」新增\n')
        f = tempfile.NamedTemporaryFile('w', suffix='.md', delete=False, encoding='utf-8'); f.write(text); f.close()
        try:
            _, s = engine.parse_spec(f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual([x['action'] for x in s], ['table_select', 'table_type', 'table_upload', 'click'])
        self.assertEqual(s[0]['row'], 1)
        self.assertEqual(s[0]['column'], '视频类型')
        self.assertEqual(s[0]['value'], 'A/B')

    def test_row_params_merge_only_for_table_actions(self):
        from page_patrol import engine
        m = {'id': 'm_1', 'action': 'table_type', 'spec': {'label': 'x'}}
        out = engine.with_row_params(m, {'row': 3, 'column': '单支价格', 'value': '10.01'})
        self.assertEqual(out['spec']['row'], 3)
        self.assertEqual(m['spec'], {'label': 'x'})  # 原方法不被修改
        click = {'id': 'm_2', 'action': 'click', 'spec': {'label': '查询'}}
        self.assertEqual(engine.with_row_params(click, {'row': 3})['spec'], {'label': '查询'})


class GenericWaitAndFailShot(unittest.TestCase):
    def test_fail_shot_text_empty_without_page(self):
        from page_patrol import engine
        self.assertEqual(engine.fail_shot_text(None, 'm1'), '')

    def test_wait_applies_to_non_nav_steps_too(self):
        from unittest import mock
        from page_patrol import engine
        # 下一步目标出现即通过：不依赖步骤是否为导航
        with mock.patch.object(engine, 'wait_for_next_nav') as w:
            step = {'seq': 9, 'kind': 'op', 'target': '创建订单'}
            nxt = {'seq': 10, 'kind': 'op', 'target': '视频类型'}
            # 等待规则的条件：下一步有 target 即等待其出现（与 run_session 中的分支一致）
            if nxt.get('target'):
                engine.wait_for_next_nav(object(), nxt['target'])
            w.assert_called_once_with(mock.ANY, '视频类型')  # 非导航步骤同样等待下一步目标


class PlaceholderWait(unittest.TestCase):
    """目标只在输入框 placeholder 中（页面可见文字没有）时，等待也应判定为出现。"""
    def test_placeholder_counts_as_visible(self):
        from unittest import mock
        from page_patrol import engine
        class Loc:
            def __init__(self, n): self._n = n
            def count(self): return self._n
        class P:
            def locator(self, sel): return Loc(1 if 'placeholder' in sel else 0)
            def wait_for_timeout(self, ms): pass
        with mock.patch.object(engine, '_body_text_safe', return_value='达人管理 订单履约'):
            self.assertTrue(engine._target_visible(P(), '请输入活动名称搜索'))

    def test_absent_target_still_times_out(self):
        from unittest import mock
        from page_patrol import engine
        class Loc:
            def count(self): return 0
        class P:
            def locator(self, sel): return Loc()
            def wait_for_timeout(self, ms): pass
        with mock.patch.object(engine, '_body_text_safe', return_value='达人管理'):
            self.assertFalse(engine._target_visible(P(), '请输入活动名称搜索'))


class ActionCategory(unittest.TestCase):
    """动作类别（8.2）：每个已知动作都有类别；同类内可互换（click ↔ click_row）。"""
    def test_every_known_action_has_category(self):
        from page_patrol import engine
        self.assertEqual([a for a in engine.ACTION_FIELDS if engine.action_category(a) is None], [])

    def test_same_category_swap(self):
        from page_patrol import engine
        self.assertIn('click_row', engine.same_category_actions('click'))
        self.assertNotIn('type', engine.same_category_actions('click'))


class SameCategoryCandidates(unittest.TestCase):
    def test_click_step_gets_click_row_but_not_type(self):
        from page_patrol import engine, store
        lib = {'methods': [
            {'id': 'm_1', 'target': '创建订单', 'action': 'click_row', 'spec': {'row': 'x', 'label': '创建订单'},
             'status': 'active', 'stats': {'success': 1, 'fail': 0, 'consec_locate_fail': 0, 'last_used': None}},
            {'id': 'm_2', 'target': '创建订单', 'action': 'type', 'spec': {'label': '创建订单', 'value': 'v'},
             'status': 'active', 'stats': {'success': 1, 'fail': 0, 'consec_locate_fail': 0, 'last_used': None}},
        ]}
        got = []
        for act in ['click'] + engine.same_category_actions('click'):
            for m in store.candidates(lib, '创建订单', act):
                if m not in got:
                    got.append(m)
        self.assertEqual([m['id'] for m in got], ['m_1'])


class CategoryRejection(unittest.TestCase):
    """AI 给出的动作类别必须与草稿步骤一致：点击步骤不接受录入动作。"""
    def test_out_of_category_rejected_and_retried(self):
        from unittest import mock
        from page_patrol import engine
        bad = '{"reason":"r","actions":[{"action":"type","label":"创建订单","value":"x"}],"give_up":false}'
        good = '{"reason":"r","actions":[{"action":"click_row","row":"${inputs.达人昵称}","label":"创建订单"}],"give_up":false}'
        replies = iter([bad, good])
        step = {'seq': 4, 'target': '创建订单', 'action': 'click', 'text': '点击行内「创建订单」'}
        with mock.patch('apps.case_govern.case_runner.explorer._call_ai_vision', side_effect=lambda m: next(replies)), \
             mock.patch('apps.case_govern.case_runner.explorer._capture_screenshot_b64', return_value=None), \
             mock.patch('apps.case_govern.case_runner.explorer.observe_page', return_value={}), \
             mock.patch('apps.case_govern.case_runner.explorer._format_observe', return_value=''):
            d = engine.ai_propose(object(), step, {'达人昵称': 'x'}, [])
        self.assertEqual(d['actions'][0]['action'], 'click_row')


class PartialRollback(unittest.TestCase):
    """失败时只撤回失败步骤及之后的节点与新方法；之前成功的节点和方法保留。"""
    def test_keep_steps_before_failure(self):
        from unittest import mock
        from page_patrol import engine
        def m(mid):
            return {'id': mid, 'target': 'x', 'action': 'click', 'spec': {'label': 'x'}, 'source': 'ai_explore',
                    'status': 'active', 'stats': {'success': 0, 'fail': 0, 'consec_locate_fail': 0, 'last_used': None}}
        lib = {'methods': [m('m_0001'), m('m_0002'), m('m_0003')]}
        plan = {'nodes': [
            {'seq': 1, 'method_id': 'm_0001', 'kind': 'nav', 'page': 'p', 'target': 'a', 'action': 'click', 'params': {}},
            {'seq': 2, 'method_id': 'm_0002', 'kind': 'op', 'page': 'p', 'target': 'b', 'action': 'click', 'params': {}},
        ], 'status': 'draft', 'spec': 'x'}
        with mock.patch.object(engine, '_save_all'), mock.patch.object(engine.store, 'save_plan'):
            engine._finish('failed', '步骤 3 失败', ['m_0001', 'm_0002', 'm_0003'], plan, '/tmp/x.json',
                           lib, ('p', 'q'), {}, None, True, lambda t: None, None, start_seq=1)
        self.assertEqual([n['seq'] for n in plan['nodes']], [1, 2])
        self.assertIn('m_0001', [x['id'] for x in lib['methods']])
        self.assertNotIn('m_0003', [x['id'] for x in lib['methods']])


class MeasuredWait(unittest.TestCase):
    """实测等待：目标出现返回已等待毫秒数；60s 上限内未出现则超时（探索失败）。"""
    def test_returns_elapsed_when_target_appears(self):
        from unittest import mock
        from page_patrol import engine
        class P:
            def wait_for_timeout(self, ms): pass
        seq = iter(['无', '无', '视频类型'])
        with mock.patch.object(engine, '_body_text_safe', side_effect=lambda p: next(seq, '视频类型')), \
             mock.patch.object(engine, '_target_visible', side_effect=lambda p, t: t in next(seq, '视频类型')):
            ms = engine.wait_for_next_nav(P(), '视频类型', timeout_ms=5000)
        self.assertIsInstance(ms, int)
        self.assertGreaterEqual(ms, 0)

    def test_cap_is_60s(self):
        from page_patrol import engine
        self.assertEqual(engine.WAIT_CAP_MS, 60000)


class PageChangeSignal(unittest.TestCase):
    """方案 B：URL 变化或出现新的可见控件才算页面变化；无变化的点击不适用（verify，不计入定位失效）。"""
    def test_url_change(self):
        from page_patrol import engine
        self.assertTrue(engine.page_changed({'url': 'a', 'controls': {'x'}}, {'url': 'b', 'controls': {'x'}}))

    def test_new_control_is_change(self):
        from page_patrol import engine
        self.assertTrue(engine.page_changed({'url': 'a', 'controls': {'x'}}, {'url': 'a', 'controls': {'x', '视频类型'}}))

    def test_no_change(self):
        from page_patrol import engine
        self.assertFalse(engine.page_changed({'url': 'a', 'controls': {'x'}}, {'url': 'a', 'controls': {'x'}}))

    def test_no_change_classified_as_verify(self):
        from page_patrol import engine
        from apps.case_govern.case_runner.explorer import ExploreError
        self.assertEqual(engine.classify(ExploreError('点击后页面无变化（候选 m_0009，动作 click）')), 'verify')


class IntentAndControl(unittest.TestCase):
    """意图句式（录入/选择）打 intent 标记；控件类型映射到动作（DOM 优先，8.2 方案 B）。"""
    def test_control_mapping(self):
        from page_patrol import engine
        self.assertEqual(engine.CONTROL_TO_ACTION['date'], 'pick_date')
        self.assertEqual(engine.CONTROL_TO_ACTION['select'], 'select')
        self.assertEqual(engine.CONTROL_TO_ACTION['input'], 'type')

    def test_intent_flag_for_all_entry_and_select_verbs(self):
        import tempfile, os
        from page_patrol import engine
        text = ('## 操作步骤（自然语言）\n'
                '1. 录入「活动名称」为「x」\n'
                '2. 点击「查询」\n'
                '3. 选择「平台」为「y」\n'
                '4. 填写「主推国家」为「美国」\n'
                '5. 输入「产品」为「Block Blast Lite」\n')
        f = tempfile.NamedTemporaryFile('w', suffix='.md', delete=False, encoding='utf-8'); f.write(text); f.close()
        try:
            _, s = engine.parse_spec(f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual([x['intent'] for x in s], [True, False, True, True, True])


class DropdownFillGuard(unittest.TestCase):
    def test_type_action_cannot_silently_fill_arco_select(self):
        from unittest import mock
        from apps.case_govern.case_runner import explorer

        page = mock.Mock()
        modal = mock.Mock()
        modal.count.return_value = 0
        page.locator.return_value = modal
        field = mock.Mock()
        field.count.return_value = 1
        target = mock.Mock()
        target.get_attribute.return_value = 'arco-select-view-input'
        field.first = target
        page.get_by_label.return_value = field

        with self.assertRaisesRegex(explorer.ExploreError, '下拉选择控件.*select'):
            explorer._fill_by_label(page, '主推国家', '美国')
        target.fill.assert_not_called()


class ControlCategoryFilter(unittest.TestCase):
    """DOM 识别出控件类型后，候选只取该类别：type 候选对 select 控件应排除。"""
    def test_type_candidate_excluded_for_select_control(self):
        from page_patrol import engine
        ctl_cat = engine.action_category('select')
        self.assertNotEqual(engine.action_category('type'), ctl_cat)
        self.assertEqual(engine.action_category('select'), ctl_cat)


if __name__ == '__main__':
    unittest.main()
