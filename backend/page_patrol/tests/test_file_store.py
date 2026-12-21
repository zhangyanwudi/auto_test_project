# -*- coding: utf-8 -*-
"""文件型巡检存储测试。"""
import json
import os
import tempfile
from unittest import TestCase, mock

from apps.patrol import file_store


class FileStoreTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name
        self.cases = os.path.join(self.root, 'cases')
        self.examples = os.path.join(self.root, 'examples')
        self.runs = os.path.join(self.root, 'runs')
        self.suites = os.path.join(self.root, 'suites')
        for path in (self.cases, self.examples, self.runs, self.suites):
            os.makedirs(path)
        self.name = '订单履约--活动管理--新建活动'
        self.key = file_store.case_key(self.name)
        with open(os.path.join(self.cases, 'activity.py'), 'w', encoding='utf-8') as f:
            f.write(
                f"CASE_NAME = {self.name!r}\n"
                f"JSON_PATH_IN_EXAMPLES = 'examples/{self.name}.example.json'\n"
                "PAGE = '活动管理'\nOPERATION = '新建活动'\n"
            )
        with open(os.path.join(self.examples, f'{self.name}.example.json'), 'w', encoding='utf-8') as f:
            json.dump({'module': '订单履约', 'pages': {'活动管理': {
                'operations': {'新建活动': {'steps': [{'action': 'click'}]}}
            }}}, f)
        self.patcher = mock.patch.multiple(
            file_store, PATROL_DIR=self.root, CASES_DIR=self.cases,
            EXAMPLES_DIR=self.examples, RUNS_DIR=self.runs, SUITES_DIR=self.suites,
        )
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def test_discovers_case_from_script_and_linked_data(self):
        row = file_store.list_cases()[0]
        self.assertEqual(row['case_key'], self.key)
        self.assertEqual(row['name'], self.name)
        self.assertEqual(row['step_count'], 1)
        self.assertTrue(row['editable'])
        self.assertEqual(file_store.get_case(self.key).json_path,
                         os.path.realpath(os.path.join(self.examples, f'{self.name}.example.json')))

    def test_rejects_json_path_outside_examples(self):
        script = os.path.join(self.cases, 'activity.py')
        with open(script, 'w', encoding='utf-8') as f:
            f.write(f"CASE_NAME = {self.name!r}\nJSON_PATH_IN_EXAMPLES = 'examples/../secret.json'\n")
        with self.assertRaisesRegex(ValueError, '同名独立 JSON'):
            file_store.resolve_case(self.key)

    def test_rejects_symlinked_case_json_outside_examples(self):
        script = os.path.join(self.cases, 'activity.py')
        expected_rel = f'examples/{self.name}.example.json'
        with open(script, 'w', encoding='utf-8') as f:
            f.write(
                f"CASE_NAME = {self.name!r}\n"
                f"JSON_PATH_IN_EXAMPLES = {expected_rel!r}\n"
            )
        outside = os.path.join(self.root, 'outside.json')
        with open(outside, 'w', encoding='utf-8') as f:
            f.write('{}')
        os.remove(os.path.join(self.examples, f'{self.name}.example.json'))
        os.symlink(outside, os.path.join(self.examples, f'{self.name}.example.json'))
        with self.assertRaisesRegex(ValueError, '不在 examples'):
            file_store.resolve_case(self.key)

    def test_run_history_is_file_backed_and_bounded(self):
        for i in range(file_store.MAX_RUNS_PER_CASE + 2):
            file_store.append_run(self.key, {'id': str(i), 'status': 'passed'})
        rows = file_store.get_runs(self.key)
        self.assertEqual(len(rows), file_store.MAX_RUNS_PER_CASE)
        self.assertEqual(rows[0]['id'], str(file_store.MAX_RUNS_PER_CASE + 1))

    def test_suite_round_trip(self):
        suite = file_store.save_suite({
            'id': 'a' * 32, 'name': '测试套', 'module': '订单履约',
            'stop_on_fail': True, 'case_keys': [self.key],
        })
        self.assertEqual(file_store.get_suite(suite['id'])['case_keys'], [self.key])
        self.assertEqual(file_store.list_suites()[0]['case_count'], 1)
        self.assertTrue(file_store.delete_suite(suite['id']))
        self.assertIsNone(file_store.get_suite(suite['id']))
