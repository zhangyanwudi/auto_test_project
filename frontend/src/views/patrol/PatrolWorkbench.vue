<template>
  <div ref="rootRef" class="patrol-workbench">
    <!-- 中：对话 + 步骤 -->
    <section class="col-main">
      <div class="preconditions">
        <span class="pc-label">用例名称</span>
        <el-select
          v-model="caseName"
          size="small"
          style="width: 260px"
          filterable
          remote
          clearable
          allow-create
          default-first-option
          :remote-method="searchCaseNames"
          :loading="caseOptionsLoading"
          :disabled="running"
          placeholder="搜索或输入用例名称"
          @visible-change="(v) => v && searchCaseNames(caseName)"
          @change="onCaseNameChange"
        >
          <el-option
            v-for="c in caseOptions"
            :key="c.type + ':' + c.name"
            :label="c.name"
            :value="c.name"
          >
            <span>{{ c.name }}</span>
            <el-tag size="small" :type="c.type === 'formal' ? 'success' : 'info'" effect="plain" class="opt-tag">
              {{ c.type === 'formal' ? '正式' : '临时' }}
            </el-tag>
          </el-option>
        </el-select>
        <el-tag v-if="modeLabel" size="small" :type="modeTagType" effect="plain">{{ modeLabel }}</el-tag>
        <span class="pc-label">项目</span>
        <el-select
          v-model="form.project"
          size="small"
          style="width: 160px"
          placeholder="选择项目"
          :disabled="isRepair || running"
          @change="precheck = { running: false, state: '', text: '' }"
        >
          <el-option v-for="p in projects" :key="p.name" :label="p.name" :value="p.name" />
        </el-select>
        <el-button size="small" :loading="precheck.running" @click="runPrecheck">检查前置条件</el-button>
        <el-tag v-if="precheck.state" size="small" :type="precheck.state === 'ready' ? 'success' : precheck.state === 'failed' ? 'danger' : 'info'">
          {{ precheck.text }}
        </el-tag>
        <el-tag v-if="isActive" size="small" type="warning" effect="plain" class="elapsed-tag">
          进行中 · 已用时 {{ elapsedText }}
        </el-tag>
        <el-tag v-else-if="session" size="small" :type="tagType(session.status)">{{ statusText(session.status) }}</el-tag>
        <el-button v-if="session" size="small" class="clear-btn" :disabled="running" @click="clearConversation">清空对话</el-button>
        <el-button size="small" class="new-btn" :disabled="running" @click="resetConversation">新建对话</el-button>
      </div>

      <div ref="chatRef" class="chat" @scroll="onChatScroll">
        <div v-if="!session && !events.length" class="chat-empty">
          <p v-if="!caseName">先填写用例名称（「模块--页面--操作」），再用一段话描述要巡检的页面操作。</p>
          <p v-else>用一段话描述要巡检的页面操作。</p>
          <p class="hint">例如：选择活动管理菜单，点击左侧活动管理二级菜单，在页面选择活动管理 tag，点击新建，录入活动名称为 auto+{{时间}}，保存，校验页面列表是否为刚才创建的记录</p>
        </div>

        <template v-else>

          <div
            v-if="session.failure_shot && !stageEvents.some((e) => e.type === 'shot') && !timeline.length"
            class="msg ai shot-msg"
          >
            <div class="shot-title">上次失败时的页面截图</div>
            <el-image
              v-if="shotUrls[session.failure_shot]"
              :src="shotUrls[session.failure_shot]"
              :preview-src-list="[shotUrls[session.failure_shot]]"
              fit="contain"
              class="shot-img"
            />
            <div v-else class="shot-loading">截图加载中…</div>
          </div>

          <ChatMessageList :messages="timeline" :shot-urls="shotUrls" />
        </template>
      </div>

      <div class="composer" @paste="onPaste">
        <div class="composer-box">
          <el-input
            v-model="input"
            type="textarea"
            :rows="3"
            resize="none"
            :disabled="running"
            class="composer-input"
            :placeholder="isRepair
              ? (running ? '正在修复…' : '描述问题与修复方式，例如：受众截图已有内容时跳过上传，点击新增行按钮')
              : (failedStep
                ? '补充第 ' + failedStep.seq + ' 步的说明，可直接粘贴截图一起发送'
                : '描述页面操作，或回复「确认」放行写入边界')"
            @keydown.enter.exact.prevent="submit"
          />
          <div v-if="hintImages.length" class="attach-list">
            <div v-for="(h, i) in hintImages" :key="i" class="attach-card">
              <img :src="h.url" :alt="h.name" />
              <span class="attach-name">{{ h.name }}</span>
              <button type="button" class="attach-remove" @click="removeHint(i)">×</button>
            </div>
          </div>
          <div class="composer-bottom">
            <span class="composer-tip">可粘贴多张截图（Ctrl/Cmd+V）</span>
            <el-button type="primary" :loading="running" @click="submit">提交</el-button>
          </div>
        </div>
      </div>
    </section>

    <!-- 右：探索产物 -->
    <aside class="col-output">
      <div class="col-head">探索产物</div>

      <div class="mode-row">
        <el-tag size="small" :type="isRepair ? 'warning' : 'success'" effect="plain">
          {{ isRepair ? '修复回放' : (session && session.case_name ? '续探' : '新探索') }}
        </el-tag>
        <span v-if="isRepair && session.case_name" class="mode-case">{{ session.case_name }}</span>
      </div>

      <div class="steps-panel">
        <div class="steps-toggle" @click="stepsOpen = !stepsOpen">
          <span>识别步骤（{{ steps.length }}）</span>
          <span class="steps-caret">{{ stepsOpen ? '收起 ▴' : '展开 ▾' }}</span>
        </div>
        <div v-show="stepsOpen" class="steps-body">
          <div
            v-for="st in steps"
            :key="st.seq"
            class="step-line"
            :class="stepClass(st.status)"
          >
            <span class="step-n">{{ st.seq }}</span>
            <span class="step-t">{{ st.text }}</span>
            <el-tag size="small" :type="tagType(st.status)" effect="light">{{ statusText(st.status) }}</el-tag>
          </div>
          <el-empty v-if="!steps.length" description="暂无步骤" :image-size="40" />
          <div v-if="failedStep" class="retry-row">
            <span>从第 {{ failedStep.seq }} 步继续</span>
            <el-button size="small" type="primary" @click="retryFailed">重试</el-button>
          </div>
        </div>
      </div>

      <div class="progress">
        <div class="segs">
          <i
            v-for="(seg, i) in segments"
            :key="i"
            :class="seg"
          />
        </div>
        <div class="progress-text">
          <span>步骤 {{ okCount }} / {{ steps.length || '—' }}</span>
          <span>{{ failedStep ? '第 ' + failedStep.seq + ' 步失败' : session ? statusText(session.status) : '' }}</span>
        </div>
      </div>

      <div class="out-item">
        <div class="out-title">整流程回放验证</div>
        <div class="out-meta">
          {{ session && session.verify_ok ? '已通过' : '未通过 · 需全部步骤成功' }}
        </div>
        <el-button size="small" :disabled="!session || running || !steps.length" @click="doVerify">重新验证</el-button>
      </div>

      <div class="out-item">
        <div class="out-title">生成用例</div>
        <div class="out-meta">回放全部通过后解锁，生成后进入用例库</div>
        <el-button size="small" type="primary" :disabled="!canGenerate" @click="doGenerate">
          生成用例
        </el-button>
      </div>

      <div v-if="session && session.error" class="error-box">{{ session.error }}</div>
    </aside>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { requestWithToken } from '../../common/request.js'
