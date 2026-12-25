-- 定时任务支持引用页面巡检测试套
-- 执行前请确认已选择正确的数据库：USE auto_test_db;

ALTER TABLE `z_scheduled_task`
    ADD COLUMN `suite_id` VARCHAR(32) NOT NULL DEFAULT '' COMMENT '页面巡检测试套ID' AFTER `task_file_name`,
    ADD COLUMN `allow_business_writes` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否允许定时执行包含 SAVE_ENABLED 的用例' AFTER `suite_id`;
