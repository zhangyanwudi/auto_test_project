"""巡检工作台聊天与事件关联规则测试，不启动 Django、浏览器或网关。"""
import unittest

from apps.patrol.chat_events import paired_chat_event, with_event_id


class ChatEventIdentity(unittest.TestCase):
    def test_chat_event_uses_stable_chat_id_and_message_timestamp(self):
        message = {'id': 'chat-a', 'role': 'assistant', 'content': '回复', 'ts': 1234}
        event = paired_chat_event(message, 'assistant', message['content'])
        self.assertEqual(event['chat_id'], 'chat-a')
        self.assertEqual(event['ts'], 1234)
        self.assertEqual(event['text'], '回复')

    def test_distinct_events_get_unique_ids_even_at_same_timestamp(self):
        first = with_event_id({'type': 'stage', 'ts': 1234, 'text': '阶段 A'})
        second = with_event_id({'type': 'assistant', 'ts': 1234, 'text': '回复'})
        self.assertNotEqual(first['event_id'], second['event_id'])
        self.assertEqual(first['ts'], second['ts'])
        self.assertEqual(second['text'], '回复')

    def test_existing_event_id_is_preserved(self):
        event = with_event_id({'event_id': 'stable-id', 'type': 'user'})
        self.assertEqual(event['event_id'], 'stable-id')


if __name__ == '__main__':
    unittest.main()
