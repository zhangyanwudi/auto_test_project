<template>
  <!-- 公共对话渲染：用户气泡 / AI 气泡 / 截图卡片，按数组顺序渲染 -->
  <div class="chat-msg-list">
    <template v-for="(e, i) in messages" :key="'cm' + i">
      <div v-if="e.type === 'user'" class="msg user">
        <div v-if="e.text" class="user-text">{{ e.text }}</div>
        <div v-if="e.images && e.images.length" class="user-imgs">
          <template v-for="p in e.images" :key="p">
            <el-image
              v-if="urlOf(p)"
              :src="urlOf(p)"
              :preview-src-list="e.images.map((x) => urlOf(x)).filter(Boolean)"
              fit="cover"
              class="user-img"
            />
            <div v-else class="shot-loading">截图加载中…</div>
          </template>
        </div>
      </div>
      <div v-else-if="e.type === 'ai'" class="msg ai">{{ e.text }}</div>
      <div v-else-if="e.type === 'process'" class="process-line">{{ e.text }}</div>
      <div v-else-if="e.type === 'shot'" class="msg ai shot-msg">
        <div class="shot-title">{{ e.text }}</div>
        <el-image
          v-if="urlOf(e.path)"
          :src="urlOf(e.path)"
          :preview-src-list="[urlOf(e.path)]"
          fit="contain"
          class="shot-img"
        />
        <div v-else class="shot-loading">截图加载中…</div>
      </div>
    </template>
  </div>
</template>

<script setup>
/**
 * 公共对话消息列表：AI 助手与 AI 探索工作台共用。
 * 气泡样式、图片预览、截图卡片只在这里实现一份；新增聊天窗口直接复用。
 * 后续要改气泡外观，只改这个组件。
 */
const props = defineProps({
  // [{ type: 'user'|'ai'|'shot', text, images?: string[], path?: string }]
  messages: { type: Array, default: () => [] },
  // 图片路径 → 可显示 URL（blob / 直链）的映射，由调用方按需提供
  shotUrls: { type: Object, default: () => ({}) },
})

function urlOf(path) {
  return path ? props.shotUrls[path] || '' : ''
}
</script>

<style scoped>
.chat-msg-list { display: flex; flex-direction: column; gap: 8px; }
.msg { max-width: 92%; font-size: 13px; line-height: 1.65; padding: 8px 12px; border-radius: 8px; }
.msg.user { align-self: flex-end; background: var(--el-color-primary); color: #fff; }
.msg.ai { align-self: flex-start; background: var(--el-fill-color-light, #f5f7fa); color: var(--el-text-color-regular); }
.user-text { white-space: pre-wrap; word-break: break-word; }
.user-imgs { display: flex; flex-wrap: wrap; gap: 6px; }
.user-img { display: block; width: 220px; height: 140px; object-fit: cover; border-radius: 6px; margin-top: 6px; }
.shot-msg { max-width: 100%; }
.shot-title { font-size: 12px; color: #909399; margin-bottom: 6px; }
.shot-img { width: 220px; height: 140px; border: 1px solid var(--el-border-color-lighter, #ebeef5); border-radius: 6px; cursor: zoom-in; }
.shot-loading { font-size: 12px; color: #a8abb2; }
.process-line { align-self: center; font-size: 12px; color: #a8abb2; padding: 2px 8px; }
</style>