import ChatMessageList from '../../components/chat/ChatMessageList.vue'
import {
  createSession, fetchSession, exploreSession, lookupSession, clearChat, fetchCaseNames,
  verifySession, generateCase, confirmWrite, fetchJob, fetchProjects, prepareProject, repairSession,
} from '../../api/patrol/index.js'

const route = useRoute()
const router = useRouter()
// 粘贴的截图（可多张）：[{ url: dataURL, name }]
const hintImages = ref([])
// 失败截图：需要 token，取回后转 blob URL 显示（按路径缓存）
const shotUrls = ref({})

async function loadShots(list) {
  for (const e of list) {
    if (e.type !== 'shot' || !e.path || shotUrls.value[e.path]) continue
    try {
      const res = await requestWithToken(`/api/patrol/screenshot/?path=${encodeURIComponent(e.path)}`)
      if (res.ok) shotUrls.value = { ...shotUrls.value, [e.path]: URL.createObjectURL(await res.blob()) }
    } catch (err) {
      /* 截图加载失败不影响对话 */
    }
  }
}

function onPaste(e) {
  const items = (e.clipboardData && e.clipboardData.items) || []
  let added = 0
  for (const item of items) {
    // 多张截图：全部追加，后粘的不覆盖先粘的
    if (item.type && item.type.startsWith('image/')) {
      const file = item.getAsFile && item.getAsFile()
      if (!file) continue
      added += 1
      const reader = new FileReader()
      reader.onload = () => {
        hintImages.value = [...hintImages.value, {
          url: String(reader.result || ''),
          name: (file.name && file.name !== 'image.png') ? file.name : `截图${hintImages.value.length + 1}.png`,
        }]
      }
      reader.readAsDataURL(file)
    }
  }
  if (added) e.preventDefault()
}

function removeHint(i) {
  hintImages.value = hintImages.value.filter((_, idx) => idx !== i)
}

function clearHint() {
  hintImages.value = []
}

