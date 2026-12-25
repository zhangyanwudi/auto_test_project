<template>
  <div class="patrol-page">
    <el-card shadow="never">
      <template #header>
        <header class="card-head">
          <span class="card-title">巡检用例库</span>
          <el-radio-group v-model="tab" size="small">
            <el-radio-button label="cases">用例</el-radio-button>
            <el-radio-button label="suites">测试套</el-radio-button>
          </el-radio-group>
        </header>
      </template>

      <div class="list-toolbar">
        <el-select v-model="moduleFilter" clearable placeholder="全部模块" style="width: 160px">
          <el-option label="全部模块" value="" />
          <el-option
            v-for="m in modules"
            :key="m.name"
            :label="`${m.name}（${m.count}）`"
            :value="m.name"
          />
        </el-select>
        <el-select v-model="runMode" style="width: 130px">
          <el-option label="无痕执行" value="headless" />
          <el-option label="有界面执行" value="headed" />
        </el-select>
        <el-input v-model="keyword" clearable placeholder="按名称筛选" style="width: 220px" />
        <el-button type="primary" @click="onCreate">新建测试套</el-button>
        <el-button @click="onEditCache">编辑共享缓存</el-button>
        <span v-if="failedCases.length && tab === 'cases'" class="warn-tip">
          有 {{ failedCases.length }} 个用例执行失败，可在详情里重新探索修复
        </span>
      </div>

      <!-- 用例库 -->
      <el-table
        v-if="tab === 'cases'"
        :data="filteredCases"
        border
        stripe
        :fit="false"
        style="width: 100%"
        @row-click="openDetail"
      >
        <template #empty>
          <el-empty description="无用例，先在探索工作台生成" :image-size="56" />
        </template>
        <el-table-column prop="name" label="用例名称" width="520" show-overflow-tooltip>
          <template #default="{ row }">
            <span>{{ row.name }}</span>
            <el-tag v-if="row.requires_confirmation" size="small" type="warning" effect="plain" style="margin-left: 8px">
              执行前确认
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="类型" width="80">
          <template #default="{ row }">
            <el-tag size="small" :type="row.type === 'temp' ? 'info' : 'success'" effect="plain">
              {{ row.type === 'temp' ? '临时' : '正式' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="module" label="模块" width="120" show-overflow-tooltip />
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="statusTag(row)">{{ statusText(row) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="最近执行" width="170">
          <template #default="{ row }">{{ row.last_run_at || '-' }}</template>
        </el-table-column>
        <el-table-column label="结果" width="150">
          <template #default="{ row }">
            <span v-if="row.last_status === 'never'" class="empty-tip">未执行</span>
            <span v-else>
              {{ row.last_status === 'passed' ? '成功' : '失败' }}
              <template v-if="row.last_duration_ms"> · {{ (row.last_duration_ms / 1000).toFixed(1) }} 秒</template>
            </span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="270" fixed="right">
          <template #default="{ row }">
            <el-button type="info" size="small" @click.stop="openDetail(row)">详情</el-button>
            <el-button v-if="row.editable" type="primary" size="small" @click.stop="onEditExpectedJson(row)">编辑数据</el-button>
            <el-button
              v-if="row.last_status === 'failed' && row.runner !== 'module'"
              type="warning" size="small" @click.stop="onRepair(row)"
            >修复</el-button>
            <el-button type="success" size="small" @click.stop="onRun(row)">执行</el-button>
          </template>
        </el-table-column>
      </el-table>

    <!-- 测试套 -->
    <div v-else class="body">
      <aside class="modules">
        <div
          v-for="s in suites"
          :key="s.id"
          class="module-item"
          :class="{ active: activeSuite && activeSuite.id === s.id }"
          @click="selectSuite(s.id)"
        >{{ s.name }} <span>{{ s.case_count }}</span></div>
        <el-empty v-if="!suites.length" description="暂无测试套" :image-size="50" />
      </aside>

      <section class="list">
        <div v-if="activeSuite" class="suite-editor">
          <div class="suite-head">
            <span class="suite-name">{{ activeSuite.name }}</span>
            <el-button link size="small" @click="onRenameSuite">修改名称</el-button>
            <el-button link size="small" type="danger" @click="onDeleteSuite">删除测试套</el-button>
            <el-switch
              v-model="activeSuite.stop_on_fail"
              size="small"
              active-text="失败即停"
              @change="saveSuite"
            />
            <el-button size="small" type="success" @click="onRunSuite">按顺序执行</el-button>
          </div>
          <div class="suite-hint">在右侧用例库里点「加入」把用例编进当前套，顺序按加入先后排列。</div>
          <div v-for="(it, i) in activeSuite.items" :key="it.case_id" class="suite-item">
            <span class="ord">{{ i + 1 }}</span>
            <span class="nm">{{ it.name }}</span>
            <el-tag size="small" :type="it.last_status === 'passed' ? 'success' : it.last_status === 'failed' ? 'danger' : 'info'">
              {{ it.last_status }}
            </el-tag>
            <el-button link size="small" @click="moveItem(i, -1)">↑</el-button>
            <el-button link size="small" @click="moveItem(i, 1)">↓</el-button>
            <el-button link size="small" type="danger" @click="removeItem(i)">移除</el-button>
          </div>
          <el-empty v-if="!activeSuite.items.length" description="套里还没有用例" :image-size="50" />
        </div>
        <div v-else class="empty-tip">选择或新建一个测试套</div>
      </section>

      <aside class="detail">
        <div class="d-title">加入用例</div>
        <el-input v-model="keyword" size="small" placeholder="筛选" />
        <div class="add-list">
          <div v-for="c in filteredCases" :key="c.id" class="add-row">
            <span class="nm">{{ c.name }}</span>
            <el-button link size="small" type="primary" @click="addToSuite(c)">加入</el-button>
          </div>
        </div>
      </aside>
    </div>

    <!-- 直接编辑 case 脚本关联的示例数据 JSON -->
    <el-dialog v-model="jsonEditorVisible" :title="`编辑用例数据：${jsonEditorTitle}`" width="760px" destroy-on-close>
      <div class="json-editor-tip">这里只能修改页面录入数据（operation.data）；操作步骤、定位方式和校验规则由用例维护，不支持在这里编辑。</div>
      <el-input
        v-model="jsonEditorText"
        type="textarea"
        :rows="22"
        spellcheck="false"
        class="json-editor"
        placeholder="请输入合法的数据 JSON 对象"
      />
      <template #footer>
        <el-button @click="jsonEditorVisible = false">取消</el-button>
        <el-button type="primary" :loading="jsonSaving" @click="onSaveExpectedJson">保存</el-button>
      </template>
    </el-dialog>

    <!-- 共享缓存编辑：只编辑 kol_sys.json 原文，不通过用例 data 间接修改 -->
    <el-dialog v-model="cacheEditorVisible" title="编辑共享缓存：kol_sys.json" width="760px" destroy-on-close>
      <div class="json-editor-tip">此文件供多个用例共享。请只修改缓存值并保留合法 JSON 格式；保存后立即影响后续用例。</div>
      <el-input
        v-model="cacheEditorText"
        type="textarea"
        :rows="22"
        spellcheck="false"
        class="json-editor"
        placeholder="请输入合法的 JSON 对象"
      />
      <template #footer>
        <el-button @click="cacheEditorVisible = false">取消</el-button>
        <el-button type="primary" :loading="cacheSaving" @click="onSaveCache">保存缓存</el-button>
      </template>
    </el-dialog>

    <!-- 任务进度 -->
    <el-dialog v-model="jobVisible" :title="jobTitle" width="520px" @closed="stopPolling">
      <div class="job-steps">
        <div v-for="(e, i) in jobEvents" :key="i" class="job-line" :class="e.status">
          <span class="j-seq">{{ e.seq || '' }}</span>
          <span class="j-text">{{ e.text }}</span>
          <span class="j-detail">{{ e.detail }}</span>
        </div>
        <el-empty v-if="!jobEvents.length" description="执行中…" :image-size="50" />
      </div>
    </el-dialog>

    <!-- 用例详情 -->
    <el-drawer v-model="drawerVisible" :title="detailCase ? detailCase.name : '用例详情'" size="640px">
      <template v-if="detailCase">
        <el-descriptions :column="2" size="small" border>
          <el-descriptions-item label="ID">{{ detailCase.id }}</el-descriptions-item>
          <el-descriptions-item label="模块">{{ detailCase.module }}</el-descriptions-item>
          <el-descriptions-item label="步骤数">{{ detailCase.step_count }}</el-descriptions-item>
          <el-descriptions-item label="plan 版本">v{{ detailCase.plan_version }}</el-descriptions-item>
          <el-descriptions-item label="执行器">
            {{ detailCase.runner === 'module' ? '模块 JSON' : '预期 JSON' }}
          </el-descriptions-item>
          <el-descriptions-item label="最近结果">
            <el-tag size="small" :type="statusTag(detailCase)">{{ statusText(detailCase) }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="耗时">
            {{ detailCase.last_duration_ms ? (detailCase.last_duration_ms / 1000).toFixed(1) + ' 秒' : '-' }}
          </el-descriptions-item>
        </el-descriptions>

        <div class="d-sub">执行步骤（最近一次）</div>
        <div v-if="latestSteps.length" class="step-list">
          <div v-for="(s, i) in latestSteps" :key="i" class="step-row" :class="{ bad: s.status === 'failed' }">
            <span class="s-seq">{{ s.seq || i + 1 }}</span>
            <div class="s-main">
              <div class="s-text">{{ s.text }}</div>
              <div v-if="s.detail" class="s-detail">{{ s.detail }}</div>
            </div>
            <el-tag size="small" :type="s.status === 'failed' ? 'danger' : 'success'">
              {{ s.status === 'failed' ? '失败' : '成功' }}
            </el-tag>
          </div>
        </div>
        <div v-else class="empty-tip">暂无执行记录，点击表格里的「执行」</div>

        <template v-if="latestScreenshot">
          <div class="d-sub">失败现场截图</div>
          <el-image
            :src="latestScreenshot"
            :preview-src-list="[latestScreenshot]"
            fit="contain"
            class="fail-shot"
          />
        </template>

      </template>
    </el-drawer>
    </el-card>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { requestWithToken } from '../../common/request.js'
import {
  fetchCases, fetchCaseExpectedJson, saveCaseExpectedJson, runCase, fetchCaseRuns, createSession,
  fetchCache, saveCache,
  fetchSuites, createSuite, fetchSuite, updateSuite, deleteSuite, runSuite, fetchJob,
} from '../../api/patrol/index.js'

const tab = ref('cases')
const cases = ref([])
const suites = ref([])
const keyword = ref('')
const moduleFilter = ref('')
const jsonEditorVisible = ref(false)
const jsonEditorText = ref('')
const jsonEditorCase = ref(null)
const jsonEditorTitle = ref('')
const jsonSaving = ref(false)
const cacheEditorVisible = ref(false)
const cacheEditorText = ref('')
const cacheSaving = ref(false)
const activeSuite = ref(null)
// 执行方式：headless 无界面（默认）/ headed 有界面，便于人工验收脚本
const runMode = ref('headless')

// 用例详情
const drawerVisible = ref(false)
const detailCase = ref(null)
const detailRuns = ref([])
const latestSteps = computed(() => (detailRuns.value[0] && detailRuns.value[0].steps) || [])
// 截图接口需要 token，不能用 <img src> 直接加载：带 token 取回后转 blob URL
const shotUrl = ref('')
const latestScreenshot = computed(() => shotUrl.value)

async function loadShot(url) {
  if (shotUrl.value) URL.revokeObjectURL(shotUrl.value)
  shotUrl.value = ''
  if (!url) return
  try {
    const res = await requestWithToken(url)
    if (!res.ok) return
    shotUrl.value = URL.createObjectURL(await res.blob())
  } catch (e) {
    shotUrl.value = ''
  }
}

const jobVisible = ref(false)
const jobTitle = ref('执行中')
const jobEvents = ref([])
const jobId = ref('')
let timer = null

const modules = computed(() => {
  const map = {}
  for (const c of cases.value) {
    map[c.module] = (map[c.module] || 0) + 1
  }
  return Object.entries(map).map(([name, count]) => ({ name, count }))
})
const failedCases = computed(() => cases.value.filter((c) => c.last_status === 'failed'))
const filteredCases = computed(() =>
  cases.value.filter((c) =>
    (!moduleFilter.value || c.module === moduleFilter.value) &&
    (!keyword.value || c.name.includes(keyword.value))
  )
)

function statusText(c) {
  if (c.last_status === 'passed') return '通过'
  if (c.last_status === 'failed') return '失败'
  if (c.last_status === 'never') return '待执行'
  return c.last_status
}
function statusTag(c) {
  if (c.last_status === 'passed') return 'success'
  if (c.last_status === 'failed') return 'danger'
  return 'info'
}

async function loadCases() {
  const res = await fetchCases()
  if (res.code === 0) cases.value = res.data || []
}
async function loadSuites() {
  const res = await fetchSuites()
  if (res.code === 0) suites.value = res.data || []
}

async function onEditCache() {
  const res = await fetchCache()
  if (res.code !== 0) return ElMessage.error(res.message || '读取共享缓存失败')
  cacheEditorText.value = JSON.stringify(res.data.content || {}, null, 2)
  cacheEditorVisible.value = true
}

async function onSaveCache() {
  cacheSaving.value = true
  try {
    const res = await saveCache(cacheEditorText.value)
    if (res.code !== 0) return ElMessage.error(res.message || '保存共享缓存失败')
    ElMessage.success('共享缓存已保存，后续用例将读取新内容')
    cacheEditorVisible.value = false
  } finally {
    cacheSaving.value = false
  }
}

async function onEditExpectedJson(c) {
  const res = await fetchCaseExpectedJson(c.id)
  if (res.code !== 0) return ElMessage.error(res.message || '读取预期 JSON 失败')
  jsonEditorCase.value = c
  jsonEditorTitle.value = `${c.name}（${res.data.file_name}）`
  jsonEditorText.value = JSON.stringify(res.data.data, null, 2)
  jsonEditorVisible.value = true
}

async function onSaveExpectedJson() {
  if (!jsonEditorCase.value) return
  jsonSaving.value = true
  try {
    const res = await saveCaseExpectedJson(jsonEditorCase.value.id, jsonEditorText.value)
    if (res.code !== 0) return ElMessage.error(res.message || '保存失败')
    ElMessage.success('用例数据已保存，后续执行将使用新数据')
    jsonEditorVisible.value = false
  } finally {
    jsonSaving.value = false
  }
}

async function onRun(c) {
  let confirmEffects = false
  if (c.requires_confirmation) {
    try {
      await ElMessageBox.confirm(
        c.confirmation_message || '此用例会产生真实业务变更，请确认当前环境及目标数据后再执行。',
        `确认执行：${c.name}`,
        { type: 'warning', confirmButtonText: '确认并执行', cancelButtonText: '取消' },
      )
      confirmEffects = true
    } catch (_) {
      return
    }
  }
  const res = await runCase(c.id, runMode.value === 'headed', confirmEffects)
  if (res.code !== 0) return ElMessage.error(res.message)
  jobTitle.value = `执行：${c.name}`
  openJob(res.data.job_id)
}

async function openDetail(row) {
  detailCase.value = row
  detailRuns.value = []
  drawerVisible.value = true
  const runsRes = await fetchCaseRuns(row.id)
  if (runsRes.code === 0) detailRuns.value = runsRes.data || []
  await loadShot((detailRuns.value[0] && detailRuns.value[0].screenshot_url) || '')
}

async function onRepair(c) {
  // 只建修复会话并带入用例，不立刻探索；用户在工作台描述问题后再开始修复
  const s = await createSession({ project: '', case_id: c.id })
  if (s.code !== 0) return ElMessage.error(s.message)
  window.location.href = `/home?menu=patrol_workbench&session=${s.data.id}`
}

function suggestedSuiteName() {
  const base = '达人合作'
  const names = new Set(suites.value.map((suite) => suite.name))
  if (!names.has(base)) return base
  let suffix = 2
  while (names.has(`${base} ${suffix}`)) suffix += 1
  return `${base} ${suffix}`
}

async function onCreate() {
  try {
    const { value } = await ElMessageBox.prompt('测试套名称（命令行执行时使用此名称）', '新建测试套', {
      inputValue: suggestedSuiteName(),
      placeholder: '例如：达人合作',
    })
    const res = await createSuite({ name: value, module: moduleFilter.value })
    if (res.code !== 0) return ElMessage.error(res.message)
    tab.value = 'suites'
    await loadSuites()
    await selectSuite(res.data.id)
  } catch (e) {
    /* 取消 */
  }
}

async function selectSuite(id) {
  const res = await fetchSuite(id)
  if (res.code === 0) activeSuite.value = res.data
}

async function onRenameSuite() {
  if (!activeSuite.value) return
  try {
    const { value } = await ElMessageBox.prompt(
      '改名不会影响按测试套 ID 关联的定时任务；若有脚本通过名称调用，请同步更新脚本中的名称。',
      '修改测试套名称',
      { inputValue: activeSuite.value.name, inputValidator: (value) => !!value.trim() || '名称不能为空' },
    )
    const res = await updateSuite(activeSuite.value.id, { name: value.trim() })
    if (res.code !== 0) return ElMessage.error(res.message || '修改名称失败')
    ElMessage.success('测试套名称已修改')
    await loadSuites()
    await selectSuite(activeSuite.value.id)
  } catch (_) {
    // 用户取消
  }
}

async function onDeleteSuite() {
  if (!activeSuite.value) return
  const suite = activeSuite.value
  try {
    await ElMessageBox.confirm(
      `确定删除测试套「${suite.name}」吗？若该测试套已被定时任务引用，系统将禁止删除并提示关联任务。`,
      '删除测试套',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
    const res = await deleteSuite(suite.id)
    if (res.code !== 0) return ElMessage.error(res.message || '删除失败')
    ElMessage.success('测试套已删除')
    activeSuite.value = null
    await loadSuites()
  } catch (_) {
    // 用户取消或请求异常
  }
}

async function saveSuite() {
  if (!activeSuite.value) return
  await updateSuite(activeSuite.value.id, {
    stop_on_fail: activeSuite.value.stop_on_fail,
    case_ids: activeSuite.value.items.map((i) => i.case_id),
  })
}

async function addToSuite(c) {
  if (!activeSuite.value) return ElMessage.warning('先选择或新建一个测试套')
  if (activeSuite.value.items.some((i) => i.case_id === c.id)) return ElMessage.info('已在该套中')
  activeSuite.value.items.push({ case_id: c.id, name: c.name, last_status: c.last_status })
  await saveSuite()
}

function removeItem(i) {
  activeSuite.value.items.splice(i, 1)
  saveSuite()
}
function moveItem(i, delta) {
  const items = activeSuite.value.items
  const j = i + delta
  if (j < 0 || j >= items.length) return
  ;[items[i], items[j]] = [items[j], items[i]]
  saveSuite()
}

async function onRunSuite() {
  if (!activeSuite.value) return
  const protectedCases = (activeSuite.value.items || [])
    .map((item) => cases.value.find((c) => c.id === item.case_id))
    .filter((c) => c && c.requires_confirmation)
  let confirmEffects = false
  if (protectedCases.length) {
    const names = protectedCases.map((c) => c.name).join('、')
    try {
      await ElMessageBox.confirm(
        `该测试套包含会产生真实业务变更的用例：${names}。请确认当前环境与目标数据后再执行。`,
        `确认执行测试套：${activeSuite.value.name}`,
        { type: 'warning', confirmButtonText: '确认并执行', cancelButtonText: '取消' },
      )
      confirmEffects = true
    } catch (_) {
      return
    }
  }
  const res = await runSuite(activeSuite.value.id, runMode.value === 'headed', confirmEffects)
  if (res.code !== 0) return ElMessage.error(res.message)
  jobTitle.value = `执行测试套：${activeSuite.value.name}`
  openJob(res.data.job_id)
}

function openJob(id) {
  jobId.value = id
  jobEvents.value = []
  jobVisible.value = true
  if (timer) clearInterval(timer)
  timer = setInterval(pollJob, 800)
  pollJob()
}

async function pollJob() {
  const res = await fetchJob(jobId.value)
  if (res.code !== 0) return stopPolling()
  jobEvents.value = res.data.events || []
  if (res.data.status !== 'running') {
    stopPolling()
    await loadCases()
    if (activeSuite.value) await selectSuite(activeSuite.value.id)
    // 详情抽屉打开时同步刷新：用例状态与最近一次执行步骤
    if (detailCase.value) {
      const fresh = cases.value.find((c) => c.id === detailCase.value.id)
      if (fresh) detailCase.value = fresh
      const r = await fetchCaseRuns(detailCase.value.id)
      if (r.code === 0) detailRuns.value = r.data || []
    }
    if (res.data.status === 'failed') ElMessage.error(res.data.error || '执行失败')
  }
}

function stopPolling() {
  if (timer) clearInterval(timer)
  timer = null
}

onMounted(async () => {
  await loadCases()
  await loadSuites()
})
onUnmounted(stopPolling)
</script>

<style scoped>
.patrol-page { width: 100%; }
.card-head { display: flex; align-items: center; justify-content: space-between; }
.card-title { font-weight: 600; font-size: 15px; }
.list-toolbar {
  display: flex; gap: 10px; align-items: center; flex-wrap: wrap;
  margin-bottom: 12px;
}
.body {
  display: grid; grid-template-columns: 170px minmax(0, 1fr) 260px;
  min-height: 460px; border: 1px solid var(--el-border-color-lighter, #ebeef5); border-radius: 4px;
  overflow: hidden;
}
.modules { border-right: 1px solid var(--el-border-color-light, #e4e7ed); overflow-y: auto; padding: 6px 0; }
.module-item {
  display: flex; justify-content: space-between; padding: 7px 12px;
  font-size: 13px; color: var(--el-text-color-regular); cursor: pointer;
}
.module-item span { font-family: monospace; font-size: 11px; color: #a8abb2; }
.module-item.active { background: var(--el-color-primary-light-9); color: var(--el-color-primary); font-weight: 500; }
.list { overflow-y: auto; min-width: 0; }
.repair-bar {
  padding: 8px 12px; font-size: 12px; color: #b88230;
  background: #fdf6ec; border-bottom: 1px solid #faecd8;
}
.row {
  display: grid; grid-template-columns: minmax(0, 1fr) auto auto auto;
  gap: 8px; align-items: center; padding: 9px 12px;
  border-bottom: 1px solid var(--el-border-color-lighter, #ebeef5);
}
.row.sel { background: var(--el-color-primary-light-9); }
.row .main { cursor: pointer; min-width: 0; }
.name { font-size: 13px; color: var(--el-text-color-primary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.meta { font-size: 11px; color: #a8abb2; margin-top: 3px; font-family: monospace; }
.detail { border-left: 1px solid var(--el-border-color-light, #e4e7ed); padding: 12px; overflow-y: auto; }
.d-title { font-size: 13px; font-weight: 600; margin-bottom: 10px; word-break: break-word; }
.d-sub { font-size: 11px; color: #909399; margin: 14px 0 6px; }
.runs { display: flex; flex-direction: column; gap: 5px; }
.run-row { display: flex; align-items: center; gap: 6px; font-size: 11px; }
.run-meta { font-family: monospace; color: #a8abb2; }
.empty-tip { color: #a8abb2; font-size: 12px; padding: 8px 0; }

.suite-editor { padding: 10px 12px; }
.suite-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.suite-name { font-size: 14px; font-weight: 600; }
.suite-hint { font-size: 11px; color: #a8abb2; margin: 8px 0 12px; }
.suite-item {
  display: flex; align-items: center; gap: 8px; padding: 7px 10px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5); border-radius: 6px; margin-bottom: 6px;
  font-size: 12.5px;
}
.suite-item .ord { font-family: monospace; font-size: 11px; color: #a8abb2; }
.suite-item .nm { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.add-list { margin-top: 8px; display: flex; flex-direction: column; gap: 4px; }
.add-row { display: flex; align-items: center; gap: 6px; font-size: 11.5px; }
.add-row .nm { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.job-steps { max-height: 380px; overflow-y: auto; display: flex; flex-direction: column; gap: 4px; }
.job-line { display: grid; grid-template-columns: 24px minmax(0, 1fr); gap: 6px; font-size: 12px; padding: 4px 6px; border-radius: 4px; }
.job-line.ok { background: #f0f9eb; }
.job-line.failed { background: #fef0f0; }
.j-surf, .j-seq { font-family: monospace; color: #a8abb2; font-size: 11px; }
.j-detail { grid-column: 2; font-family: monospace; font-size: 10.5px; color: #a8abb2; word-break: break-all; }

/* ── 用例表格 ── */
.case-body { flex: 1; display: flex; flex-direction: column; min-height: 0; padding: 12px; gap: 10px; overflow-y: auto; }
.warn-tip { font-size: 12px; color: #b88230; background: #fdf6ec; padding: 3px 10px; border-radius: 4px; }
.json-editor-tip { margin-bottom: 10px; color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.5; }
.json-editor :deep(textarea) { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; line-height: 1.5; }
.patrol-page :deep(.el-table__row) { cursor: pointer; }

/* ── 详情抽屉 ── */
.step-list { border: 1px solid var(--el-border-color-lighter, #ebeef5); border-radius: 6px; overflow: hidden; }
.step-row {
  display: grid; grid-template-columns: 28px minmax(0, 1fr) auto;
  gap: 8px; align-items: start; padding: 7px 10px; font-size: 12.5px;
  border-bottom: 1px solid var(--el-border-color-lighter, #ebeef5);
}
.step-row:last-child { border-bottom: 0; }
.step-row.bad { background: #fef0f0; }
.s-seq { font-family: monospace; font-size: 11px; color: #a8abb2; padding-top: 2px; }
.s-main { min-width: 0; }
.s-text { color: var(--el-text-color-primary); word-break: break-all; }
.s-detail { font-family: monospace; font-size: 10.5px; color: #a8abb2; margin-top: 2px; word-break: break-all; }
.fail-shot { width: 100%; max-height: 320px; border: 1px solid var(--el-border-color-lighter, #ebeef5); border-radius: 6px; }

@media (max-width: 900px) {
  .patrol-library { height: auto; }
  .body { grid-template-columns: minmax(0, 1fr); }
  .modules { border-right: 0; border-bottom: 1px solid var(--el-border-color-light, #e4e7ed); max-height: 160px; }
  .detail { border-left: 0; border-top: 1px solid var(--el-border-color-light, #e4e7ed); }
}
</style>
