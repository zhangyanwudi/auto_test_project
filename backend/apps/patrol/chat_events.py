"""工作台聊天消息与实时事件的稳定关联标识。"""
import uuid


def paired_chat_event(message, event_type, text, **extra):
    """把已落库聊天消息映射成实时事件，使用消息 ID 配对而非依赖毫秒时间戳。"""
    event = {
        'type': event_type,
        'text': text,
        'chat_id': message['id'],
        'ts': message['ts'],
    }
    event.update(extra)
    return event


def with_event_id(event):
    """给每个实时事件分配独立 ID；时间戳仅用于排序，不承担唯一性。"""
    out = dict(event)
    out.setdefault('event_id', uuid.uuid4().hex)
    return out
