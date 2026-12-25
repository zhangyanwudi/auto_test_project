-- 定时任务支持按顺序配置多个页面巡检测试套
-- 执行前请确认已选择正确的数据库：USE auto_test_db;
-- 旧 suite_id 保留兼容，API 会将旧数据视为仅包含该测试套的列表。

ALTER TABLE `z_scheduled_task`
    ADD COLUMN `suite_ids` TEXT NULL COMMENT '页面测试套ID列表JSON，数组顺序即执行顺序' AFTER `suite_id`;

UPDATE `z_scheduled_task`
SET `suite_ids` = CASE
    WHEN `suite_id` IS NULL OR `suite_id` = '' THEN '[]'
    ELSE JSON_ARRAY(`suite_id`)
END;