const projects = ref([])
const sessionId = ref(0)
const session = ref(null)
// 用例名称：「模块--页面--操作」，新对话时必填；修复会话时取用例自身的名称且不可改
const caseName = ref('')
// 按名称查到的流程：case 为正式用例，session 为同名临时探索会话
const lookup = ref(null)
const lookupLoading = ref(false)
// 用例名称下拉：正式用例 + 临时用例，进入页面时为空
const caseOptions = ref([])
const caseOptionsLoading = ref(false)
const input = ref('')
const jobId = ref('')
const running = ref(false)
const events = ref([])
// 本次任务开始前的对话事件：轮询时与新任务事件拼接，保留历史
const baseEvents = ref([])
// 轮询防重入：上一次请求未返回时跳过本次，避免错误信息重复刷屏
let polling = false
const form = ref({ project: '' })
const chatRef = ref(null)
const rootRef = ref(null)
// 用户是否停留在底部：只有在底部时才跟随新内容滚动，往上翻看时不打扰
const stickBottom = ref(true)

function onChatScroll() {
  const el = chatRef.value
  if (!el) return
  stickBottom.value = el.scrollHeight - el.scrollTop - el.clientHeight < 40
}
const precheck = ref({ running: false, state: '', text: '' })
let timer = null

async function runPrecheck() {
  if (!form.value.project) return ElMessage.warning('先选择项目')
  precheck.value = { running: true, state: 'running', text: '检查中…' }
  const res = await prepareProject(form.value.project)
  if (res.code !== 0) {
    precheck.value = { running: false, state: 'failed', text: res.message }
    return
  }
  const timerId = setInterval(async () => {
    const j = await fetchJob(res.data.job_id)
    if (j.code !== 0 || j.data.status === 'running') return
    clearInterval(timerId)
    precheck.value = j.data.status === 'done'
      ? { running: false, state: 'ready', text: '已就绪' }
      : { running: false, state: 'failed', text: j.data.error || '未就绪' }
  }, 1000)
}

const steps = computed(() => {
  const bySeq = new Map()
  for (const e of events.value) {
    if (e.type !== 'step') continue
    bySeq.set(e.seq, {
      seq: e.seq, text: e.text, status: e.status,
      source: e.source, method_id: e.method_id, detail: e.detail,
    })
  }
  if (bySeq.size) return [...bySeq.values()].sort((a, b) => a.seq - b.seq)
  // 未开始/未提交时：优先展示选中用例（正式或临时节点）的步骤；没有选中时用当前会话的
  const lk = lookup.value
  const lkSteps = lk && lk.name === (caseName.value || '').trim()
    ? (lk.case?.preview_steps || lk.session?.preview_steps || [])
    : []
  if (lkSteps.length) return lkSteps
  return (session.value && session.value.preview_steps) || []
})
// 用户的文字/截图已合并进 timeline（按时间顺序与 AI 回复交错），不再单独成列
const isRepair = computed(() => !!(session.value && session.value.case_id))
// 名称对应的流程提示：修复正式用例 / 续探临时探索 / 新探索
const modeLabel = computed(() => {
  if (isRepair.value) return '修复用例'
  if (session.value && session.value.case_name) return '续探'
  // 选中同名的正式用例：有临时节点说明修复做了一半，状态「修复中」；没有则「待修复」
  if (lookup.value?.case) return lookup.value.case.has_temp_plan ? '修复中' : '待修复'
  if (lookup.value?.session) return '临时探索，将续探'
  return ''
})
const modeTagType = computed(() => {
  if (lookup.value?.case && !lookup.value.case.has_temp_plan) return 'info'
  return lookup.value?.case || isRepair.value ? 'warning' : 'info'
})

const NAME_RE = /^[^\s-]+(?:--[^\s-]+){2}$/

/** 用例名称下拉搜索：数据源为巡检用例库（正式用例 + 临时用例） */
async function searchCaseNames(q) {
  caseOptionsLoading.value = true
  try {
    const res = await fetchCaseNames(q || '')
    if (res.code === 0) caseOptions.value = res.data || []
  } catch (e) {
    /* 搜索失败不影响手动输入 */
  } finally {
    caseOptionsLoading.value = false
  }
}

/** 选中用例名称：正式用例/临时用例都把已有步骤带到右侧探索产物，并按名称判断流程 */
async function onCaseNameChange(name) {
  lookup.value = null
  const v = (name || '').trim()
  if (!NAME_RE.test(v)) return
  // 换了用例名：先清掉当前会话（对话、事件、任务），按新名称重新判断流程
  if (session.value && session.value.case_name !== v) {
    sessionId.value = 0
    session.value = null
    events.value = []
    baseEvents.value = []
    jobId.value = ''
  }
  await checkName()
  // 正式用例与临时用例的步骤都在 lookup 里，steps computed 会直接展示
}

