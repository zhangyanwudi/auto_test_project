"""定时任务执行结果的钉钉机器人通知。"""
import logging
from urllib.parse import urlencode, urljoin

from django.conf import settings

from base_utils.config_base import get_config
from base_utils.robot_message import RobotMessage

logger = logging.getLogger(__name__)


def _configured_robots():
    """读取钉钉机器人配置；支持 robots 列表/映射及旧版单机器人配置。"""
    section = get_config('dingtalk', default={})
    if not isinstance(section, dict):
        return []

    raw_robots = section.get('robots')
    robots = []
    if isinstance(raw_robots, dict):
        entries = [dict(value or {}, id=key) for key, value in raw_robots.items() if isinstance(value, dict)]
    elif isinstance(raw_robots, list):
        entries = [item for item in raw_robots if isinstance(item, dict)]
    else:
        entries = []

    for item in entries:
        robot_id = str(item.get('id') or '').strip()
        name = str(item.get('name') or robot_id).strip()
        webhook = item.get('webhook_url') or item.get('robot_webhook_url') or ''
        secret = item.get('secret') or item.get('robot_secret') or ''
        if robot_id and webhook and secret:
            robots.append({
                'id': robot_id,
                'name': name,
                'webhook_url': webhook,
                'secret': secret,
                'page_url': str(item.get('page_url') or '').strip(),
            })

    # 保持既有单机器人配置可用，选择 ID 为 default。
    if not robots and section.get('robot_webhook_url') and section.get('robot_secret'):
        robots.append({
            'id': 'default',
            'name': str(section.get('robot_name') or '默认机器人'),
            'webhook_url': section['robot_webhook_url'],
            'secret': section['robot_secret'],
            'page_url': str(section.get('page_url') or '').strip(),
        })
    return robots


def list_notification_robots():
    """返回可供前端选择的机器人信息，不暴露 webhook 和 secret。"""
    return [{'id': item['id'], 'name': item['name']} for item in _configured_robots()]


def _build_execution_url(robot, task_id, run_log_id):
    """生成定时任务执行详情的前端深链接。"""
    section = get_config('dingtalk', default={})
    base_url = robot.get('page_url') or (section.get('page_url') if isinstance(section, dict) else '')
    base_url = base_url or getattr(settings, 'FRONTEND_URL', '')
    if not base_url or not run_log_id:
        return ''
    page = urljoin(str(base_url).rstrip('/') + '/', 'home')
    query = urlencode({
        'menu': 'scheduled_task',
        'task_id': task_id,
        'run_log_id': run_log_id,
    })
    return f'{page}?{query}'


def send_task_result_notification(task, ok, message, detail=None, run_log_id=None):
    """按任务绑定的机器人发送测试套执行结果；任何通知异常都不会影响任务收尾。"""
    robot_id = str(getattr(task, 'notification_robot_id', '') or '').strip()
    if not robot_id or (getattr(task, 'execution_type', '') or '') != 'suite':
        return

    robot = next((item for item in _configured_robots() if item['id'] == robot_id), None)
    if robot is None:
        logger.warning('scheduled task notification robot is unavailable: task_id=%s robot_id=%s', task.id, robot_id)
        return

    detail = detail if isinstance(detail, dict) else {}
    suites = detail.get('suites') if isinstance(detail.get('suites'), list) else []
    status = '成功' if ok else '失败'
    lines = [
        f'### 定时任务执行{status}',
        f'- **任务：** {getattr(task, "task_name", "")}',
        f'- **整体结果：** {message or status}',
    ]
    if suites:
        lines.append('- **测试套结果：**')
        for suite in suites:
            suite_status = '成功' if suite.get('success') else '失败'
            suite_name = str(suite.get('suite_name') or suite.get('suite_id') or '未命名测试套')
            lines.append(f'  - {suite.get("order", "")}. **{suite_name}：{suite_status}** — {suite.get("message", "")}')
            failures = suite.get('fail_msgs')
            if isinstance(failures, list) and failures:
                lines.extend(f'    - {str(item)}' for item in failures[:5])
                if len(failures) > 5:
                    lines.append(f'    - 另有 {len(failures) - 5} 个失败用例未展示')
    else:
        suite_name = str(detail.get('suite_name') or detail.get('suite_id') or '')
        if suite_name:
            lines.append(f'- **测试套：** {suite_name}')
        failures = detail.get('fail_msgs')
        if isinstance(failures, list) and failures:
            lines.append('- **失败用例：**')
            lines.extend(f'  - {str(item)}' for item in failures[:10])
            if len(failures) > 10:
                lines.append(f'  - 另有 {len(failures) - 10} 个失败用例未展示')
    detail_url = _build_execution_url(robot, task.id, run_log_id)
    if detail_url:
        lines.extend(['', f'[点击查看本次执行详情]({detail_url})'])

    try:
        sent = RobotMessage(robot['webhook_url'], secret=robot['secret']).send_markdown_message(
            f'定时任务执行{status}', '\n'.join(lines)
        )
        if not sent:
            logger.warning('scheduled task notification was rejected: task_id=%s robot_id=%s', task.id, robot_id)
    except Exception:  # noqa: BLE001 - 通知异常不得影响任务结果和运行状态清理
        logger.exception('scheduled task notification failed: task_id=%s robot_id=%s', task.id, robot_id)
