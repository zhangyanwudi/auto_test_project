-- 为甘特图任务增加可选的开发时间
-- 执行前请确认已选择正确的数据库: USE auto_test_db;
ALTER TABLE `z_gantt_task`
  ADD COLUMN `dev_start_date` DATE NULL COMMENT '开发开始时间' AFTER `end_date`,
  ADD COLUMN `dev_end_date` DATE NULL COMMENT '开发结束时间' AFTER `dev_start_date`;
