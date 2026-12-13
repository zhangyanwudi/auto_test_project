# -*- coding: utf-8 -*-
"""项目前置条件检查（就绪判定）。

流程（与 engine.fresh_page 同一套登录注入机制）：
  1. 新建无痕 context（不复用 cookie / localStorage / profile）；
  2. _inject_explore_login 用项目的 login_email 取 token 并注入登录态；
  3. 打开项目入口 start_url；
  4. 判定就绪：没有被重定向到登录页，且页面出现 ready_text（如「达人管理」）。

只有配置了 login_email 的项目才会检查；其它项目视为无前置条件，直接就绪。
只读检查：不点击、不提交任何业务动作。
"""
import time
from dataclasses import dataclass

from apps.patrol import projects

LOGIN_MARKERS = ('/login', 'sso', 'signin')


@dataclass
class PreconditionResult:
    ok: bool
    message: str
    url: str = ''
    seconds: float = 0.0


def needs_check(project):
    return bool(projects.resolve_login(project).get('login_email'))


def check(project, headless=True):
    """执行一次前置条件检查，返回 PreconditionResult。不抛异常，失败信息放在 message 里。"""
    from playwright.sync_api import sync_playwright
    from playwright.sync_api import TimeoutError as PlaywrightTimeout
    from apps.case_govern.case_runner.runner import _inject_explore_login

    conf = projects.resolve_login(project)
    if not conf.get('login_email'):
        return PreconditionResult(True, f'项目「{project}」无需前置检查')
    if not conf.get('start_url') or not conf.get('ready_text'):
        return PreconditionResult(False, f'项目「{project}」的前置配置不完整（缺 start_url 或 ready_text）')

    started = time.time()

    def _fail(msg, url=''):
        return PreconditionResult(False, msg, url=url, seconds=round(time.time() - started, 1))

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless, args=['--window-size=1920,1080'])
        try:
            context = browser.new_context(viewport={'width': 1920, 'height': 1080})
            try:
                if not _inject_explore_login(context, conf['start_url'], email=conf['login_email']):
                    return _fail('获取 token 或注入登录态失败，请查看服务日志')
                page = context.new_page()
                page.goto(conf['start_url'], wait_until='domcontentloaded', timeout=30000)
                page.wait_for_load_state('networkidle', timeout=30000)
                final_url = page.url
                if any(m in final_url.lower() for m in LOGIN_MARKERS):
                    return _fail('被重定向到登录页，登录态未生效', url=final_url)
                try:
                    page.get_by_text(conf['ready_text'], exact=False).first.wait_for(
                        state='visible', timeout=15000)
                except PlaywrightTimeout:
                    return _fail(f'页面未出现「{conf["ready_text"]}」，前置条件未就绪', url=final_url)
                return PreconditionResult(True, f'前置条件就绪：已进入「{conf["ready_text"]}」页面',
                                          url=final_url, seconds=round(time.time() - started, 1))
            finally:
                context.close()
        finally:
            browser.close()
