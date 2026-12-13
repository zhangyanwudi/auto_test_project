from django.db import models


class ZCaseGovernCase(models.Model):
    """用例主表 z_case_govern_case：用例记录概要信息（思维导图节点见 ZCaseGovernCaseNode）。"""

    case_name = models.CharField('用例名称', max_length=128)
    module = models.CharField('所属模块', max_length=128, blank=True, default='')
    priority = models.SmallIntegerField('优先级', default=2, help_text='1-高 2-中 3-低')
    status = models.SmallIntegerField('状态', default=1, help_text='1-启用 0-停用')
    is_draft = models.BooleanField('草稿', default=False, help_text='True-AI 生成的草稿用例，待人工确认后转为正式用例')
    creator = models.CharField('创建人', max_length=256, blank=True, default='', help_text='创建人（多个用英文逗号分隔，均有编辑/删除权限）')
    description = models.CharField('说明', max_length=512, blank=True, default='')
    image = models.TextField('图片', null=True, blank=True, default='', help_text='粘贴的图片（base64 data URL）')
    create_time = models.DateTimeField('创建时间', auto_now_add=True)
    update_time = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        app_label = 'case_govern'
        db_table = 'z_case_govern_case'
        verbose_name = '用例'
        verbose_name_plural = '用例'
        ordering = ['-id']
        # 同一模块下用例名称唯一
        unique_together = [['case_name', 'module']]

    def __str__(self):
        return self.case_name


class ZCaseGovernCaseNode(models.Model):
    """思维导图节点表 z_case_govern_case_node：parent_id 树形关联，保存用例的思维导图结构。"""

    case = models.ForeignKey(
        ZCaseGovernCase,
        on_delete=models.CASCADE,
        related_name='nodes',
        db_column='case_id',
        verbose_name='所属用例',
    )
    parent = models.ForeignKey(
        'self',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='children',
        db_column='parent_id',
        verbose_name='父节点',
    )
    node_type = models.CharField(
        '节点类型', max_length=32, default='case',
        help_text='module-模块 case-用例 step-步骤 expect-预期 precondition-前置条件 result-结果',
    )
    is_smoke = models.BooleanField(
        '冒烟测试', default=False,
        help_text='True-冒烟用例，优先执行',
    )
    exec_result = models.CharField(
        '执行结果', max_length=16, default='',
        help_text='pass-通过 fail-不通过 空-未执行',
    )
    collapsed = models.BooleanField(
        '收起子节点', default=False,
        help_text='True-收起子节点，False-展开',
    )
    title = models.TextField('节点文本')
    image = models.TextField('图片', null=True, blank=True, default='', help_text='粘贴的图片（base64 data URL）')
    sort_order = models.IntegerField('排序', default=0)
    create_time = models.DateTimeField('创建时间', auto_now_add=True)
    update_time = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        app_label = 'case_govern'
        db_table = 'z_case_govern_case_node'
        verbose_name = '用例节点'
        verbose_name_plural = '用例节点'
        ordering = ['sort_order', 'id']

    def __str__(self):
        return self.title


class ZCaseGovernModule(models.Model):
    """用例模块表 z_case_govern_module：可配置的所属模块，供新建用例下拉选择。"""

    module_name = models.CharField('模块名称', max_length=128, unique=True, db_index=True)
    status = models.SmallIntegerField('状态', default=1, help_text='1-启用 0-停用')
    sort_order = models.IntegerField('排序', default=0)
    create_time = models.DateTimeField('创建时间', auto_now_add=True)
    update_time = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        app_label = 'case_govern'
        db_table = 'z_case_govern_module'
        verbose_name = '用例模块'
        verbose_name_plural = '用例模块'
        ordering = ['sort_order', 'id']

    def __str__(self):
        return self.module_name


class ZCaseGenCorrection(models.Model):
    """AI 生成用例的人工修正记录 z_case_gen_correction：生成时注入提示词，避免同类错误再次出现。"""

    issue_type = models.CharField('问题类型', max_length=64)
    original_text = models.TextField('错误写法')
    corrected_text = models.TextField('正确写法')
    note = models.CharField('备注', max_length=512, blank=True, default='')
    create_time = models.DateTimeField('创建时间', auto_now_add=True)

    class Meta:
        app_label = 'case_govern'
        db_table = 'z_case_gen_correction'
        verbose_name = 'AI生成修正记录'
        verbose_name_plural = 'AI生成修正记录'
        ordering = ['-id']

    def __str__(self):
        return f'{self.issue_type}: {self.corrected_text[:30]}'


class ZCaseGenAnalysis(models.Model):
    """AI 生成用例的需求分析记录 z_case_gen_analysis：模块拆分与需求质检结果，确认后才生成测试点和用例。"""

    name = models.CharField('草稿名称', max_length=128, default='')
    requirement = models.TextField('需求原文')
    status = models.CharField('状态', max_length=16, default='analyzing',
                              help_text='analyzing-分析中 pending-待确认 confirmed-已确认 failed-失败')
    reqs_json = models.TextField('结构化需求', null=True, blank=True, default='')
    issues_json = models.TextField('质检问题', null=True, blank=True, default='')
    error = models.CharField('失败原因', max_length=512, blank=True, default='')
    creator = models.CharField('创建人', max_length=256, blank=True, default='')
    create_time = models.DateTimeField('创建时间', auto_now_add=True)
    update_time = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        app_label = 'case_govern'
        db_table = 'z_case_gen_analysis'
        verbose_name = 'AI生成需求分析'
        verbose_name_plural = 'AI生成需求分析'
        ordering = ['-id']


class ZCaseGenIssuePattern(models.Model):
    """需求质检问题模式库 z_case_gen_issue_pattern：同类问题的稳定归类，按确认次数决定是否自动忽略。"""

    LEVEL_ASK = 'ask'
    LEVEL_AUTO = 'auto'

    code = models.CharField('模式编号', max_length=16, unique=True)
    kind = models.CharField('类别', max_length=32)
    description = models.CharField('模式描述', max_length=255)
    example = models.CharField('示例', max_length=512, blank=True, default='')
    level = models.CharField('处理级别', max_length=16, default=LEVEL_ASK)
    confirm_count = models.IntegerField('确认次数', default=0)
    doc_count = models.IntegerField('确认文档数', default=0)
    revoke_count = models.IntegerField('撤销次数', default=0)
    source_docs = models.TextField('确认来源', blank=True, default='')
    create_time = models.DateTimeField('创建时间', auto_now_add=True)
    update_time = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        app_label = 'case_govern'
        db_table = 'z_case_gen_issue_pattern'
        verbose_name = '质检问题模式'
        verbose_name_plural = '质检问题模式'
        ordering = ['code']

    def __str__(self):
        return f'{self.code} {self.description}'


class ZCaseGenIssuePatternLog(models.Model):
    """问题模式自动处理日志 z_case_gen_issue_pattern_log：自动忽略、升级、降级、撤销都留痕。"""

    pattern_code = models.CharField('模式编号', max_length=16)
    analysis_id = models.BigIntegerField('分析记录ID', null=True, blank=True)
    action = models.CharField('动作', max_length=32)
    issue_summary = models.CharField('问题摘要', max_length=512, blank=True, default='')
    operator = models.CharField('操作人', max_length=256, blank=True, default='')
    create_time = models.DateTimeField('创建时间', auto_now_add=True)

    class Meta:
        app_label = 'case_govern'
        db_table = 'z_case_gen_issue_pattern_log'
        verbose_name = '质检模式日志'
        verbose_name_plural = '质检模式日志'
        ordering = ['-id']