/** 输入名称后按名称判断：正式用例 → 修复；临时探索会话 → 续探并回显已成功步骤；否则新探索 */
async function checkName(raw) {
  lookup.value = null
  const name = String(raw ?? caseName.value ?? '').trim()
  if (!NAME_RE.test(name)) return
  lookupLoading.value = true
  try {
    const res = await lookupSession(name)
    if (res.code === 0) lookup.value = res.data
  } catch (e) {
    /* 查询失败按新探索处理 */
  } finally {
    lookupLoading.value = false
  }
}
const stepsOpen = ref(false)
// 执行耗时：进行中每秒刷新，避免用户以为卡住
const elapsed = ref(0)
const elapsedText = computed(() => {
  const total = elapsed.value
  const m = Math.floor(total / 60)
  const sec = total % 60
  return m ? `${m}分${String(sec).padStart(2, '0')}秒` : `${sec}秒`
})
let elapsedTimer = null
function startElapsed() {
  elapsed.value = 0
  if (elapsedTimer) clearInterval(elapsedTimer)
  elapsedTimer = setInterval(() => { elapsed.value += 1 }, 1000)
}
function stopElapsed() {
  if (elapsedTimer) clearInterval(elapsedTimer)
  elapsedTimer = null
}
const SHOT_RE = /失败截图[:：]\s*([^）\s]+\.png)/
function shotPathOf(text) {
  const m = SHOT_RE.exec(text || '')
  return m ? m[1] : ''
}
const stageEvents = computed(() => {
  const out = []
  const shownShots = new Set()
  const pushShot = (path, text) => {
    if (!path || shownShots.has(path)) return
    shownShots.add(path)
    out.push({ type: 'shot', path, text })
  }
  for (const e of events.value) {
    if (e.type === 'shot') { pushShot(e.path, e.text); continue }
    if (e.type !== 'assistant' && e.type !== 'stage' && e.type !== 'error') continue
    if (!e.text) continue
    out.push(e)
    // 文字里的截图路径只展示一次（与 shot 事件按路径去重）
    pushShot(shotPathOf(e.text), '失败现场截图（页面停留在失败时的状态）')
  }
  return out
})

// 对话时间线 = 会话保存的对话上下文（也就是提交给 AI 的内容）+ 尚未落库的实时事件
// 同一个 ts 的消息与事件是同一句话（后端用同一时间戳），按 ts 去重只显示一次
const timeline = computed(() => {
  // 已落库的对话（chat）与实时事件（events）按 ts 归并为同一条时间线，
  // 避免两段数据简单拼接导致过程提示与 AI 回复错位。两者 ts 同为毫秒时间戳（后端统一）。
  const items = []
  const seenTs = new Set()
  const messages = (session.value && session.value.chat) || []
  messages.forEach((m, i) => {
    if (!m.content) return
    if (m.ts) seenTs.add(m.ts)
    items.push({ ts: m.ts || 0, seq: i, type: m.role === 'user' ? 'user' : 'ai', text: m.content, images: [] })
  })
  events.value.forEach((e, i) => {
    const ts = e.ts || 0
    if (e.type === 'user') {
      // 用户消息已由 chat 落库展示，同 ts 的事件只用于即时回显，去重
      if (ts && seenTs.has(ts)) return
      if (ts) seenTs.add(ts)
      items.push({ ts, seq: 100000 + i, type: 'user', text: e.text, images: e.images || (e.image ? [e.image] : []) })
      return
    }
    if (e.type === 'shot') { items.push({ ts, seq: 100000 + i, type: 'shot', path: e.path, text: e.text }); return }
    if (e.type !== 'assistant' && e.type !== 'stage' && e.type !== 'error') return
    if (!e.text) return
    if (ts && seenTs.has(ts)) return
    if (ts) seenTs.add(ts)
    // 过程提示（stage/error）与 AI 回复（assistant）分开：过程不冒充 AI 的话
    const type = e.type === 'assistant' ? 'ai' : 'process'
    items.push({ ts, seq: 100000 + i, type, text: e.text })
  })
  // 稳定排序：先按 ts，同 ts 保持原顺序
  items.sort((a, b) => (a.ts - b.ts) || (a.seq - b.seq))
  // 失败截图只展示一次（按路径去重）
  const out = []
  const shown = new Set()
  for (const it of items) {
    if (it.type === 'shot') {
      if (!it.path || shown.has(it.path)) continue
      shown.add(it.path)
      out.push(it)
      continue
    }
    out.push(it)
    const p = shotPathOf(it.text)
    if (p && !shown.has(p)) {
      shown.add(p)
      out.push({ type: 'shot', path: p, text: '失败现场截图（页面停留在失败时的状态）' })
    }
  }
  return out
})
const okCount = computed(() => steps.value.filter((s) => s.status === 'ok' || s.status === 'boundary').length)
const failedStep = computed(() => [...steps.value].reverse().find((s) => s.status === 'failed'))
const isActive = computed(() => running.value || (session.value && session.value.status === 'exploring'))
const canGenerate = computed(() => !!session.value && session.value.verify_ok && !running.value)

