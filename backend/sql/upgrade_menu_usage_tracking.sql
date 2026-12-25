-- 为菜单增加首页功能使用统计开关。
-- 默认关闭；仅将原有首页统计功能显式开启，其他菜单需在菜单管理中自行开启。
ALTER TABLE `z_menu`
    ADD COLUMN `is_usage_tracked` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否纳入首页功能使用统计' AFTER `status`;

UPDATE `z_menu`
SET `is_usage_tracked` = 1,
    `path` = CASE
        WHEN `path` = '' AND `menu_code` = 'case_govern' THEN '@/views/case_govern/CaseGovernManagement.vue'
        WHEN `path` = '' AND `menu_code` = 'ai_helper' THEN '@/views/ai_helper/AiHelperPage.vue'
        WHEN `path` = '' AND `menu_code` = 'mock_api' THEN '@/views/mock_api/MockApiManagement.vue'
        WHEN `path` = '' AND `menu_code` = 'scheduled_task' THEN '@/views/task/ScheduledTaskManagement.vue'
        WHEN `path` = '' AND `menu_code` = 'db_table_note' THEN '@/views/db_table_note/DbTableNote.vue'
        WHEN `path` = '' AND `menu_code` = 'config_compare' THEN '@/views/tools/ConfigCompare.vue'
        ELSE `path`
    END
WHERE `menu_code` IN (
    'case_govern',
    'ai_helper',
    'mock_api',
    'scheduled_task',
    'db_table_note',
    'config_compare'
);
