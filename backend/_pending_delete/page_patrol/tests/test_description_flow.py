# -*- coding: utf-8 -*-
"""@基建平台巡检 描述驱动流水线单元测试（AI、探索、回放均为替身，不启动浏览器）。运行：venv/bin/python -m unittest page_patrol.tests.test_description_flow"""
import json
import unittest
from unittest import mock

from page_patrol import description_flow as df

GOOD = json.dumps({'name': '达人管理--达人列表--查询',
                   'steps': ['点击「达人管理」（导航）', '录入「达人昵称」为「自动化测试{{ts}}」', '点击「查询」']},
                  ensure_ascii=False)


class Parse(unittest.TestCase):
    def test_parses_and_validates(self):
        name, steps, reply = df.parse_decompose('前置说明\n' + GOOD + '\n后置')
        self.assertEqual(name, '达人管理--达人列表--查询')
        self.assertEqual(len(steps), 3)

    def test_rejects_bad_sentence(self):
        bad = json.dumps({'name': 'a--b--c', 'steps': ['随便点点']}, ensure_ascii=False)
        with self.assertRaises(ValueError) as cm:
            df.parse_decompose(bad)
        self.assertIn('句式', str(cm.exception))

    def test_rejects_bad_name(self):
        with self.assertRaises(ValueError):
            df.parse_decompose(json.dumps({'name': '两段', 'steps': ['点击「x」']}, ensure_ascii=False))


class BuildSpec(unittest.TestCase):
    def test_spec_is_parseable_by_engine(self):
        from page_patrol import engine
        import os, tempfile
        text = df.build_spec('达人管理--达人列表--查询', ['点击「达人管理」（导航）', '点击「查询」'])
        with tempfile.NamedTemporaryFile('w', suffix='.md', delete=False, encoding='utf-8') as f:
            f.write(text)
            path = f.name
        try:
            page, steps = engine.parse_spec(path)
        finally:
            os.unlink(path)
        self.assertEqual(page, '达人管理--达人列表')
        self.assertEqual([s['kind'] for s in steps], ['nav', 'op'])


class Run(unittest.TestCase):
    def test_explore_then_replay_then_gen(self):
        calls = []

        def ai(messages):
            calls.append(messages)
            return GOOD

        with mock.patch.object(df.assistant, 'save_requirements') as save, \
             mock.patch.object(df.assistant, 'explore', return_value={'code': 0, 'message': 'ok', 'log': []}), \
             mock.patch.object(df.assistant, 'replay', return_value={'code': 0, 'message': '回放成功', 'log': []}), \
             mock.patch.object(df.assistant, 'gen_case', return_value={'steps': 3, 'boundary_steps': 0}) as gen:
            out = df.run('达人管理里查询达人', ai, progress=lambda t: None)
        # 不再要求草稿格式：系统提示只讲 JSON 拆解（约定文件全文会附在后面，其中含「草稿」等词）
        prompt = calls[0][0]['content'].split('===== 约定文件全文 =====')[0]
        self.assertNotIn('草稿', prompt)
        self.assertIn('JSON', prompt)
        # 拆解规则来自约定文件：提示里要带上文档全文，而不是把规则写死在代码里
        self.assertIn('约定文件', calls[0][0]['content'])
        self.assertIn('最小步骤', calls[0][0]['content'])
        self.assertTrue(save.call_args.kwargs['auto'])
        gen.assert_called_once()
        self.assertEqual(out['replay']['code'], 0)

    def test_explore_failed_skips_replay_and_gen(self):
        with mock.patch.object(df.assistant, 'save_requirements'), \
             mock.patch.object(df.assistant, 'explore', return_value={'code': 1, 'message': '失败', 'log': []}), \
             mock.patch.object(df.assistant, 'replay') as rp, \
             mock.patch.object(df.assistant, 'gen_case') as gen:
            out = df.run('x', lambda m: GOOD)
        rp.assert_not_called()
        gen.assert_not_called()
        self.assertIsNone(out['replay'])

    def test_boundary_explore_still_replays(self):
        with mock.patch.object(df.assistant, 'save_requirements'), \
             mock.patch.object(df.assistant, 'explore', return_value={'code': 2, 'message': '边界', 'log': []}), \
             mock.patch.object(df.assistant, 'replay', return_value={'code': 2, 'message': '到边界', 'log': []}) as rp, \
             mock.patch.object(df.assistant, 'gen_case') as gen:
            out = df.run('x', lambda m: GOOD)
        rp.assert_called_once()
        gen.assert_not_called()  # 未 ready 不生成脚本
        self.assertEqual(out['replay']['code'], 2)


class CacheSteps(unittest.TestCase):
    """缓存步骤：写入 kol_sys.json，不交给引擎。"""

    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._patch = mock.patch('page_patrol.patrol_core.CACHE_DIR', self._tmp.name)
        self._patch.start()
        self.addCleanup(self._patch.stop)

    def _cached(self):
        from base_utils.persist_base import PersistBase
        return PersistBase(df.CACHE_NAME, persist_dir=self._tmp.name).get(df.CACHE_KEY) or {}

    def test_split_removes_cache_sentences(self):
        page, caches = df.split_cache_steps(
            ['点击「达人管理」', '缓存「达人昵称」为「ZnYan」', '缓存「达人昵称」'])
        self.assertEqual(page, ['点击「达人管理」'])
        self.assertEqual([c['field'] for c in caches], ['达人昵称', '达人昵称'])
        self.assertEqual(caches[0]['value'], 'ZnYan')

    def test_writes_explicit_value_as_nickname(self):
        written = df.apply_cache_steps(
            [{'text': '缓存「达人昵称」为「ZnYan」', 'field': '达人昵称', 'value': 'ZnYan'}], [])
        self.assertEqual(written, {'nickname': 'ZnYan'})
        self.assertEqual(self._cached()['nickname'], 'ZnYan')

    def test_value_falls_back_to_entered_value(self):
        written = df.apply_cache_steps(
            [{'text': '缓存「达人昵称」', 'field': '达人昵称', 'value': ''}],
            ['录入「达人昵称」为「自动化测试{{ts}}」'])
        self.assertTrue(written['nickname'].startswith('自动化测试'))
        self.assertNotIn('{{ts}}', written['nickname'])  # 缓存时已渲染

    def test_missing_value_raises(self):
        with self.assertRaises(ValueError) as cm:
            df.apply_cache_steps(
                [{'text': '缓存「达人昵称」', 'field': '达人昵称', 'value': ''}], ['点击「查询」'])
        self.assertIn('没有可缓存的值', str(cm.exception))

    def test_keeps_unrelated_keys(self):
        from base_utils.persist_base import PersistBase
        PersistBase(df.CACHE_NAME, persist_dir=self._tmp.name).put(
            df.CACHE_KEY, {'last_order': {'order_id': 'x'}})
        df.apply_cache_steps([{'text': 'x', 'field': '达人昵称', 'value': 'A'}], [])
        cached = self._cached()
        self.assertEqual(cached['nickname'], 'A')
        self.assertEqual(cached['last_order'], {'order_id': 'x'})


if __name__ == '__main__':
    unittest.main()