const segments = computed(() => {
  const list = steps.value.map((s) => (s.status === 'ok' || s.status === 'boundary' ? 'ok' : s.status === 'failed' ? 'bad' : 'now'))
  if (!list.length) return ['']
  return list
})

function statusText(s) {
  return ({
    draft: '草稿', exploring: '探索中', awaiting_confirm: '待确认',
    clarify: '待确认修复位置',
    verified: '已验证', ready: '已生成', failed: '失败',
    ok: '复用', boundary: '待确认', pending: '待执行',
  })[s] || s || ''
}
function tagType(s) {
  if (['ok', 'verified', 'ready'].includes(s)) return 'success'
  if (s === 'failed') return 'danger'
  if (['boundary', 'awaiting_confirm', 'clarify'].includes(s)) return 'warning'
  return 'info'
}
function stepClass(s) {
  return { ok: s === 'ok', bad: s === 'failed', warn: s === 'boundary' }
}

/** 清空页面对话：同时清空提交给 AI 的上下文，之后对话不带任何历史 */
async function clearConversation() {
  if (running.value) return ElMessage.warning('当前任务进行中，结束后再清空对话')
  // 尚无会话时只清本地对话，不走「新建对话」的重置，保留输入框与用例名
  if (!sessionId.value) { events.value = []; baseEvents.value = []; return ElMessage.success('对话已清空') }
  const res = await clearChat(sessionId.value)
  if (res.code !== 0) return ElMessage.error(res.message)
  events.value = []
  baseEvents.value = []
  // failure_shot 由 error 派生：清空 error 后一并清空，否则仍会显示「上次失败时的页面截图」
  session.value = { ...session.value, chat: [], events: [], error: '', failure_shot: '' }
  ElMessage.success('对话与上下文已清空')
}

/** 新建对话：清空当前会话与对话记录（工作台不展示历史会话列表） */
function resetConversation() {
  if (running.value) return ElMessage.warning('当前任务进行中，结束后再新建对话')
  sessionId.value = 0
  session.value = null
  events.value = []
  input.value = ''
  caseName.value = ''
  lookup.value = null
  jobId.value = ''
  precheck.value = { running: false, state: '', text: '' }
  clearHint()
}

async function selectSession(id, keepEvents = false, resume = true) {
  sessionId.value = id
  if (!keepEvents) events.value = []
  const res = await fetchSession(id)
  if (res.code !== 0) return ElMessage.error(res.message)
  session.value = res.data
  if (res.data.case_id) caseName.value = res.data.case_name || res.data.name || ''
  if (!keepEvents && !events.value.length && res.data.events && res.data.events.length) {
    events.value = res.data.events
  }
  if (res.data.failure_shot) loadShots([{ type: 'shot', path: res.data.failure_shot }])
  if (res.data.project) form.value.project = res.data.project
  // 仅页面初次进入时按会话记录恢复轮询；轮询结束后的刷新不恢复，否则会话状态未及时落库时会反复重启轮询
  if (resume && res.data.job_id && res.data.status === 'exploring' && !running.value) {
    startPolling(res.data.job_id)
  }
}

