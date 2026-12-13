-- 会话增加来源用例：修复会话绑定原用例，修复成功后回写该用例
ALTER TABLE `z_patrol_session`
  ADD COLUMN `case_id` BIGINT NOT NULL DEFAULT 0 COMMENT '修复来源用例，0 表示普通探索' AFTER `plan_path`;
