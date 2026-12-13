-- AI生成用例：需求分析记录表（模块拆分 + 需求质检结果，待人工确认后才生成测试点和用例）
-- 适用：已按 init_case_govern.sql 建过表的环境
-- 数据库: auto_test_db
-- 执行前请确认已选择正确的数据库: USE auto_test_db;

CREATE TABLE IF NOT EXISTS `z_case_gen_analysis` (
    `id`           BIGINT        NOT NULL AUTO_INCREMENT COMMENT '自增主键',
    `name`         VARCHAR(128)  NOT NULL DEFAULT ''     COMMENT '草稿名称',
    `requirement`  LONGTEXT      NOT NULL                COMMENT '需求原文',
    `status`       VARCHAR(16)   NOT NULL DEFAULT 'analyzing' COMMENT 'analyzing-分析中 pending-待确认 confirmed-已确认 failed-失败',
    `reqs_json`    LONGTEXT      NULL                    COMMENT '结构化需求（模块拆分结果）JSON',
    `issues_json`  LONGTEXT      NULL                    COMMENT '需求质检问题 JSON，每条含处理状态 decision',
    `error`        VARCHAR(512)  NOT NULL DEFAULT ''     COMMENT '失败原因',
    `creator`      VARCHAR(256)  NOT NULL DEFAULT ''     COMMENT '创建人',
    `create_time`  DATETIME(6)   NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '创建时间',
    `update_time`  DATETIME(6)   NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6) COMMENT '更新时间',
    PRIMARY KEY (`id`),
    KEY `idx_status` (`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci COMMENT='AI生成用例-需求分析记录';
