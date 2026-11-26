# -*- coding: utf-8 -*-
"""方法库与预期 JSON 纯逻辑单元测试（不启动浏览器、不调用 AI）。运行：venv/bin/python -m unittest page_patrol.tests.test_store"""
import os
import tempfile
import unittest

from page_patrol import store as S


def _m(mid, target='行内「创建订单」按钮', action='click_row', status='active', success=0, fail=0, last=None, consec=0):
    return {'id': mid, 'target': target, 'action': action, 'spec': {'label': '创建订单'}, 'anchor': {}, 'verify': {},
            'source': 'manual', 'status': status,
            'stats': {'success': success, 'fail': fail, 'consec_locate_fail': consec, 'last_used': last}}


class Normalize(unittest.TestCase):
    def test_suffix_and_width(self):
        self.assertEqual(S.normalize_target('行内 「创建订单」按钮'), S.normalize_target('行内「创建订单」'))
        self.assertEqual(S.normalize_target('ＡＢ'), 'AB')


class Candidates(unittest.TestCase):
    def test_active_only_sorted_and_limited(self):
        lib = {'methods': [_m('m_1', success=1, fail=9), _m('m_2', success=9, fail=1),
                           _m('m_3', status='disabled', success=10), _m('m_4', action='click'),
                           _m('m_5', success=5, fail=5), _m('m_6', success=2, fail=8)]}
        ids = [m['id'] for m in S.candidates(lib, '行内「创建订单」按钮', 'click_row')]
        self.assertEqual(ids, ['m_2', 'm_5', 'm_6'])  # disabled 与其他动作被过滤，最多 3 个

    def test_last_used_breaks_tie(self):
        lib = {'methods': [_m('m_1', success=1, last='2026-11-01 00:00:00'), _m('m_2', success=1, last='2026-11-10 00:00:00')]}
        self.assertEqual(S.candidates(lib, '行内「创建订单」按钮', 'click_row')[0]['id'], 'm_2')


class RecordAndDisable(unittest.TestCase):
    def test_three_locate_fails_with_low_rate_disables(self):
        lib = {'methods': [_m('m_1', success=0, fail=0)]}
        self.assertIsNone(S.record_result(lib, 'm_1', False, 'locate'))
        self.assertIsNone(S.record_result(lib, 'm_1', False, 'locate'))
        self.assertEqual(S.record_result(lib, 'm_1', False, 'locate'), 'disabled')
        self.assertEqual(lib['methods'][0]['status'], 'disabled')

    def test_verify_fail_not_counted(self):
        lib = {'methods': [_m('m_1')]}
        for _ in range(5):
            S.record_result(lib, 'm_1', False, 'verify')
        self.assertEqual(lib['methods'][0]['status'], 'active')
        self.assertEqual(lib['methods'][0]['stats']['consec_locate_fail'], 0)

    def test_success_clears_consecutive(self):
        lib = {'methods': [_m('m_1', success=10, fail=0)]}
        S.record_result(lib, 'm_1', False, 'locate')
        S.record_result(lib, 'm_1', False, 'locate')
        S.record_result(lib, 'm_1', True)
        self.assertEqual(lib['methods'][0]['stats']['consec_locate_fail'], 0)
        self.assertEqual(lib['methods'][0]['status'], 'active')


class Promote(unittest.TestCase):
    def test_dedupe_same_target_and_spec(self):
        lib = {'methods': []}
        m1, new1 = S.promote(lib, '「保存」按钮', 'click', {'label': '保存'})
        m2, new2 = S.promote(lib, '「保存」', 'click', {'label': '保存'})
        self.assertTrue(new1)
        self.assertFalse(new2)
        self.assertEqual(m1['id'], m2['id'])
        self.assertEqual(len(lib['methods']), 1)
        self.assertEqual(m1['source'], 'ai_explore')

    def test_new_id_increments(self):
        lib = {'methods': [_m('m_0009')]}
        m, _ = S.promote(lib, '别的目标', 'click', {'label': 'x'})
        self.assertEqual(m['id'], 'm_0010')