async function submit() {
  if ((!input.value.trim() && !hintImages.value.length) || running.value) return
  // 先把本次输入取出来：后续 selectSession 等分支会替换会话状态，不能依赖之后再读输入框
  const pendingText = input.value.trim()
  const pendingImages = hintImages.value.map((h) => h.url)
  if (!session.value) {
    // 新对话：用例名称必填，按「模块--页面--操作」三段
    const name = caseName.value.trim()
    if (!NAME_RE.test(name)) {
      return ElMessage.warning('先填写用例名称，格式：模块--页面--操作')
    }
    if (!form.value.project) return ElMessage.warning('先选择项目')
    // 按名称判断：正式用例 → 修复；临时探索会话 → 续探（复用已成功步骤）；否则 → 新探索
    if (!lookup.value || lookup.value.name !== name) await checkName()
    const lk = lookup.value
    if (lk && lk.case) {
      const res = await createSession({ project: form.value.project, name, case_id: lk.case.id })
      if (res.code !== 0) return ElMessage.error(res.message)
      sessionId.value = res.data.id
      session.value = res.data
    } else if (lk && lk.session && lk.session.step_count > 0) {
      // 打开之前探索过的临时会话，已成功的步骤直接回显，不从头探索
      await selectSession(lk.session.id, false, false)
      if (!session.value) return
      ElMessage.success(`已载入之前的探索进度（${lk.session.step_count} 步），继续往下探索`)
    } else {
      const res = await createSession({ project: form.value.project, name })
      if (res.code !== 0) return ElMessage.error(res.message)
      sessionId.value = res.data.id
      session.value = res.data
    }
  }
  const text = pendingText
  input.value = ''
  // 「确认」有两种含义：放行写入边界；或确认 AI 提出的修复位置（会话处于 clarify）
  const isClarify = session.value && session.value.status === 'clarify'
  if (text === '确认' && !isClarify) {
    const res = await confirmWrite(sessionId.value, { reply: '确认' })
    if (res.code !== 0) ElMessage.error(res.message)
    else ElMessage.success('已放行写入边界')
    return
  }
  // 不清空历史事件：对话与已成功步骤要保留，下面按失败步骤续探
  const images = pendingImages
  if (isRepair.value) {
    const res = await repairSession(sessionId.value, {
      case_id: session.value.case_id,
      supplement: text,
      ...(images.length ? { images } : {}),
    })
    if (res.code !== 0) return ElMessage.error(res.message)
    clearHint()
    startPolling(res.data.job_id)
    return
  }
  // 已有拆解结果的会话：从失败步骤（或第一个未完成步骤）继续，按补充说明探索，不重新拆解描述
  const resumeStep = failedStep.value
    || (session.value && session.value.case_name
      ? steps.value.find((s) => s.status === 'pending' || s.status === 'failed')
      : null)
  const body = resumeStep ? { supplement: text, seq: resumeStep.seq } : { description: text }
  if (images.length) body.images = images
  const res = await exploreSession(sessionId.value, body)
  if (res.code !== 0) return ElMessage.error(res.message)
  clearHint()
  startPolling(res.data.job_id)
}

async function retryFailed() {
  if (!failedStep.value) return
  const images = hintImages.value.map((h) => h.url)
  if (isRepair.value) {
    const r = await repairSession(sessionId.value, {
      case_id: session.value.case_id,
      supplement: input.value.trim() || '按当前页面重新识别',
      ...(images.length ? { images } : {}),
    })
    if (r.code !== 0) return ElMessage.error(r.message)
    input.value = ''
    clearHint()
    startPolling(r.data.job_id)
    return
  }
  const res = await exploreSession(sessionId.value, {
    supplement: input.value.trim() || '按当前页面重新识别',
    seq: failedStep.value.seq,
    ...(images.length ? { images } : {}),
  })
  if (res.code !== 0) return ElMessage.error(res.message)
  input.value = ''
  clearHint()
  startPolling(res.data.job_id)
}

async function doVerify() {
  const res = await verifySession(sessionId.value)
  if (res.code !== 0) return ElMessage.error(res.message)
  startPolling(res.data.job_id)
}

async function doGenerate() {
  const res = await generateCase(sessionId.value)
  if (res.code !== 0) return ElMessage.error(res.message)
  ElMessage.success('已生成用例，可在用例库查看')
  await selectSession(sessionId.value)
}

function startPolling(id) {
  // 记录本次任务开始前的对话，轮询时与新任务事件合并，历史消息不清空
  baseEvents.value = events.value.slice()
  jobId.value = id
  running.value = true
  stickBottom.value = true
  startElapsed()
  if (timer) clearInterval(timer)
  timer = setInterval(poll, 800)
  poll()
}

function finishPolling() {
  running.value = false
  stopElapsed()
  if (timer) clearInterval(timer)
  timer = null
}

async function poll() {
  if (!jobId.value || polling) return
  polling = true
  try {
    const res = await fetchJob(jobId.value)
    if (res.code !== 0) {
      finishPolling()
      // 任务不存在通常是后端重启导致内存任务丢失：回退到会话里保存的事件，进度不丢
      const s = await fetchSession(sessionId.value)
      if (s.code === 0) {
        session.value = s.data
        if (s.data.events && s.data.events.length) events.value = s.data.events
      }
      ElMessage.warning('任务已中断（服务可能已重启），已显示最近一次进度')
      return
    }
    // 心跳等重复提示合并，避免刷屏把对话区撑长
    const raw = res.data.events || []
    const merged = []
    for (const e of raw) {
      const last = merged[merged.length - 1]
      if (last && e.type === 'stage' && last.type === 'stage' && last.text === e.text) continue
      merged.push(e)
    }
    // 新任务事件接在本次任务开始前的对话之后，历史消息与已成功步骤不被清掉
    events.value = [...baseEvents.value, ...merged]
    const shotTasks = []
    for (const e of [...baseEvents.value, ...merged]) {
      if (e.type === 'shot' && e.path) shotTasks.push({ type: 'shot', path: e.path })
      if (e.type === 'user') {
        for (const p of (e.images || (e.image ? [e.image] : []))) shotTasks.push({ type: 'shot', path: p })
      }
    }
    loadShots(shotTasks)
    await nextTick()
    if (chatRef.value && stickBottom.value) chatRef.value.scrollTop = chatRef.value.scrollHeight
    if (res.data.status !== 'running') {
      finishPolling()
      // 保留事件与步骤：任务结束时清空会导致「有截图后步骤消失」；也不再恢复轮询，避免任务状态未落库时反复重启
      await selectSession(sessionId.value, true, false)
    }
  } catch (e) {
    finishPolling()
  } finally {
    polling = false
  }
}

