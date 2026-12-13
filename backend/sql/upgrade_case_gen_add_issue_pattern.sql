-- AI生成用例：需求质检问题模式库 + 自动处理日志
-- 适用：已按 init_case_govern.sql 建过表的环境
-- 数据库: auto_test_db
-- 执行前请确认已选择正确的数据库: USE auto_test_db;

CREATE TABLE IF NOT EXISTS `z_case_gen_issue_pattern` (
    `id`               BIGINT        NOT NULL AUTO_INCREMENT COMMENT '自增主键',
    `code`             VARCHAR(16)   NOT NULL                COMMENT '模式编号，如 P-001',
    `kind`             VARCHAR(32)   NOT NULL                COMMENT '类别：矛盾 / 重复或歧义 / 缺失或不可执行',
    `description`      VARCHAR(255)  NOT NULL                COMMENT '模式描述，如「术语未定义」',
    `example`          VARCHAR(512)  NOT NULL DEFAULT ''     COMMENT '示例（首次出现时的问题摘要）',
    `level`            VARCHAR(16)   NOT NULL DEFAULT 'ask'  COMMENT '处理级别：ask-询问 auto-自动忽略',
    `confirm_count`    INT           NOT NULL DEFAULT 0      COMMENT '人工确认次数（忽略 / 确认无误）',
    `doc_count`        INT           NOT NULL DEFAULT 0      COMMENT '确认来自的不同文档数',
    `revoke_count`     INT           NOT NULL DEFAULT 0      COMMENT '自动忽略被撤销次数',
    `source_docs`      TEXT          NULL                    COMMENT '确认过的文档标识（分析记录ID，逗号分隔）',
    `create_time`      DATETIME(6)   NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '创建时间',
    `update_time`      DATETIME(6)   NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6) COMMENT '更新时间',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_code` (`code`),
    KEY `idx_kind_level` (`kind`, `level`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci COMMENT='AI生成用例-需求质检问题模式库';

CREATE TABLE IF NOT EXISTS `z_case_gen_issue_pattern_log` (
    `id`            BIGINT        NOT NULL AUTO_INCREMENT COMMENT '自增主键',
    `pattern_code`  VARCHAR(16)   NOT NULL                COMMENT '模式编号',
    `analysis_id`   BIGINT        NULL                    COMMENT '分析记录ID',
    `action`        VARCHAR(32)   NOT NULL                COMMENT 'auto_skip-自动忽略 confirm-人工确认 revoke-撤销自动忽略 promote-升级为自动忽略 demote-降回询问',
    `issue_summary` VARCHAR(512)  NOT NULL DEFAULT ''     COMMENT '问题摘要',
    `operator`      VARCHAR(256)  NOT NULL DEFAULT ''     COMMENT '操作人（系统自动处理为 system）',
    `create_time`   DATETIME(6)   NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '创建时间',
    PRIMARY KEY (`id`),
    KEY `idx_pattern` (`pattern_code`),
    KEY `idx_analysis` (`analysis_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci COMMENT='AI生成用例-问题模式自动处理日志';
