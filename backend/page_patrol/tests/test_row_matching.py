# -*- coding: utf-8 -*-
import unittest
from unittest.mock import Mock, patch

from apps.case_govern.case_runner.explorer import _find_row_cells, _table_header_matches, _table_upload


class TestFindRowCells(unittest.TestCase):
    def test_matches_nickname_when_table_cell_also_contains_creator_id(self):
        snapshot = {
            'heads': ['达人', '合作状态'],
            'rows': [['AU\nauto_20261221160218\nF415KBX1ZN', '建联中']],
        }
        row = _find_row_cells(snapshot, '达人', 'auto_20261221160218')
        self.assertIsNotNone(row)
        self.assertEqual(row[1], '建联中')

    def test_does_not_match_a_shorter_nickname_prefix(self):
        snapshot = {
            'heads': ['达人', '合作状态'],
            'rows': [['auto_1234-extra', '建联中']],
        }
        self.assertIsNone(_find_row_cells(snapshot, '达人', 'auto_1234'))
        snapshot['rows'] = [['auto_1234X-extra', '建联中']]
        self.assertIsNone(_find_row_cells(snapshot, '达人', 'auto_1234'))


class TestTableHeaderMatching(unittest.TestCase):
    def test_default_matching_preserves_existing_trailing_star_behavior(self):
        self.assertTrue(_table_header_matches('社媒账号*', '社媒账号'))
        self.assertFalse(_table_header_matches('* 社媒账号', '社媒账号'))

    def test_required_marker_normalization_is_opt_in(self):
        self.assertTrue(_table_header_matches('* 社媒账号', '社媒账号', normalize_required_header=True))
        self.assertTrue(_table_header_matches('＊ 视频类型', '视频类型', normalize_required_header=True))


class TestTableUploadSkipExisting(unittest.TestCase):
    def test_existing_visible_image_skips_upload(self):
        cell = Mock()
        images = Mock()
        images.evaluate_all.return_value = ['https://example.invalid/audience.png']
        cell.locator.return_value = images

        with patch('apps.case_govern.case_runner.explorer._table_cell', return_value=cell), \
             patch('apps.case_govern.case_runner.explorer.explore_logger.info') as log, \
             patch('builtins.open') as open_file:
            _table_upload(object(), '受众截图', 1, '/not-needed.png', normalize_required_header=True)

        cell.locator.assert_called_once_with('img:visible')
        open_file.assert_not_called()
        log.assert_called_once()
