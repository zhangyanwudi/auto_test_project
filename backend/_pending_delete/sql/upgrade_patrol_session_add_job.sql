-- 记录会话当前任务：页面刷新后据此恢复轮询
ALTER TABLE `z_patrol_session`
  ADD COLUMN `job_id` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '当前任务 ID' AFTER `events`;