class Whitelist(unittest.TestCase):
    def test_accepts_valid(self):
        obj = {'reason': '按行点击', 'actions': [{'action': 'click_row', 'row': '${inputs.达人昵称}', 'column': '操作', 'label': '创建订单'}], 'give_up': False}
        self.assertEqual(S.validate_ai_decision(obj, allowed_inputs=['达人昵称'])['actions'][0]['action'], 'click_row')

    def test_rejects_evaluate_and_unknown_field_and_undeclared_ref(self):
        bad = [
            {'reason': 'x', 'actions': [{'action': 'evaluate', 'label': 'x'}], 'give_up': False},
            {'reason': 'x', 'actions': [{'action': 'click', 'label': 'x', 'url': 'http://a'}], 'give_up': False},
            {'reason': 'x', 'actions': [{'action': 'type', 'label': 'x', 'value': '${inputs.未声明}'}], 'give_up': False},
            {'reason': 'x', 'actions': [{'action': 'type', 'label': 'x', 'value': '${foo.bar}'}], 'give_up': False},
            {'reason': 'x', 'actions': [{'action': 'click', 'label': 'x'}] * 16, 'give_up': False},
            {'reason': 'x', 'actions': [{'action': 'click', 'label': 'x'}], 'give_up': True},
            {'actions': [], 'give_up': True},
        ]
        for obj in bad:
            with self.assertRaises(ValueError, msg=str(obj)[:80]):
                S.validate_ai_decision(obj, allowed_inputs=['达人昵称'])

    def test_give_up_ok(self):
        self.assertTrue(S.validate_ai_decision({'reason': '无法完成', 'actions': [], 'give_up': True})['give_up'])


class PlanRepair(unittest.TestCase):
    def _plan(self):
        return {'goal': 'g', 'built_at': '', 'status': 'ready', 'nodes': [
            {'seq': 1, 'page': 'a', 'target': 't1', 'method_id': 'm_1', 'params': {}},
            {'seq': 2, 'page': 'a', 'target': 't2', 'method_id': 'm_2', 'params': {}},
            {'seq': 3, 'page': 'a', 'target': 't3', 'method_id': 'm_3', 'params': {}}]}

    def test_mark_broken_keeps_nodes(self):
        p = S.mark_broken(self._plan(), 2)
        self.assertEqual(p['status'], 'broken')
        self.assertEqual(len(p['nodes']), 3)

    def test_truncate_removes_failed_and_following(self):
        p = S.mark_broken(self._plan(), 2)
        removed = S.truncate_from(p, 2)
        self.assertEqual([n['seq'] for n in removed], [2, 3])
        self.assertEqual([n['seq'] for n in p['nodes']], [1])
        S.mark_ready(p)
        self.assertEqual(p['status'], 'ready')

    def test_no_progress(self):
        self.assertTrue(S.same_method_again('m_2', 'm_2', True))
        self.assertFalse(S.same_method_again('m_2', 'm_5', True))
        self.assertFalse(S.same_method_again('m_2', 'm_2', False))

    def test_check_refs(self):
        lib = {'methods': [_m('m_1', status='disabled')]}
        errs = S.check_plan_refs({'nodes': [{'seq': 1, 'page': 'a', 'method_id': 'm_1'}, {'seq': 2, 'page': 'a', 'method_id': 'm_9'}]}, {'a': lib})
        self.assertEqual(len(errs), 2)


class Storage(unittest.TestCase):
    def test_library_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            lib = {'page': '达人列表', 'module': '达人管理', 'methods': [_m('m_0001')]}
            S.save_library('达人管理', '达人列表', lib, base=d)
            back = S.load_library('达人管理', '达人列表', base=d)
            self.assertEqual(back['methods'][0]['id'], 'm_0001')
            self.assertEqual(S.load_library('达人管理', '不存在', base=d)['methods'], [])


if __name__ == '__main__':
    unittest.main()
