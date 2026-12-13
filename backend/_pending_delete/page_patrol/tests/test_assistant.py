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

## 操作步骤（自然语言）
1. 点击「新建合同」
2. 录入「合同名称」为「自动化测试{{ts}}」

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
        def fake_engine_explore(name, spec, plan, inputs=None, headless=True, budget_minutes=0, log=print,
                                progress=None, hint_images=None, start_url=None):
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


if __name__ == '__main__':
    unittest.main()
