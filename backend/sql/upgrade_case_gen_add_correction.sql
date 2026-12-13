-- AI 生成用例：新增人工修正记录表 z_case_gen_correction（修正会注入后续生成的提示词）
-- 适用：已按 init_case_govern.sql 建过表的环境
-- 数据库: auto_test_db
-- 执行前请确认已选择正确的数据库: USE auto_test_db;

CREATE TABLE IF NOT EXISTS `z_case_gen_correction` (
    `id`             BIGINT        NOT NULL AUTO_INCREMENT COMMENT '自增主键',
    `issue_type`     VARCHAR(64)   NOT NULL                COMMENT '问题类型',
    `original_text`  TEXT          NOT NULL                COMMENT '错误写法',
    `corrected_text` TEXT          NOT NULL                COMMENT '正确写法',
    `note`           VARCHAR(512)  NOT NULL DEFAULT ''     COMMENT '备注',
    `create_time`    DATETIME(6)   NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '创建时间',
    PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci COMMENT='AI生成用例-人工修正记录';
