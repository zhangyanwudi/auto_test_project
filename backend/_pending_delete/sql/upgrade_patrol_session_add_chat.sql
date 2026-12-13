-- 会话保存与 AI 的对话上下文：页面展示的对话就是提交给 AI 的内容
-- 清除页面对话时同时清空此列，下次对话不带任何历史
ALTER TABLE `z_patrol_session`
  ADD COLUMN `chat` LONGTEXT NULL COMMENT '与 AI 的对话消息 JSON 数组（即上下文）' AFTER `events`;
