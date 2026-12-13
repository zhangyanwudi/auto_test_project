-- 页面 AI 巡检工作台：会话 / 用例库 / 测试套 / 执行记录
-- 约定：时间字段存 UTC，展示时统一走 base_utils.time_base.format_datetime_utc8

CREATE TABLE IF NOT EXISTS `z_patrol_session` (
  `id`          BIGINT       NOT NULL AUTO_INCREMENT COMMENT '主键',
  `name`        VARCHAR(160) NOT NULL DEFAULT '' COMMENT '会话标题（取描述前 30 字）',
  `case_name`   VARCHAR(160) NOT NULL DEFAULT '' COMMENT '模块--页面--操作',
  `project`     VARCHAR(64)  NOT NULL DEFAULT '' COMMENT '项目（决定前置条件）',
  `env_key`     VARCHAR(32)  NOT NULL DEFAULT '' COMMENT '环境标识，如 test',
  `account`     VARCHAR(64)  NOT NULL DEFAULT '' COMMENT '执行账号',
  `data_prefix` VARCHAR(32)  NOT NULL DEFAULT 'auto' COMMENT '数据前缀，如 auto',
  `description` LONGTEXT     NOT NULL COMMENT '用户原始描述',
  `status`      VARCHAR(16)  NOT NULL DEFAULT 'draft'
                COMMENT 'draft/exploring/awaiting_confirm/verified/ready/failed',
  `spec_path`   VARCHAR(255) NOT NULL DEFAULT '' COMMENT 'requirements 文件路径',
  `plan_path`   VARCHAR(255) NOT NULL DEFAULT '' COMMENT '预期操作 JSON 路径',
  `verify_ok`   TINYINT      NOT NULL DEFAULT 0 COMMENT '整流程回放是否通过',
  `error`       VARCHAR(512) NOT NULL DEFAULT '' COMMENT '最近一次失败原因',
  `creator`     VARCHAR(128) NOT NULL DEFAULT '' COMMENT '创建人',
  `create_time` DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `update_time` DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_case_name` (`case_name`),
  KEY `idx_status` (`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='页面巡检探索会话';

CREATE TABLE IF NOT EXISTS `z_patrol_case` (
  `id`              BIGINT       NOT NULL AUTO_INCREMENT COMMENT '主键',
  `name`            VARCHAR(160) NOT NULL COMMENT '用例名称：模块--页面--操作',
  `module`          VARCHAR(64)  NOT NULL DEFAULT '' COMMENT '模块',
  `page`            VARCHAR(64)  NOT NULL DEFAULT '' COMMENT '页面',
  `plan_path`       VARCHAR(255) NOT NULL DEFAULT '' COMMENT '预期操作 JSON 路径',
  `plan_version`    INT          NOT NULL DEFAULT 1 COMMENT 'plan 版本，修复一次 +1',
  `step_count`      INT          NOT NULL DEFAULT 0 COMMENT '步骤数',
  `status`          VARCHAR(16)  NOT NULL DEFAULT 'active'
                    COMMENT 'active/broken/repairing/disabled',
  `last_status`     VARCHAR(16)  NOT NULL DEFAULT 'never' COMMENT 'passed/failed/never',
  `last_run_at`     DATETIME     NULL DEFAULT NULL COMMENT '最近执行时间',
  `last_duration_ms` INT         NOT NULL DEFAULT 0 COMMENT '最近执行耗时（毫秒）',
  `repair_count`    INT          NOT NULL DEFAULT 0 COMMENT '修复次数',
  `last_repair_at`  DATETIME     NULL DEFAULT NULL COMMENT '最近修复通过时间',
  `session_id`      BIGINT       NOT NULL DEFAULT 0 COMMENT '来源会话',
  `creator`         VARCHAR(128) NOT NULL DEFAULT '',
  `create_time`     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `update_time`     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_name` (`name`),
  KEY `idx_module_page` (`module`, `page`),
  KEY `idx_status` (`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='页面巡检用例库';

CREATE TABLE IF NOT EXISTS `z_patrol_suite` (
  `id`           BIGINT       NOT NULL AUTO_INCREMENT COMMENT '主键',
  `name`         VARCHAR(128) NOT NULL COMMENT '测试套名称',
  `module`       VARCHAR(64)  NOT NULL DEFAULT '' COMMENT '所属模块',
  `stop_on_fail` TINYINT      NOT NULL DEFAULT 0 COMMENT '1-失败即停 0-失败继续',
  `creator`      VARCHAR(128) NOT NULL DEFAULT '',
  `create_time`  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `update_time`  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_module` (`module`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='页面巡检测试套';

CREATE TABLE IF NOT EXISTS `z_patrol_suite_item` (
  `id`         BIGINT NOT NULL AUTO_INCREMENT COMMENT '主键',
  `suite_id`   BIGINT NOT NULL COMMENT '测试套 ID',
  `case_id`    BIGINT NOT NULL COMMENT '用例 ID（引用，不存快照）',
  `sort_order` INT    NOT NULL DEFAULT 0 COMMENT '执行顺序，从 0 开始',
  `create_time` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_suite_case` (`suite_id`, `case_id`),
  KEY `idx_suite_order` (`suite_id`, `sort_order`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='测试套内用例顺序';

CREATE TABLE IF NOT EXISTS `z_patrol_run` (
  `id`           BIGINT      NOT NULL AUTO_INCREMENT COMMENT '主键',
  `case_id`      BIGINT      NOT NULL DEFAULT 0 COMMENT '用例 ID',
  `suite_id`     BIGINT      NOT NULL DEFAULT 0 COMMENT '测试套 ID，0 表示单条执行',
  `plan_version` INT         NOT NULL DEFAULT 0 COMMENT '执行时使用的 plan 版本',
  `status`       VARCHAR(16) NOT NULL DEFAULT 'running' COMMENT 'running/passed/failed',
  `message`      VARCHAR(512) NOT NULL DEFAULT '' COMMENT '结果说明',
  `duration_ms`  INT         NOT NULL DEFAULT 0 COMMENT '耗时（毫秒）',
  `detail`       LONGTEXT    NOT NULL COMMENT '逐步事件 JSON 数组',
  `create_time`  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_case_time` (`case_id`, `create_time`),
  KEY `idx_suite` (`suite_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='页面巡检执行记录';

-- 侧栏菜单：父级「页面巡检」+ 工作台 / 用例库
INSERT IGNORE INTO `z_menu`
  (`menu_name`, `menu_code`, `path`, `icon`, `sort_order`, `status`, `create_time`, `update_time`, `parent_id`)
VALUES
  ('页面巡检', 'patrol', '', 'Monitor', 45, 1, NOW(6), NOW(6), NULL);

INSERT IGNORE INTO `z_menu`
  (`menu_name`, `menu_code`, `path`, `icon`, `sort_order`, `status`, `create_time`, `update_time`, `parent_id`)
SELECT 'AI 探索工作台', 'patrol_workbench', '@/views/patrol/PatrolWorkbench.vue', 'ChatDotRound', 451, 1, NOW(6), NOW(6), p.id
FROM `z_menu` p WHERE p.menu_code = 'patrol';

INSERT IGNORE INTO `z_menu`
  (`menu_name`, `menu_code`, `path`, `icon`, `sort_order`, `status`, `create_time`, `update_time`, `parent_id`)
SELECT '巡检用例库', 'patrol_library', '@/views/patrol/PatrolLibrary.vue', 'Files', 452, 1, NOW(6), NOW(6), p.id
FROM `z_menu` p WHERE p.menu_code = 'patrol';

