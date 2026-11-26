# -*- coding: utf-8 -*-
"""场景识别分层测试（假页面，不启动浏览器）：DOM 优先，DOM 不能判断才调用 AI。"""
import unittest
from unittest import mock

from page_patrol import engine


class El:
    def __init__(self, text=None, count=1, raise_on_text=False):
        self._text, self._count, self._raise = text, count, raise_on_text

    def count(self):
        return self._count

    @property
    def first(self):
        return self

    @property
    def last(self):
        return self

    def locator(self, sel):
        return El(text=self._text, count=self._count, raise_on_text=self._raise)

    def inner_text(self, timeout=None):
        if self._raise:
            raise RuntimeError('no title')
        return self._text


class FakePage:
    def __init__(self, modal_count=0, modal_title=None, modal_raises=False, page_title='订单管理'):
        self.modal_count, self.modal_title, self.modal_raises, self.page_title = modal_count, modal_title, modal_raises, page_title

    def locator(self, sel):
        if 'arco-modal' in sel:
            return El(text=self.modal_title, count=self.modal_count, raise_on_text=self.modal_raises)
        return El(text=self.page_title, count=1)


class Recognize(unittest.TestCase):
    def test_modal_title_from_dom_no_ai(self):
        ai = mock.Mock()
        res = engine.recognize_scene(FakePage(modal_count=1, modal_title='新建活动'), ai_fallback=ai)
        self.assertEqual(res, {'kind': 'modal', 'title': '新建活动', 'source': 'dom'})
        self.assertEqual(ai.call_count, 0)

    def test_page_scene_from_dom_no_ai(self):
        ai = mock.Mock()
        res = engine.recognize_scene(FakePage(modal_count=0, page_title='订单管理'), ai_fallback=ai)
        self.assertEqual(res['kind'], 'page')
        self.assertEqual(ai.call_count, 0)

    def test_modal_without_dom_title_falls_back_to_ai(self):
        ai = mock.Mock(return_value={'title': 'AI识别的弹窗'})
        res = engine.recognize_scene(FakePage(modal_count=1, modal_raises=True), ai_fallback=ai)
        self.assertEqual(res, {'kind': 'modal', 'title': 'AI识别的弹窗', 'source': 'ai'})
        self.assertEqual(ai.call_count, 1)

    def test_scene_changed_detection(self):
        a = {'kind': 'page', 'title': '订单管理'}
        b = {'kind': 'modal', 'title': '新建活动'}
        self.assertTrue(engine.scene_changed(None, a))
        self.assertTrue(engine.scene_changed(a, b))
        self.assertFalse(engine.scene_changed(a, dict(a)))


if __name__ == '__main__':
    unittest.main()
