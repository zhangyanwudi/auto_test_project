-- 定时任务测试套执行结果支持选择通知机器人
-- 执行前请确认已选择正确的数据库：USE auto_test_db;

ALTER TABLE `z_scheduled_task`
    ADD COLUMN `notification_robot_id` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '执行结果通知机器人ID，空值表示关闭通知' AFTER `allow_business_writes`;
