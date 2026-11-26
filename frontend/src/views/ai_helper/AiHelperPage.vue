<template>
  <div class="ai-helper-container">
    <!-- 历史对话抽屉遮罩 -->
    <transition name="fade">
      <div v-if="showSidebar" class="sidebar-mask" @click="showSidebar = false"></div>
    </transition>
    <!-- 历史对话抽屉（默认隐藏，点击顶部「历史对话」展开） -->
    <transition name="slide">
    <div v-if="showSidebar" class="sidebar">
      <div class="sidebar-title">历史对话</div>
      <div class="conversation-list" v-loading="listLoading">
        <div
          v-for="conv in conversations"
          :key="conv.conversation_code"
          class="conversation-item"
          :class="{ active: currentCode === conv.conversation_code }"
          @click="selectConversation(conv.conversation_code)"
        >
          <div class="conv-info">
            <div class="conv-title">{{ conv.title || '新对话' }}</div>
            <div class="conv-time">{{ formatTime(conv.update_time) }}</div>
          </div>
          <el-button
            class="conv-delete"
            :icon="Delete"
            text
            size="small"
            @click.stop="handleDeleteConversation(conv.conversation_code)"
          />
        </div>
        <el-empty v-if="!listLoading && conversations.length === 0" description="暂无对话" :image-size="60" />
      </div>
      <div class="sidebar-footer">
        <el-button
          type="danger"
          :icon="Delete"
          plain
          :disabled="conversations.length === 0"
          :loading="clearingAll"
          @click="handleClearAllConversations"
        >
          清空全部对话
        </el-button>
      </div>
    </div>
    </transition>

    <!-- 聊天区域（占满剩余宽度） -->
    <div class="chat-area">
      <!-- 顶部工具栏：历史对话开关、新对话、当前标题、清空消息 -->
      <div class="chat-toolbar">
        <div class="toolbar-left">
          <el-button :icon="Menu" @click="showSidebar = !showSidebar">
            历史对话
          </el-button>
          <el-button type="primary" :icon="Plus" :loading="creatingConversation" @click="handleNewConversation">
            新对话
          </el-button>
          <span v-if="currentCode" class="chat-title">{{ currentTitle }}</span>
        </div>
        <el-button
          v-if="currentCode"
          type="danger"
          :icon="Delete"
          text
          size="small"
          :disabled="messages.length === 0"
          :loading="clearingMessages"
          @click="handleClearConversationMessages"
        >
          清空消息
        </el-button>
      </div>

      <!-- 无对话时的欢迎页 -->
      <div v-if="!currentCode" class="welcome">
        <div class="welcome-icon">
          <el-icon :size="64"><ChatDotRound /></el-icon>
        </div>
        <h2>AI 助手</h2>
        <p>点击「新对话」开始，或从「历史对话」中选择已有对话</p>
        <p class="welcome-hint">
          支持上传 JSON / Excel / 图片文件进行分析和比对<br>
          拖拽文件到对话框或粘贴文件即可上传
        </p>
      </div>

      <!-- 对话界面 -->
      <template v-else>
        <ChatBody
          :conversation-code="currentCode"
          v-model:messages="messages"
          :sending="sending"
          :model-provider="modelProvider"
          :model-providers="modelProviders"
          @update:model-provider="modelProvider = $event"
          @send="onSend"
        />
      </template>
    </div>
  </div>
</template>

<script setup>
import { ref, computed } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Delete, ChatDotRound, Menu } from '@element-plus/icons-vue'
import {
  fetchConversations,
  createConversation,
  deleteConversation,
  fetchConversationMessages,
  sendMessage,
  clearAllConversations,
  clearConversationMessages,
  fetchModels,
} from '../../api/ai_helper/index.js'
import ChatBody from '../../components/ChatBody.vue'

const conversations = ref([])
const currentCode = ref('')
const messages = ref([])
const sending = ref(false)
const listLoading = ref(false)
const creatingConversation = ref(false)
const clearingAll = ref(false)
const clearingMessages = ref(false)
const modelProvider = ref('gateway')
const modelProviders = ref([])
// 历史对话抽屉是否展开，默认隐藏以让聊天区域占满窗口
const showSidebar = ref(false)