function fitHeight() {
  const el = rootRef.value
  if (!el) return
  // 窄屏是单列自然滚动，不限制高度
  if (window.innerWidth <= 900) {
    el.style.height = ''
    return
  }
  // 用「在滚动容器内的偏移」计算，与页面滚动位置无关；否则页面一滚动高度就会算大
  const scroller = el.closest('.admin-main') || document.documentElement
  const scrollerRect = scroller.getBoundingClientRect()
  const offset = el.getBoundingClientRect().top - scrollerRect.top + scroller.scrollTop
  const avail = scroller.clientHeight - offset - 16
  el.style.height = `${Math.max(420, avail)}px`
}

onMounted(async () => {
  fitHeight()
  // 布局（菜单、页头）可能稍后才稳定，多测几次
  requestAnimationFrame(fitHeight)
  setTimeout(fitHeight, 300)
  window.addEventListener('resize', fitHeight)
  const res = await fetchProjects()
  if (res.code === 0 && res.data && res.data.length) {
    projects.value = res.data
    form.value.project = res.data[0].name
  }
  // 从用例库跳转过来：带会话与任务，直接进入修复流程
  const sid = Number(route.query.session || 0)
  if (sid) {
    await selectSession(sid)
    const jid = String(route.query.job || '')
    if (jid) startPolling(jid)
    // 用完即清掉地址栏参数：否则下次从菜单进入工作台，又会按旧参数把用例名和会话带出来
    const q = { ...route.query }
    delete q.session
    delete q.job
    router.replace({ path: route.path, query: q })
  }
})
onUnmounted(() => {
  if (timer) clearInterval(timer)
  window.removeEventListener('resize', fitHeight)
  stopElapsed()
})
</script>

