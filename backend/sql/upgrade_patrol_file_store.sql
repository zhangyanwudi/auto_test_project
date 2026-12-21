-- 巡检用例定义、执行历史与测试套已迁移为 page_patrol 文件存储。
-- 仅删除对应旧表；z_patrol_session 工作台会话表保留。
DROP TABLE IF EXISTS `z_patrol_suite_item`;
DROP TABLE IF EXISTS `z_patrol_run`;
DROP TABLE IF EXISTS `z_patrol_case`;
DROP TABLE IF EXISTS `z_patrol_suite`;
