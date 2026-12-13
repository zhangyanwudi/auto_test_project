-- 用例增加执行器类型：
--   plan   按预期操作 JSON 回放（engine.replay，工作台探索产出，动作限于引擎白名单）
--   module 按模块 JSON 回放（patrol_core.execute，导入的手工 case，支持 repeat/recognize 等）
ALTER TABLE `z_patrol_case`
  ADD COLUMN `runner` VARCHAR(16) NOT NULL DEFAULT 'plan'
  COMMENT 'plan-engine.replay / module-patrol_core' AFTER `plan_path`;
