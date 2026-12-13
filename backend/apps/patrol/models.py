# -*- coding: utf-8 -*-
"""页面 AI 巡检工作台的数据模型。

表结构由 sql/upgrade_patrol_console.sql 维护，本文件只做 ORM 映射。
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
                                     help_text='0 表示普通探索；非 0 表示在修复该用例')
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


class ZPatrolCase(models.Model):
    """用例库：只有「全部步骤成功 + 整流程回放通过」才会写入。"""

    name = models.CharField('用例名称', max_length=160, unique=True,
                            help_text='模块--页面--操作')
    module = models.CharField('模块', max_length=64, blank=True, default='')
    page = models.CharField('页面', max_length=64, blank=True, default='')
    plan_path = models.CharField('plan 路径', max_length=255, blank=True, default='')
    runner = models.CharField('执行器', max_length=16, default='plan',
                              help_text='plan-engine.replay / module-patrol_core（导入的手工 case）')
    plan_version = models.IntegerField('plan 版本', default=1)
    step_count = models.IntegerField('步骤数', default=0)
    status = models.CharField('状态', max_length=16, default='active',
                              help_text='active/broken/repairing/disabled')
    last_status = models.CharField('最近结果', max_length=16, default='never',
                                   help_text='passed/failed/never')
    last_run_at = models.DateTimeField('最近执行时间', null=True, blank=True)
    last_duration_ms = models.IntegerField('最近执行耗时(ms)', default=0)
    repair_count = models.IntegerField('修复次数', default=0)
    last_repair_at = models.DateTimeField('最近修复时间', null=True, blank=True)
    session_id = models.BigIntegerField('来源会话', default=0)
    creator = models.CharField('创建人', max_length=128, blank=True, default='')
    create_time = models.DateTimeField('创建时间', auto_now_add=True)
    update_time = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        app_label = 'patrol'
        db_table = 'z_patrol_case'
        verbose_name = '巡检用例'
        verbose_name_plural = '巡检用例'
        ordering = ['-id']


class ZPatrolSuite(models.Model):
    """测试套：只存有序的 case 引用，不存快照。"""

    name = models.CharField('测试套名称', max_length=128)
    module = models.CharField('模块', max_length=64, blank=True, default='')
    stop_on_fail = models.BooleanField('失败即停', default=False)
    creator = models.CharField('创建人', max_length=128, blank=True, default='')
    create_time = models.DateTimeField('创建时间', auto_now_add=True)
    update_time = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        app_label = 'patrol'
        db_table = 'z_patrol_suite'
        verbose_name = '巡检测试套'
        verbose_name_plural = '巡检测试套'
        ordering = ['-id']


class ZPatrolSuiteItem(models.Model):
    suite = models.ForeignKey(ZPatrolSuite, on_delete=models.CASCADE,
                              db_column='suite_id', related_name='items')
    case = models.ForeignKey(ZPatrolCase, on_delete=models.CASCADE,
                             db_column='case_id', related_name='suite_items')
    sort_order = models.IntegerField('顺序', default=0)
    create_time = models.DateTimeField('创建时间', auto_now_add=True)

    class Meta:
        app_label = 'patrol'
        db_table = 'z_patrol_suite_item'
        verbose_name = '测试套用例'
        verbose_name_plural = '测试套用例'
        ordering = ['sort_order', 'id']
        unique_together = [['suite', 'case']]


class ZPatrolRun(models.Model):
    """执行记录：单条执行与套内执行都写一条。"""

    case_id = models.BigIntegerField('用例', default=0)
    suite_id = models.BigIntegerField('测试套', default=0)
    plan_version = models.IntegerField('plan 版本', default=0)
    status = models.CharField('状态', max_length=16, default='running',
                              help_text='running/passed/failed')
    message = models.CharField('结果说明', max_length=512, blank=True, default='')
    duration_ms = models.IntegerField('耗时(ms)', default=0)
    detail = models.TextField('逐步事件', blank=True, default='')
    create_time = models.DateTimeField('创建时间', auto_now_add=True)

    class Meta:
        app_label = 'patrol'
        db_table = 'z_patrol_run'
        verbose_name = '巡检执行记录'
        verbose_name_plural = '巡检执行记录'
        ordering = ['-id']
