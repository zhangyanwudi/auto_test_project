# -*- coding: utf-8 -*-
"""结构化值（页面巡检方案 5.2）：literal / run / cache 三种来源，全部经 page_patrol.values 解析。

运行：venv/bin/python -m unittest page_patrol.tests.test_values
"""
import os
import shutil
import tempfile
import unittest

from page_patrol import values as V


class ResolveLiteralAndRun(unittest.TestCase):
    def setUp(self):
        self.ctx = V.RunContext(user_name='u1', ts='20261213100000')

    def test_literal_is_returned_as_is(self):
        self.assertEqual(V.resolve({'kind': 'literal', 'text': 'auto_2026'}, self.ctx), 'auto_2026')

    def test_run_ts_and_user_name(self):
        self.assertEqual(V.resolve({'kind': 'run', 'name': 'ts'}, self.ctx), '20261213100000')
        self.assertEqual(V.resolve({'kind': 'run', 'name': 'user_name'}, self.ctx), 'u1')

    def test_ts_is_generated_once_per_context(self):
        ctx = V.RunContext()
        self.assertEqual(V.resolve({'kind': 'run', 'name': 'ts'}, ctx),
                         V.resolve({'kind': 'run', 'name': 'ts'}, ctx))

    def test_unknown_run_variable_rejected(self):
        with self.assertRaises(V.ValueError_):
            V.resolve({'kind': 'run', 'name': 'nope'}, self.ctx)

    def test_bad_structures_rejected(self):
        bad = [
            'auto_2026',                                   # 字符串：旧写法，不再支持
            {'kind': 'literal'},                           # 缺 text
            {'kind': 'run', 'name': 'x'},                  # 未知变量名
            {'kind': 'cache', 'file': 'kol_sys'},          # 缺 key
            {'kind': 'unknown'},                           # 未知 kind
        ]
        for v in bad:
            with self.assertRaises(V.ValueError_, msg=repr(v)):
                V.validate_value(v)


class CacheRead(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self._old = V.CACHE_DIR
        V.CACHE_DIR = self.dir
        self.ctx = V.RunContext(user_name='u1', ts='20261213100000')

    def tearDown(self):
        V.CACHE_DIR = self._old
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_write_then_read_cache_node(self):
        V.write_cache('kol_sys', 'nickname', 'auto_20261213100000')
        self.assertEqual(V.resolve({'kind': 'cache', 'file': 'kol_sys', 'key': 'nickname'}, self.ctx),
                         'auto_20261213100000')

    def test_write_keeps_other_nodes(self):
        V.write_cache('kol_sys', 'nickname', 'A')
        V.write_cache('kol_sys', 'order_id', 'B')
        with open(V.cache_path('kol_sys'), encoding='utf-8') as f:
            import json
            data = json.load(f)
        self.assertEqual(data, {'nickname': 'A', 'order_id': 'B'})

    def test_missing_cache_file_is_error_not_empty(self):
        with self.assertRaises(V.ValueError_) as cm:
            V.resolve({'kind': 'cache', 'file': 'none', 'key': 'x'}, self.ctx)
        self.assertIn('缓存文件不存在', str(cm.exception))

    def test_missing_cache_node_is_error_not_empty(self):
        V.write_cache('kol_sys', 'nickname', 'A')
        with self.assertRaises(V.ValueError_) as cm:
            V.resolve({'kind': 'cache', 'file': 'kol_sys', 'key': 'nope'}, self.ctx)
        self.assertIn('没有节点', str(cm.exception))

    def test_cache_path_lives_under_cache_dir(self):
        self.assertTrue(V.cache_path('kol_sys').startswith(self.dir))
        self.assertTrue(os.path.basename(V.cache_path('kol_sys')) == 'kol_sys.json')




class StepValueParsing(unittest.TestCase):
    """解析器把文字句式识别为结构化值（页面巡检方案 5.2）。"""

    def _parse_one(self, value_sentence):
        from page_patrol import engine
        text = ('## 页面路径\n达人管理--达人列表\n\n## 操作步骤（自然语言）\n'
                f'1. 录入「字段」为「{value_sentence}」\n')
        _, steps = engine.parse_steps_text(text)
        return steps[0]['value']

    def test_literal(self):
        self.assertEqual(self._parse_one('自动建联备注'), {'kind': 'literal', 'text': '自动建联备注'})

    def test_cache_read(self):
        self.assertEqual(self._parse_one('从缓存取「达人昵称」'),
                         {'kind': 'cache', 'file': 'kol_sys', 'group': 'kol_sys', 'key': 'nickname'})

    def test_run_var_in_text_becomes_concat(self):
        v = self._parse_one('auto+{{时间}}')
        self.assertEqual(v, {'kind': 'concat', 'parts': [
            {'kind': 'literal', 'text': 'auto+'}, {'kind': 'run', 'name': 'ts'}]})
        ctx = V.RunContext(ts='20261213100000')
        self.assertEqual(V.resolve(v, ctx), 'auto+20261213100000')


class CacheWriteRoundTrip(unittest.TestCase):
    """写缓存（cache 动作）与读缓存（cache 值）首尾一致。"""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self._old = V.CACHE_DIR
        V.CACHE_DIR = self.dir

    def tearDown(self):
        V.CACHE_DIR = self._old
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_write_value_then_read_back(self):
        ctx = V.RunContext(ts='20261213100000')
        V.write_cache('kol_sys', 'order_id', V.resolve({'kind': 'run', 'name': 'ts'}, ctx))
        self.assertEqual(V.resolve({'kind': 'cache', 'file': 'kol_sys', 'key': 'order_id'}, ctx),
                         '20261213100000')


if __name__ == '__main__':
    unittest.main()