const currentTitle = computed(() => {
  const conv = conversations.value.find((c) => c.conversation_code === currentCode.value)
  return conv ? (conv.title || '新对话') : ''
})

function formatTime(iso) {
  if (!iso) return ''
  const d = new Date(iso)
  const now = new Date()
  const diff = now - d
  if (diff < 60_000) return '刚刚'
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)}分钟前`
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)}小时前`
  const month = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  const hour = String(d.getHours()).padStart(2, '0')
  const minute = String(d.getMinutes()).padStart(2, '0')
  if (d.getFullYear() === now.getFullYear()) {
    return `${month}-${day} ${hour}:${minute}`
  }
  return `${d.getFullYear()}-${month}-${day}`
}

async function loadConversations() {
  listLoading.value = true
  try {
    const res = await fetchConversations()
    if (res.code === 0) {
      conversations.value = res.data || []
    }
  } catch {
    // 401 等由全局拦截处理
  } finally {
    listLoading.value = false
  }
}

async function loadMessages(conversationCode) {
  try {
    const res = await fetchConversationMessages(conversationCode)
    if (res.code === 0) {
      messages.value = res.data || []
    }
  } catch {
    // ignore
  }
}

function selectConversation(code) {
  showSidebar.value = false
  if (currentCode.value === code) return
  currentCode.value = code
  messages.value = []
  loadMessages(code)
}

async function handleNewConversation() {
  creatingConversation.value = true
  try {
    const res = await createConversation()
    if (res.code === 0 && res.data) {
      conversations.value.unshift(res.data)
      selectConversation(res.data.conversation_code)
    } else {
      ElMessage.error(res.message || '创建失败')
    }
  } catch {
    ElMessage.error('创建对话失败')
  } finally {
    creatingConversation.value = false
  }
}

