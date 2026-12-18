import assert from 'node:assert/strict'
import test from 'node:test'
import { mergePatrolTimeline } from './patrolTimeline.js'

test('不同消息和事件即使时间戳相同也全部保留', () => {
  const chat = [
    { id: 'chat-user', role: 'user', content: '开始探索', ts: 1000 },
    { id: 'chat-ai', role: 'assistant', content: '我会先分析步骤', ts: 1000 },
  ]
  const events = [
    { event_id: 'event-user', chat_id: 'chat-user', type: 'user', text: '开始探索', ts: 1000 },
    { event_id: 'event-ai', chat_id: 'chat-ai', type: 'assistant', text: '我会先分析步骤', ts: 1000 },
    { event_id: 'event-stage', type: 'stage', text: '正在准备', ts: 1000 },
    { event_id: 'event-stage-2', type: 'stage', text: '正在打开页面', ts: 1000 },
  ]

  const timeline = mergePatrolTimeline(chat, events)
  assert.deepEqual(timeline.map((item) => item.text), ['开始探索', '我会先分析步骤', '正在准备', '正在打开页面'])
  assert.deepEqual(timeline.map((item) => item.type), ['user', 'ai', 'process', 'process'])
})

test('用户回显与已落库消息配对时保留实时事件中的截图', () => {
  const chat = [{ id: 'chat-user', role: 'user', content: '按截图探索', ts: 1500 }]
  const events = [{ event_id: 'event-user', chat_id: 'chat-user', type: 'user',
    text: '按截图探索', images: ['/tmp/hint-1.png'], ts: 1500 }]

  const timeline = mergePatrolTimeline(chat, events)
  assert.equal(timeline.length, 1)
  assert.deepEqual(timeline[0].images, ['/tmp/hint-1.png'])
})

test('只将旧格式中完全相同的聊天回显配对，不吞掉不同阶段事件', () => {
  const chat = [{ role: 'assistant', content: '处理中', ts: 2000 }]
  const events = [
    { type: 'assistant', text: '处理中', ts: 2000 },
    { type: 'stage', text: '处理中（打开浏览器）', ts: 2000 },
    { type: 'stage', text: '处理中（等待页面）', ts: 2000 },
  ]

  const timeline = mergePatrolTimeline(chat, events)
  assert.deepEqual(timeline.map((item) => item.text), [
    '处理中', '处理中（打开浏览器）', '处理中（等待页面）',
  ])
})

test('重复传入同一 event_id 时只显示一次', () => {
  const event = { event_id: 'same-event', type: 'stage', text: '正在运行', ts: 3000 }
  const timeline = mergePatrolTimeline([], [event, { ...event }])
  assert.equal(timeline.length, 1)
})
