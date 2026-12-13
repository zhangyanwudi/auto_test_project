-- 会话保存最近一次任务的事件流：后端重启或页面刷新后仍能看到执行过程
ALTER TABLE `z_patrol_session`
  ADD COLUMN `events` LONGTEXT NULL COMMENT '最近一次任务的事件 JSON 数组' AFTER `error`;
