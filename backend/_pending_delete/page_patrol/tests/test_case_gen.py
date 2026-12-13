# -*- coding: utf-8 -*-
"""巡检脚本生成单元测试（不启动浏览器、不调用 AI）。运行：venv/bin/python -m unittest page_patrol.tests.test_case_gen"""
import importlib.util
import json
import os
import tempfile
import unittest

from page_patrol import case_gen, engine, store

NAME = '达人管理--达人列表--测试生成'
SPEC = """# 达人管理--达人列表--测试生成

## 页面路径
达人管理--达人列表

## 操作步骤（自然语言）
1. 点击「达人管理」（导航）
2. 录入「达人昵称」为「ZnYan」
3. 点击「查询」
4. 点击「提交」
"""


def _m(mid, action, spec):
    return {'id': mid, 'target': spec.get('label', ''), 'action': action, 'spec': spec, 'anchor': {}, 'verify': {},
            'source': 'manual', 'status': 'active',
            'stats': {'success': 1, 'fail': 0, 'consec_locate_fail': 0, 'last_used': None}}


class GenCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = self.root = self._tmp.name
        for d in ('plans', 'requirements', 'library', 'cases', 'examples'):
            os.makedirs(os.path.join(root, d), exist_ok=True)
        with open(os.path.join(root, 'requirements', f'{NAME}.md'), 'w', encoding='utf-8') as f:
            f.write(SPEC)
        lib = {'page': '达人列表', 'module': '达人管理', 'methods': [
            _m('m_0001', 'click', {'label': '达人管理'}),
            _m('m_0002', 'type', {'label': '达人昵称', 'value': 'ZnYan'}),
            _m('m_0003', 'click', {'label': '查询'}),
            _m('m_0004', 'click', {'label': '提交'}),
        ]}
        store.save_library('达人管理', '达人列表', lib, base=os.path.join(root, 'library'))
        nodes = [
            {'seq': 1, 'kind': 'nav', 'page': '达人管理--达人列表', 'target': '达人管理', 'action': 'click',
             'method_id': 'm_0001', 'params': {}, 'scope': 'page'},
            {'seq': 2, 'kind': 'op', 'page': '达人管理--达人列表', 'target': '达人昵称', 'action': 'type',
             'method_id': 'm_0002', 'params': {}, 'scope': 'page'},
            {'seq': 3, 'kind': 'op', 'page': '达人管理--达人列表', 'target': '查询', 'action': 'click',
             'method_id': 'm_0003', 'params': {}, 'scope': 'page'},
            {'seq': 4, 'kind': 'op', 'page': '达人管理--达人列表', 'target': '提交', 'action': 'click',
             'method_id': 'm_0004', 'params': {}, 'scope': 'page'},
        ]
        plan = {'goal': NAME, 'nodes': nodes, 'status': 'ready', 'write_confirmed': False,
                'spec': os.path.join(root, 'requirements', f'{NAME}.md'),
                'library': {'module': '达人管理', 'page': '达人列表'}}
        store.save_plan(os.path.join(root, 'plans', f'{NAME}.json'), plan)

    def tearDown(self):
        self._tmp.cleanup()

    def _gen(self):
        return case_gen.gen_case(NAME, root=self.root)

    def test_generates_module_json_and_case(self):
        res = self._gen()
        with open(res['json_path'], encoding='utf-8') as f:
            mod = json.load(f)
        page = mod['pages']['达人列表']
        self.assertEqual(page['enter']['actions'], [{'action': 'click', 'label': '达人管理'}])
        op = page['operations']['测试生成']
        self.assertEqual(op['data'], {'达人昵称': 'ZnYan'})
        self.assertEqual(op['steps'][0], {'action': 'type', 'label': '达人昵称', 'value': '${data.达人昵称}'})
        self.assertEqual(op['steps'][1], {'action': 'click', 'label': '查询'})
        self.assertTrue(engine.is_boundary({'action': op['steps'][2]['action'], 'target': '提交'}))
        self.assertEqual(res['boundary_steps'], 1)
        self.assertTrue(os.path.isfile(res['case_path']))
        # 模块 JSON 走人工文件的命名与键结构
        self.assertTrue(res['json_path'].endswith('examples/达人管理.example.json'))
        for key in ('anchor', 'enter', 'actions', 'verify', 'goals', 'children', 'operations'):
            self.assertIn(key, page)
        for key in ('kind', 'inputs', 'enter', 'data', 'steps', 'verify', 'verify_row'):
            self.assertIn(key, op)

    def test_keeps_manual_fields_and_other_pages(self):
        os.makedirs(os.path.join(self.root, 'examples'), exist_ok=True)
        old = {'module': '达人管理', 'pages': {
            '达人营销平台': {'anchor': None, 'enter': {'from': '首页', 'actions': []}, 'actions': [], 'verify': None,
                             'goals': [], 'children': ['达人列表']},
            '达人列表': {'anchor': '自定义筛选', 'enter': {'from': '达人营销平台', 'actions': []}, 'actions': [],
                         'verify': None, 'goals': ['达人管理--达人列表'], 'children': [],
                         'filters': {'submit': {'action': 'click', 'label': '查询'}, 'fields': {'达人昵称': {'action': 'type', 'label': '达人昵称'}}},
                         'operations': {'测试生成': {'kind': 'read', 'inputs': [], 'enter': [], 'data': {'达人昵称': '人工值'},
                                                     'steps': [], 'verify': '旧校验', 'verify_row': '旧行校验'}}},
        }}
        with open(os.path.join(self.root, 'examples', '达人管理.example.json'), 'w', encoding='utf-8') as f:
            json.dump(old, f, ensure_ascii=False)
        res = self._gen()
        with open(res['json_path'], encoding='utf-8') as f:
            mod = json.load(f)
        self.assertIn('达人营销平台', mod['pages'])
        self.assertEqual(mod['pages']['达人列表']['filters'], old['pages']['达人列表']['filters'])
        self.assertEqual(mod['pages']['达人列表']['anchor'], '自定义筛选')
        op = mod['pages']['达人列表']['operations']['测试生成']
        self.assertEqual(op['data'], {'达人昵称': '人工值'})   # 人工数据优先
        self.assertEqual(op['verify'], '旧校验')

    def test_case_build_drops_boundary_when_save_disabled(self):
        res = self._gen()
        spec = importlib.util.spec_from_file_location('gen_case_under_test', res['case_path'])
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertFalse(mod.SAVE_ENABLED)
        with open(res['json_path'], encoding='utf-8') as f:
            base = json.load(f)
        out = mod.build(base)
        self.assertEqual(out['run']['target'], NAME)
        steps = out['pages'][mod.PAGE]['operations'][mod.OPERATION]['steps']
        self.assertEqual([s['label'] for s in steps], ['达人昵称', '查询'])
        # build 只改副本，不修改原始 JSON
        self.assertEqual(len(base['pages'][mod.PAGE]['operations'][mod.OPERATION]['steps']), 3)

    def test_derives_verify_when_write_boundary(self):
        # 录入 {{user_name}} 唯一值 + 点「保存」：verify / verify_row 取该值
        path = os.path.join(self.root, 'plans', f'{NAME}.json')
        plan = store.load_plan(path)
        plan['nodes'][1] = dict(plan['nodes'][1], target='达人名称', method_id='m_0005')
        store.save_plan(path, plan)
        lib = store.load_library('达人管理', '达人列表', base=os.path.join(self.root, 'library'))
        lib['methods'].append(_m('m_0005', 'type', {'label': '达人名称', 'value': '自动化测试{{user_name}}'}))
        store.save_library('达人管理', '达人列表', lib, base=os.path.join(self.root, 'library'))
        res = self._gen()
        with open(res['json_path'], encoding='utf-8') as f:
            op = json.load(f)['pages']['达人列表']['operations']['测试生成']
        self.assertEqual(op['verify'], '自动化测试{{user_name}}')
        self.assertEqual(op['verify_row'], '自动化测试{{user_name}}')

    def test_no_verify_for_ts_value_or_no_boundary(self):
        path = os.path.join(self.root, 'plans', f'{NAME}.json')
        plan = store.load_plan(path)
        plan['nodes'][1] = dict(plan['nodes'][1], target='达人名称', method_id='m_0005')
        store.save_plan(path, plan)
        lib = store.load_library('达人管理', '达人列表', base=os.path.join(self.root, 'library'))
        lib['methods'].append(_m('m_0005', 'type', {'label': '达人名称', 'value': '测试{{ts}}'}))
        store.save_library('达人管理', '达人列表', lib, base=os.path.join(self.root, 'library'))
        res = self._gen()
        with open(res['json_path'], encoding='utf-8') as f:
            op = json.load(f)['pages']['达人列表']['operations']['测试生成']
        self.assertIsNone(op['verify'])   # {{ts}} 回放时不会被替换，不能做校验

        # 去掉写入边界（同时删掉草稿对应步骤）后同样不推导
        plan['nodes'] = plan['nodes'][:3]
        store.save_plan(path, plan)
        spec = os.path.join(self.root, 'requirements', f'{NAME}.md')
        with open(spec, 'w', encoding='utf-8') as f:
            f.write(SPEC.replace('4. 点击「提交」\n', ''))
        res = case_gen.gen_case(NAME, overwrite=True, root=self.root)
        with open(res['json_path'], encoding='utf-8') as f:
            op = json.load(f)['pages']['达人列表']['operations']['测试生成']
        self.assertIsNone(op['verify'])

    def _load_case(self, path):
        spec = importlib.util.spec_from_file_location('gen_case_under_test', path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_generates_assertion_from_boundary_capture(self):
        # 回放在确认执行边界后写入 boundary_capture：生成脚本应产出 RESPONSE_WATCH 与取字段的断言
        path = os.path.join(self.root, 'plans', f'{NAME}.json')
        plan = store.load_plan(path)
        plan['boundary_capture'] = [{
            'label': '提交', 'path': '/kol/api/orders/approval/create', 'method': 'POST',
            'keys': ['order_id', 'products.0.产品类型', 'remark'],
        }]
        store.save_plan(path, plan)
        res = self._gen()
        mod = self._load_case(res['case_path'])
        self.assertEqual(mod.RESPONSE_WATCH, {'提交': '/kol/api/orders/approval/create'})
        self.assertEqual(mod.ID_FIELD, 'order_id')
        check = mod.make_post_check({})
        self.assertTrue(check(None, {'提交': {'request': {'order_id': 'ORD1'}}})[0])
        self.assertFalse(check(None, {'提交': {'request': {}}})[0])

    def test_no_assertion_without_capture(self):
        res = self._gen()
        mod = self._load_case(res['case_path'])
        # 未捕获时不定义 RESPONSE_WATCH / make_post_check，加载器不会误调用
        self.assertFalse(hasattr(mod, 'RESPONSE_WATCH'))
        self.assertFalse(hasattr(mod, 'make_post_check'))


    def test_refuse_when_not_ready(self):
        path = os.path.join(self.root, 'plans', f'{NAME}.json')
        plan = store.load_plan(path)
        plan['status'] = 'draft'
        store.save_plan(path, plan)
        with self.assertRaises(ValueError):
            self._gen()

    def test_refuse_overwrite_existing_case(self):
        self._gen()
        with self.assertRaises(ValueError):
            self._gen()
        self.assertTrue(case_gen.gen_case(NAME, overwrite=True, root=self.root)['case_path'])


if __name__ == '__main__':
    unittest.main()
