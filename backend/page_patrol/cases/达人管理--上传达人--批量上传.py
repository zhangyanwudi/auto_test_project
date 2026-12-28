# -*- coding: utf-8 -*-
"""Case：达人管理 → 上传达人 → 批量上传。

执行前从共享 kol_sys 缓存读取 nickname、达人类型，替换 Excel 模板中的占位内容，
生成本次专用副本后上传；不修改原始模板。
"""
import os
from datetime import datetime

from base_utils.persist_base import PersistBase
from page_patrol.patrol_core import CACHE_DIR

CASE_NAME = '达人管理--上传达人--批量上传'
JSON_PATH_IN_EXAMPLES = 'examples/达人管理--上传达人--批量上传.example.json'
TARGET = '达人管理--上传达人--批量上传'
SAVE_ENABLED = True  # 上传文件会真实创建达人记录
CACHE_NAME = 'kol_sys'
CACHE_KEY = 'kol_sys'
TEMPLATE_PATH = 'data/auto_file/达人批量上传模板.xlsx'


def _cached_kol():
    cached = PersistBase(CACHE_NAME, persist_dir=CACHE_DIR).get(CACHE_KEY) or {}
    nickname = str(cached.get('nickname') or '').strip()
    creator_type = str(cached.get('达人类型') or '').strip()
    if not nickname:
        raise ValueError('缓存 kol_sys.nickname 为空，请先执行上传达人相关 case')
    if not creator_type:
        raise ValueError('缓存 kol_sys.达人类型 为空，请先确保共享缓存中已记录达人类型')
    return nickname, creator_type


def build(data):
    """生成使用缓存数据的 Excel 副本，并返回本 case 的回放 JSON。"""
    import copy
    import openpyxl
    from django.conf import settings

    nickname, creator_type = _cached_kol()
    template = os.path.join(str(settings.BASE_DIR), TEMPLATE_PATH)
    if not os.path.isfile(template):
        raise FileNotFoundError(f'批量上传模板不存在：{template}')

    wb = openpyxl.load_workbook(template)
    try:
        for ws in wb.worksheets:
            headers = {}
            for cell in ws[2]:
                if cell.value is not None:
                    headers[str(cell.value).strip()] = cell.column
            name_col = headers.get('达人昵称')
            type_col = headers.get('达人类型')
            for row in ws.iter_rows():
                for cell in row:
                    if isinstance(cell.value, str) and '{{user_name}}' in cell.value:
                        cell.value = cell.value.replace('{{user_name}}', nickname)
            if name_col:
                ws.cell(row=3, column=name_col).value = nickname
            if type_col:
                ws.cell(row=3, column=type_col).value = creator_type
        generated_dir = os.path.join(str(settings.BASE_DIR), 'data', 'auto_file', 'generated')
        os.makedirs(generated_dir, exist_ok=True)
        safe_nickname = ''.join(ch if ch.isalnum() or ch in '-_' else '_' for ch in nickname)[:40]
        out_path = os.path.join(
            generated_dir,
            f'达人批量上传模板_{safe_nickname}_{datetime.now():%Y%m%d%H%M%S%f}.xlsx',
        )
        wb.save(out_path)
    finally:
        wb.close()

    result = copy.deepcopy(data)
    result['run'] = {'target': TARGET, 'inputs': {}, 'filters': {}}
    result['_generated_upload_path'] = out_path
    return result


def upload_path(data):
    return data['_generated_upload_path']
