from django.db import models


class ZGanttTask(models.Model):
    name = models.CharField('任务名称', max_length=160)
    owner = models.CharField('负责人', max_length=80, blank=True, default='')
    group_name = models.CharField('项目分组', max_length=100, default='项目任务')
    start_date = models.DateField('开始日期')
    end_date = models.DateField('结束日期')
    dev_start_date = models.DateField('开发开始时间', null=True, blank=True)
    dev_end_date = models.DateField('开发结束时间', null=True, blank=True)
    progress = models.PositiveSmallIntegerField('进度', default=0)
    status = models.CharField('状态', max_length=16, default='未进行')
    color = models.CharField('颜色', max_length=7, default='#4f8df7')
    description = models.CharField('说明', max_length=1000, blank=True, default='')
    create_time = models.DateTimeField('创建时间', auto_now_add=True)
    update_time = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        db_table = 'z_gantt_task'
        ordering = ['start_date', 'id']

    def __str__(self):
        return self.name
