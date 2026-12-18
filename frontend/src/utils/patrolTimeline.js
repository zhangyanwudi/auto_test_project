function legacyPairKey(role, ts, text) {
  return ts ? `${role}\u0000${ts}\u0000${text}` : ''
}

/**
 * 归并巡检会话 chat 与实时 events。
 * chat_id/event_id 是唯一标识；ts 仅用于排序。旧数据没有 ID 时，只按角色、时间戳和全文精确配对。
 */
export function mergePatrolTimeline(messages = [], events = [], shotPathOf = () => '') {
  const items = []
  const chatIds = new Set()
  const chatItemsById = new Map()
  const legacyChatCounts = new Map()
  const seenEventIds = new Set()

  messages.forEach((message, index) => {
    if (!message.content) return
    if (message.id) chatIds.add(message.id)
    const role = message.role === 'user' ? 'user' : 'assistant'
    const key = legacyPairKey(role, message.ts, message.content)
    if (key) legacyChatCounts.set(key, (legacyChatCounts.get(key) || 0) + 1)
    const item = { ts: message.ts || 0, seq: index, type: role === 'user' ? 'user' : 'ai',
      text: message.content, images: [...(message.images || [])] }
    items.push(item)
    if (message.id) chatItemsById.set(message.id, item)
  })

  events.forEach((event, index) => {
    if (event.event_id) {
      if (seenEventIds.has(event.event_id)) return
      seenEventIds.add(event.event_id)
    }
    const ts = event.ts || 0
    if (event.type === 'user' || event.type === 'assistant') {
      if (event.chat_id && chatIds.has(event.chat_id)) {
        // 图片只保存在用户事件中；配对文字消息时把图片合并到聊天行，避免去重后截图消失。
        if (event.type === 'user') {
          const chatItem = chatItemsById.get(event.chat_id)
          const images = event.images || (event.image ? [event.image] : [])
          const known = new Set(chatItem.images)
          for (const image of images) {
            if (!known.has(image)) chatItem.images.push(image)
          }
        }
        return
      }
      // 兼容升级前没有 chat_id 的历史事件；只配对角色、时刻和全文完全相同的消息。
      if (!event.chat_id) {
        const role = event.type
        const key = legacyPairKey(role, ts, event.text || '')
        const count = legacyChatCounts.get(key) || 0
        if (count) {
          legacyChatCounts.set(key, count - 1)
          return
        }
      }
    }

    if (event.type === 'user') {
      items.push({ ts, seq: 100000 + index, type: 'user', text: event.text,
        images: event.images || (event.image ? [event.image] : []) })
      return
    }
    if (event.type === 'shot') {
      items.push({ ts, seq: 100000 + index, type: 'shot', path: event.path, text: event.text })
      return
    }
    if (event.type !== 'assistant' && event.type !== 'stage' && event.type !== 'error') return
    if (!event.text) return
    items.push({ ts, seq: 100000 + index, type: event.type === 'assistant' ? 'ai' : 'process', text: event.text })
  })

  items.sort((a, b) => (a.ts - b.ts) || (a.seq - b.seq))
  const out = []
  const shownShots = new Set()
  for (const item of items) {
    if (item.type === 'shot') {
      if (!item.path || shownShots.has(item.path)) continue
      shownShots.add(item.path)
      out.push(item)
      continue
    }
    out.push(item)
    const path = shotPathOf(item.text)
    if (path && !shownShots.has(path)) {
      shownShots.add(path)
      out.push({ type: 'shot', path, text: '失败现场截图（页面停留在失败时的状态）' })
    }
  }
  return out
}
