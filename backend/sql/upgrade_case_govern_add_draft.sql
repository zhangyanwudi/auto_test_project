-- 用例管理（case_govern）增量升级：增加草稿标记列，用于 AI 生成用例的草稿集
-- 适用：已按 init_case_govern.sql 建过表的环境
-- 数据库: auto_test_db
-- 执行前请确认已选择正确的数据库: USE auto_test_db;

ALTER TABLE `z_case_govern_case`
    ADD COLUMN `is_draft` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '草稿：1-AI 生成的草稿用例，待人工确认 0-正式用例' AFTER `status`;
