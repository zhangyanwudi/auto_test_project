# -*- coding: utf-8 -*-
"""巡检工作台修复流程测试。"""
import os
import tempfile
from unittest import mock

from django.test import SimpleTestCase

from apps.patrol import services
from page_patrol import engine, store


CASE_NAME = '订单履约--活动管理--新建活动'
SPEC = '''# 订单履约--活动管理--新建活动

## 页面路径
订单履约--活动管理

## 数据约定
| 字段 | 来源 | 值 |
|---|---|---|
| 活动名称 | 固定值 | 测试活动 |
| 写入边界 | 默认 | 不执行 |
'''
INITIAL_STEPS = [
    '点击「订单履约」（导航）',
    '点击「活动管理」（导航）',
    '点击「新建」',
    '录入「活动名称」为「测试活动」',
    '选择「主推国家」为「美国」',
    '选择「产品」为「产品 A」',
    '选择「自动履约时间」开始日期',
    '选择「自动履约时间」结束日期',
    '点击「保存」',
]


class RepairSuffixTests(SimpleTestCase):
    def test_rewrite_plan_suffix_keeps_conventions_only_requirements(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            spec_path = os.path.join(temp_dir, 'case.md')
            plan_path = os.path.join(temp_dir, 'plan.json')
            with open(spec_path, 'w', encoding='utf-8') as f:
                f.write(SPEC)
            plan = store.new_plan(CASE_NAME)
            plan.update({'spec': spec_path, 'steps': INITIAL_STEPS,
                         'nodes': [{'seq': seq} for seq in range(1, 10)], 'status': 'ready'})
            store.save_plan(plan_path, plan)
            revised_suffix = [
                '选择「自动履约时间」的日期范围为「2026-01-01 至 2026-01-31」',
                '点击「保存」',
            ]
            with mock.patch.object(services, 'decompose', return_value=(CASE_NAME, revised_suffix, '已拆分')) as decompose:
                steps, _reply = services._rewrite_plan_suffix(
                    CASE_NAME, spec_path, plan_path, 7,
                    '第7步选择日期范围，第8步点击保存，删除原第8、9步',
                )

            self.assertEqual(steps[:6], INITIAL_STEPS[:6])
            self.assertEqual(steps[6:], revised_suffix)
            with open(spec_path, encoding='utf-8') as f:
                self.assertEqual(f.read(), SPEC)
            updated = store.load_plan(plan_path)
            self.assertEqual(updated['steps'], steps)
            self.assertEqual([node['seq'] for node in updated['nodes']], list(range(1, 7)))
            self.assertEqual(updated['status'], 'draft')
            _, parsed = engine.parse_plan_steps(spec_path, updated)
            self.assertEqual([step['text'] for step in parsed], steps)
            decompose.assert_called_once()
            self.assertIn('原后缀仅供理解', decompose.call_args.args[0])

