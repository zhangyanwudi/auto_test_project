# -*- coding: utf-8 -*-
"""页面 AI 巡检工作台的数据模型。

用例定义、执行历史和测试套由 page_patrol 文件存储；本模块只映射工作台会话。
"""
from django.db import models


class ZPatrolSession(models.Model):
    """探索会话：一次「描述 → 探索 → 回放验证」的完整记录。"""

    name = models.CharField('会话标题', max_length=160, blank=True, default='')
    case_name = models.CharField('用例名称', max_length=160, blank=True, default='',
                                 help_text='模块--页面--操作')
    project = models.CharField('项目', max_length=64, blank=True, default='')
    env_key = models.CharField('环境', max_length=32, blank=True, default='')
    account = models.CharField('执行账号', max_length=64, blank=True, default='')
    data_prefix = models.CharField('数据前缀', max_length=32, blank=True, default='auto')
    description = models.TextField('描述', blank=True, default='')
    status = models.CharField(
        '状态', max_length=16, default='draft',
        help_text='draft/exploring/clarify/awaiting_confirm/verified/ready/failed')
    spec_path = models.CharField('requirements 路径', max_length=255, blank=True, default='')
    plan_path = models.CharField('plan 路径', max_length=255, blank=True, default='')
    case_id = models.BigIntegerField('修复来源用例', default=0,
                                     help_text='保留旧会话兼容字段；新会话始终为 0')
    verify_ok = models.BooleanField('回放验证通过', default=False)
    error = models.CharField('最近失败原因', max_length=512, blank=True, default='')
    events = models.TextField('最近一次任务事件', blank=True, null=True, default='')
    chat = models.TextField('对话上下文', blank=True, null=True, default='',
                            help_text='与 AI 的对话消息 JSON 数组；页面展示的对话即提交给 AI 的上下文')
    job_id = models.CharField('当前任务', max_length=64, blank=True, default='')
    creator = models.CharField('创建人', max_length=128, blank=True, default='')
    create_time = models.DateTimeField('创建时间', auto_now_add=True)
    update_time = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        app_label = 'patrol'
        db_table = 'z_patrol_session'
        verbose_name = '巡检会话'
        verbose_name_plural = '巡检会话'
        ordering = ['-id']