<style scoped>
.patrol-workbench {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 230px;
  grid-template-rows: minmax(0, 1fr);
  min-height: 420px;
  border: 1px solid var(--el-border-color-light, #e4e7ed);
  border-radius: 8px;
  overflow: hidden;
  background: var(--el-bg-color, #fff);
}
.col-main { display: flex; flex-direction: column; min-width: 0; min-height: 0; overflow: hidden; }
.col-output { border-left: 1px solid var(--el-border-color-light, #e4e7ed); display: flex; flex-direction: column; gap: 12px; padding-bottom: 12px; min-width: 0; min-height: 0; overflow-y: auto; }
.col-head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 8px 12px; font-size: 12px; color: #909399;
  border-bottom: 1px solid var(--el-border-color-light, #e4e7ed);
}
.session-list { overflow-y: auto; flex: 1; padding: 6px 0; }
.session-item { padding: 8px 12px; cursor: pointer; border-left: 2px solid transparent; }
.session-item.active { border-left-color: var(--el-color-primary); background: var(--el-color-primary-light-9); }
.s-name { font-size: 13px; color: var(--el-text-color-primary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.s-meta { font-size: 11px; color: #a8abb2; margin-top: 2px; }

.preconditions {
  flex: none;
  display: flex; gap: 8px; align-items: center; flex-wrap: wrap;
  padding: 8px 12px; border-bottom: 1px solid var(--el-border-color-light, #e4e7ed);
  background: var(--el-fill-color-lighter, #fafafa);
}
.pc-label { font-size: 12px; color: var(--el-text-color-secondary); }
.new-btn { margin-left: auto; }
.case-banner { align-self: stretch; font-size: 12px; color: #606266; background: var(--el-fill-color-lighter, #fafafa); border: 1px solid var(--el-border-color-lighter, #ebeef5); border-radius: 6px; padding: 6px 10px; }
.case-banner b { color: var(--el-text-color-primary); }
.chat { flex: 1; overflow-y: auto; padding: 12px; display: flex; flex-direction: column; gap: 8px; min-height: 0; }
.chat-empty { color: #909399; font-size: 13px; line-height: 1.7; }
.chat-empty .hint { color: #b1b3b8; font-size: 12px; }
.msg { max-width: 92%; font-size: 13px; line-height: 1.65; padding: 8px 12px; border-radius: 8px; }
.msg.user { align-self: flex-end; background: var(--el-color-primary); color: #fff; }
.msg.ai { align-self: flex-start; background: var(--el-fill-color-light, #f5f7fa); color: var(--el-text-color-regular); }
/* 右侧：模式标记 + 可收起步骤 */
.mode-row { display: flex; align-items: center; gap: 8px; padding: 0 12px; }
.mode-case { font-size: 11px; color: #a8abb2; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.steps-panel { margin: 0 12px; border: 1px solid var(--el-border-color-light, #e4e7ed); border-radius: 6px; overflow: hidden; }
.steps-toggle {
  display: flex; justify-content: space-between; align-items: center; cursor: pointer;
  padding: 7px 10px; font-size: 12px; color: var(--el-text-color-regular); background: var(--el-fill-color-lighter, #fafafa);
}
.steps-toggle:hover { background: var(--el-fill-color-light, #f5f7fa); }
.steps-caret { font-size: 11px; color: #a8abb2; }
.steps-body { max-height: 320px; overflow-y: auto; }
.step-line { display: grid; grid-template-columns: 20px minmax(0, 1fr) auto; gap: 6px; align-items: center; padding: 5px 8px; font-size: 12px; border-top: 1px solid var(--el-border-color-lighter, #ebeef5); }
.step-line.ok { background: #f0f9eb; }
.step-line.bad { background: #fef0f0; }
.step-line.warn { background: #fdf6ec; }
.step-n { font-family: monospace; font-size: 11px; color: #a8abb2; }
.step-t { color: var(--el-text-color-primary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.retry-row {
  display: flex; align-items: center; gap: 8px; justify-content: space-between;
  padding: 6px 8px; font-size: 12px; color: #b88230;
  background: #fdf6ec; border-top: 1px dashed #f3d19e;
}
.composer { flex: none; padding: 10px 12px; border-top: 1px solid var(--el-border-color-light, #e4e7ed); }
.composer-box {
  border: 1px solid var(--el-border-color, #dcdfe6); border-radius: 8px;
  padding: 8px 10px 6px; display: flex; flex-direction: column; gap: 8px;
  transition: border-color .2s, box-shadow .2s;
}
.composer-box:focus-within { border-color: var(--el-color-primary); box-shadow: 0 0 0 1px var(--el-color-primary-light-5); }
.composer-input :deep(.el-textarea__inner) {
  border: none; box-shadow: none; padding: 0; background: transparent; resize: none;
  font-size: 13px; line-height: 1.6;
}
.attach-list { display: flex; flex-wrap: wrap; gap: 12px 8px; }
.attach-card { position: relative; width: 64px; }
.attach-card img { width: 64px; height: 64px; object-fit: cover; border-radius: 6px; border: 1px solid var(--el-border-color-light, #e4e7ed); display: block; }
.attach-name { display: block; font-size: 11px; color: #909399; margin-top: 4px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.attach-remove {
  position: absolute; top: -6px; right: -6px; width: 18px; height: 18px; border-radius: 50%;
  border: none; background: rgba(0, 0, 0, .55); color: #fff; cursor: pointer; line-height: 1; font-size: 12px;
}
.composer-bottom { display: flex; align-items: center; justify-content: flex-end; gap: 10px; }
.composer-tip { margin-right: auto; font-size: 11px; color: #b1b3b8; }
.shot-msg { max-width: 100%; }
.user-text { white-space: pre-wrap; word-break: break-word; }
.user-imgs { display: flex; flex-wrap: wrap; gap: 6px; }
.user-img { display: block; width: 220px; height: 140px; object-fit: cover; border-radius: 6px; margin-top: 6px; }
.shot-title { font-size: 12px; color: #909399; margin-bottom: 6px; }
.shot-img { width: 220px; height: 140px; border: 1px solid var(--el-border-color-lighter, #ebeef5); border-radius: 6px; cursor: zoom-in; }
.shot-loading { font-size: 12px; color: #a8abb2; }

.progress { padding: 0 12px; }
.segs { display: flex; gap: 3px; margin-bottom: 6px; }
.segs i { flex: 1; height: 5px; border-radius: 2px; background: #e4e7ed; }
.segs i.ok { background: #67c23a; }
.segs i.bad { background: #f56c6c; }
.progress-text { display: flex; justify-content: space-between; font-size: 11px; color: #a8abb2; font-family: monospace; }
.out-item { margin: 0 12px; padding: 10px; border: 1px solid var(--el-border-color-light, #e4e7ed); border-radius: 6px; display: flex; flex-direction: column; gap: 6px; }
.out-title { font-size: 12.5px; font-weight: 600; color: var(--el-text-color-primary); }
.out-meta { font-size: 11px; color: #a8abb2; line-height: 1.5; }
.error-box { margin: 0 12px; padding: 8px; font-size: 11.5px; color: #f56c6c; background: #fef0f0; border-radius: 6px; word-break: break-all; }

@media (max-width: 900px) {
  .patrol-workbench { grid-template-columns: minmax(0, 1fr); height: auto; }
  .col-output { border-left: 0; border-top: 1px solid var(--el-border-color-light, #e4e7ed); padding-top: 12px; }
  .chat { min-height: 360px; }
}
</style>