async function handleDeleteConversation(code) {
  try {
    await ElMessageBox.confirm('确定要删除该对话吗？', '提示', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    const res = await deleteConversation(code)
    if (res.code === 0) {
      conversations.value = conversations.value.filter((c) => c.conversation_code !== code)
      if (currentCode.value === code) {
        currentCode.value = ''
        messages.value = []
      }
      ElMessage.success('已删除')
    } else {
      ElMessage.error(res.message || '删除失败')
    }
  } catch {
    ElMessage.error('删除失败')
  }
}

async function handleClearAllConversations() {
  try {
    await ElMessageBox.confirm(
      '确定要清空全部对话记录吗？此操作不可恢复。',
      '清空全部对话',
      {
        confirmButtonText: '确定清空',
        cancelButtonText: '取消',
        type: 'warning',
      },
    )
  } catch {
    return
  }
  clearingAll.value = true
  try {
    const res = await clearAllConversations()
    if (res.code === 0) {
      conversations.value = []
      currentCode.value = ''
      messages.value = []
      ElMessage.success(res.message || '已清空全部对话')
    } else {
      ElMessage.error(res.message || '清空失败')
    }
  } catch {
    ElMessage.error('清空全部对话失败')
  } finally {
    clearingAll.value = false
  }
}

async function handleClearConversationMessages() {
  try {
    await ElMessageBox.confirm(
      '确定要清空当前对话的所有消息吗？此操作不可恢复。',
      '清空消息',
      {
        confirmButtonText: '确定清空',
        cancelButtonText: '取消',
        type: 'warning',
      },
    )
  } catch {
    return
  }
  clearingMessages.value = true
  try {
    const res = await clearConversationMessages(currentCode.value)
    if (res.code === 0) {
      messages.value = []
      ElMessage.success(res.message || '消息已清空')
    } else {
      ElMessage.error(res.message || '清空失败')
    }
  } catch {
    ElMessage.error('清空消息失败')
  } finally {
    clearingMessages.value = false
  }
}

async function onSend({ message, fileIds, onReply, onError }) {
  sending.value = true
  try {
    const res = await sendMessage(currentCode.value, message, fileIds, modelProvider.value)
    if (res.code === 0 && res.data) {
      if (!currentCode.value && res.data.conversation_code) {
        currentCode.value = res.data.conversation_code
        await loadConversations()
      }
      onReply(res.data.reply)

      // 更新标题
      const conv = conversations.value.find((c) => c.conversation_code === currentCode.value)
      if (conv && res.data.title) {
        conv.title = res.data.title
      }
    } else {
      onError(res.message || '请求失败')
    }
  } catch {
    onError('发送消息失败')
  } finally {
    sending.value = false
  }
}

// 初始化
loadConversations()
// 预加载可用模型列表（网关 / 本地）
fetchModels().then(res => {
  if (res.code === 0 && res.data && res.data.providers && res.data.providers.length > 0) {
    modelProviders.value = res.data.providers
  }
}).catch(() => {}).finally(() => {
  // 兜底：确保始终有默认选项
  // （本地模型必须由后端真实查询到才展示，不能在此处臆造）
  if (modelProviders.value.length === 0) {
    modelProviders.value = [
      { key: 'gateway', label: '智能体网关' },
    ]
  }
})
</script>

<style scoped>
.ai-helper-container {
  position: relative;
  display: flex;
  height: calc(100vh - 140px);
  background: #fff;
  border-radius: 8px;
  overflow: hidden;
  box-shadow: 0 2px 12px rgba(0, 0, 0, 0.06);
}

/* ---- 历史对话抽屉（覆盖在聊天区域左侧） ---- */
.sidebar-mask {
  position: absolute;
  inset: 0;
  z-index: 10;
  background: rgba(0, 0, 0, 0.2);
}

.sidebar {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 0;
  z-index: 20;
  width: 280px;
  display: flex;
  flex-direction: column;
  background: #fafbfc;
  border-right: 1px solid #ebeef5;
  box-shadow: 4px 0 16px rgba(0, 0, 0, 0.08);
}

.fade-enter-active, .fade-leave-active { transition: opacity 0.2s ease; }
.fade-enter-from, .fade-leave-to { opacity: 0; }
.slide-enter-active, .slide-leave-active { transition: transform 0.2s ease; }
.slide-enter-from, .slide-leave-to { transform: translateX(-100%); }

.sidebar-title {
  padding: 14px 16px;
  font-size: 15px;
  font-weight: 600;
  color: #303133;
  border-bottom: 1px solid #ebeef5;
}

.conversation-list {
  flex: 1;
  overflow-y: auto;
  padding: 8px;
}

.conversation-item {
  display: flex;
  align-items: center;
  padding: 12px;
  border-radius: 8px;
  cursor: pointer;
  margin-bottom: 4px;
  transition: background 0.15s;
}

.conversation-item:hover {
  background: #ecf5ff;
}

.conversation-item.active {
  background: #d9ecff;
}

.conv-info {
  flex: 1;
  min-width: 0;
}

.conv-title {
  font-size: 14px;
  font-weight: 500;
  color: #303133;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.conv-time {
  font-size: 12px;
  color: #909399;
  margin-top: 4px;
}

.conv-delete {
  opacity: 0;
  transition: opacity 0.15s;
  color: #909399;
}

.conversation-item:hover .conv-delete {
  opacity: 1;
}

.conv-delete:hover {
  color: #f56c6c;
}

/* ---- 右侧聊天区域 ---- */
.chat-area {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.welcome {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  color: #909399;
}

.welcome-icon {
  color: #c0c4cc;
  margin-bottom: 16px;
}

.welcome h2 {
  margin: 0 0 8px;
  font-size: 22px;
  font-weight: 600;
  color: #606266;
}

.welcome p {
  margin: 0;
  font-size: 14px;
}

.welcome-hint {
  margin-top: 10px !important;
  font-size: 12px !important;
  color: #a8abb2 !important;
  text-align: center;
  line-height: 1.7 !important;
}

.chat-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 16px;
  border-bottom: 1px solid #ebeef5;
  background: #fff;
  flex-shrink: 0;
}

.toolbar-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.chat-title {
  margin-left: 8px;
  font-size: 15px;
  font-weight: 600;
  color: #303133;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* Sidebar footer -- visually separated from the conversation list */
.sidebar-footer {
  padding: 12px 16px;
  border-top: 1px solid #ebeef5;
  flex-shrink: 0;
}

.sidebar-footer .el-button {
  width: 100%;
}
</style>
