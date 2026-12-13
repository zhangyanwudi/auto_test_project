# -*- coding: utf-8 -*-
"""巡检项目的前置条件配置。

每个项目的环境、账号、数据前缀不同，这些不进用户描述，由项目统一带出。
可在 config/patrol_projects.json 覆盖默认值：
  {"订单履约": {"env_key": "test", "account": "qa_auto", "data_prefix": "auto"}}
"""
import json
import os

_CONFIG_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                            'config', 'patrol_projects.json')

DEFAULT_PROJECTS = {
    '基建平台-测试': {
        'env_key': 'test', 'account': 'qa_auto', 'data_prefix': 'auto',
        # 前置条件：取该邮箱的 token → 无痕注入登录态 → 打开入口 → 看到就绪文字即准备成功
        'login_email': 'zhangyan02195@hungrystudio.com',
        'start_url': 'https://marketing-test.youxi123.com/',
        'ready_text': '达人管理',
    },
}

LOGIN_KEYS = ('login_email', 'start_url', 'ready_text')


def load_projects():
    """项目 → 前置条件。配置文件里的同名字段覆盖默认值。"""
    data = {k: dict(v) for k, v in DEFAULT_PROJECTS.items()}
    try:
        with open(_CONFIG_PATH, encoding='utf-8') as f:
            extra = json.load(f)
        if isinstance(extra, dict):
            for name, conf in extra.items():
                if isinstance(conf, dict):
                    data.setdefault(name, {}).update(conf)
    except (OSError, ValueError):
        pass
    return data


def resolve(project):
    """取项目的前置条件（展示与建会话用，不含登录邮箱）。未配置的项目用默认值，保证功能可用。"""
    conf = load_projects().get(project) or {}
    return {
        'env_key': conf.get('env_key', 'test'),
        'account': conf.get('account', ''),
        'data_prefix': conf.get('data_prefix', 'auto'),
    }


def resolve_login(project):
    """取项目的登录检查配置。未配置 login_email 的项目返回空值，表示无需检查。"""
    conf = load_projects().get(project) or {}
    return {k: conf.get(k, '') for k in LOGIN_KEYS}
