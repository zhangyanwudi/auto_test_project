-- 甘特图任务表
-- 执行前请确认已选择正确的数据库: USE auto_test_db;
CREATE TABLE IF NOT EXISTS `z_gantt_task` (
  `id` BIGINT NOT NULL AUTO_INCREMENT COMMENT '主键',
  `name` VARCHAR(160) NOT NULL COMMENT '任务名称',
  `owner` VARCHAR(80) NOT NULL DEFAULT '' COMMENT '负责人',
  `group_name` VARCHAR(100) NOT NULL DEFAULT '项目任务' COMMENT '项目分组',
  `start_date` DATE NOT NULL COMMENT '开始日期',
  `end_date` DATE NOT NULL COMMENT '结束日期',
  `dev_start_date` DATE NULL COMMENT '开发开始时间',
  `dev_end_date` DATE NULL COMMENT '开发结束时间',
  `progress` SMALLINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '进度百分比',
  `status` VARCHAR(16) NOT NULL DEFAULT '未进行' COMMENT '未开始/进行中/已完成/已延期',
  `color` CHAR(7) NOT NULL DEFAULT '#4f8df7' COMMENT '任务条颜色',
  `description` VARCHAR(1000) NOT NULL DEFAULT '' COMMENT '任务说明',
  `create_time` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '创建时间',
  `update_time` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6) COMMENT '更新时间',
  PRIMARY KEY (`id`),
  KEY `idx_gantt_start_end` (`start_date`, `end_date`),
  KEY `idx_gantt_group` (`group_name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='甘特图任务';
