# -*- coding: utf-8 -*-
"""场景库存取、弹窗标题匹配、场景内候选与晋升测试（不启动浏览器）。"""
import json
import os
import tempfile
import unittest

from page_patrol import store


class SceneLibrary(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp()

    def test_roundtrip_and_scene_id_consistency(self):
        lib = store.load_scenes('订单履约', base=self.base)
        self.assertEqual(lib['scenes'], [])
        m, new = store.promote_to_scene(lib, '新建活动', '新建活动', '主推国家', 'select', {'label': '主推国家', 'value': '美国'})
        self.assertTrue(new)
        store.save_scenes('订单履约', lib, base=self.base)
        back = store.load_scenes('订单履约', base=self.base)
        self.assertEqual(store.find_scene(back, '新建活动')['methods'][0]['id'], m['id'])
        self.assertEqual(m['scene_id'], '新建活动')

    def test_scene_id_mismatch_rejected(self):
        lib = {'scenes': [{'scene_id': 'A', 'title': 'A', 'signature': [], 'methods': [
            {'id': 'm_0001', 'scene_id': 'B', 'target': 'x', 'action': 'click', 'spec': {'label': 'x'},
             'anchor': {}, 'verify': {}, 'source': 'manual', 'status': 'active',
             'stats': {'success': 0, 'fail': 0, 'consec_locate_fail': 0, 'last_used': None}}]}]}
        store.save_scenes('订单履约', lib, base=self.base)
        with self.assertRaises(ValueError):
            store.load_scenes('订单履约', base=self.base)


class MatchScene(unittest.TestCase):
    def setUp(self):
        self.lib = {'scenes': [
            {'scene_id': 'upload', 'title': '单个上传', 'signature': ['上传达人'], 'methods': []},
            {'scene_id': 'activity', 'title': '新建活动', 'signature': [], 'methods': []},
        ]}

    def test_exact_title(self):
        self.assertEqual(store.match_scene(self.lib, '新建活动')['scene_id'], 'activity')

    def test_title_contains_known_title_or_signature(self):
        self.assertEqual(store.match_scene(self.lib, '新建活动 · 草稿')['scene_id'], 'activity')
        self.assertEqual(store.match_scene(self.lib, '上传达人（单个）')['scene_id'], 'upload')

    def test_unknown_title_is_new_scene(self):
        self.assertIsNone(store.match_scene(self.lib, '全新的弹窗'))
        self.assertIsNone(store.match_scene(self.lib, ''))


class SceneCandidates(unittest.TestCase):
    def test_candidates_are_scoped_to_scene(self):
        lib = {'scenes': []}
        store.promote_to_scene(lib, 'activity', '新建活动', '主推国家', 'select', {'label': '主推国家', 'value': '美国'})
        store.promote_to_scene(lib, 'upload', '单个上传', '主推国家', 'select', {'label': '主推国家', 'value': '美国'})
        act = store.find_scene(lib, 'activity')
        # 方法库只存通用手法（action + locator），场景内任意同动作目标都可复用；作用域仍限定在本场景
        hits = store.scene_candidates(act, '主推国家', 'select')
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]['scene_id'], 'activity')
        # 同一场景内换个字段名，仍命中同一条通用方法（文字由步骤提供）
        self.assertEqual(len(store.scene_candidates(act, '请选择主推国家', 'select')), 1)
        # 其它场景的方法不会串到本场景
        self.assertTrue(all(m['scene_id'] == 'activity' for m in store.scene_candidates(act, 'x', 'select')))

    def test_none_scene_has_no_candidates(self):
        self.assertEqual(store.scene_candidates(None, 'x', 'click'), [])


class Promote(unittest.TestCase):
    def test_dedupe_within_scene(self):
        lib = {'scenes': []}
        m1, n1 = store.promote_to_scene(lib, 'activity', '新建活动', '活动名称', 'type', {'label': '活动名称', 'value': 'x'})
        m2, n2 = store.promote_to_scene(lib, 'activity', '新建活动', '「活动名称」', 'type', {'label': '活动名称', 'value': 'x'})
        self.assertTrue(n1)
        self.assertFalse(n2)
        self.assertEqual(m1['id'], m2['id'])
        self.assertEqual(len(store.find_scene(lib, 'activity')['methods']), 1)


if __name__ == '__main__':
    unittest.main()
