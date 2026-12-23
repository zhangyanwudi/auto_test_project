<template>
  <div class="case-govern-page">
    <el-card shadow="never">
      <template #header>
        <header class="card-head">
          <span class="card-title">用例管理</span>
        </header>
      </template>
      <p class="page-hint">
        管理测试用例记录；点击「设计用例」通过思维导图创建用例步骤与预期。
      </p>

      <el-empty v-if="showEmptyHint" description="暂无用例" :image-size="72">
        <el-button type="primary" @click="openCreateDialog">新建用例</el-button>
        <el-button :loading="importing" @click="triggerImport">导入用例</el-button>
        <p class="empty-sub">列表将展示已创建的用例；也可导入 .emmx / .xmind 思维导图。</p>
      </el-empty>

      <template v-else>
        <div class="list-toolbar">
          <el-input
            v-model="keyword"
            clearable
            placeholder="搜索用例名称、模块、创建人…"
            class="search-input"
            :prefix-icon="Search"
            @keyup.enter="onSearch"
            @clear="onSearch"
          />
          <el-button @click="onSearch">查询</el-button>
          <el-button type="primary" @click="openCreateDialog">新建用例</el-button>
          <el-button :loading="importing" @click="triggerImport">导入</el-button>
        </div>
        <el-table
          v-loading="loading"
          :data="list"
          border
          stripe
          style="width: 100%"
        >
          <template #empty>
            <el-empty description="无匹配用例" :image-size="56" />
          </template>
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column prop="case_name" label="用例名称" width="320" show-overflow-tooltip />
          <el-table-column prop="module" label="模块" :width="colWidth('module', '模块', 100, 300)" show-overflow-tooltip />
          <el-table-column label="优先级" width="90">
            <template #default="{ row }">
              <el-tag :type="priorityTagType(row.priority)" size="small">
                {{ row.priority_label || priorityLabel(row.priority) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="node_count" label="节点数" width="80" />
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="row.status === 1 ? 'success' : 'info'">
                {{ row.status === 1 ? '启用' : '停用' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="creator" label="创建人" :width="colWidth('creator', '创建人', 100, 300)" show-overflow-tooltip />
          <el-table-column prop="update_time" label="更新时间" width="170" show-overflow-tooltip />
          <el-table-column label="操作" width="370" fixed="right">
            <template #default="{ row }">
              <el-button type="primary" size="small" @click="openMindEditor(row)">{{ isOwner(row) ? '设计用例' : '查看用例' }}</el-button>
              <el-button v-if="isOwner(row)" size="small" @click="openEditDialog(row)">编辑</el-button>
              <el-button size="small" type="warning" plain @click="onExport(row)">导出</el-button>
              <el-button size="small" type="success" plain @click="onShare(row)">分享</el-button>
              <el-button v-if="isOwner(row)" type="danger" size="small" @click="onDelete(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div class="list-pagination">
          <el-pagination
            v-model:current-page="page"
            v-model:page-size="pageSize"
            :page-sizes="pageSizes"
            :total="total"
            layout="total, sizes, prev, pager, next, jumper"
            background
            @size-change="onPageSizeChange"
            @current-change="onPageChange"
          />
        </div>
      </template>
    </el-card>

    <input
      ref="importInput"
      type="file"
      accept=".emmx,.xmind"
      style="display: none"
      @change="onImportFileChange"
    />

    <el-dialog
      v-model="dialogVisible"
      :title="editingId ? '编辑用例' : '新建用例'"
      width="560px"
      destroy-on-close
      @closed="onDialogClosed"
    >
      <el-form ref="formRef" :model="form" :rules="rules" label-width="90px">
        <el-form-item label="用例名称" prop="case_name">
          <el-input v-model="form.case_name" placeholder="同一模块下用例名称唯一" />
        </el-form-item>
        <el-form-item label="所属模块" prop="module">
          <el-cascader
            v-model="modulePath"
            :options="moduleCascaderOptions"
            :props="{ checkStrictly: true }"
            filterable
            clearable
            separator="--"
            placeholder="选择模块"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="创建人" prop="creator">
          <el-select
            v-model="form.creator"
            multiple
            filterable
            placeholder="选择创建人（可多选）"
            style="width: 100%"
          >
            <el-option
              v-for="u in userOptions"
              :key="u.value"
              :label="u.label"
              :value="u.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="优先级" prop="priority">
          <el-radio-group v-model="form.priority">
            <el-radio :label="1">高</el-radio>
            <el-radio :label="2">中</el-radio>
            <el-radio :label="3">低</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="!editingId" label="状态" prop="status">
          <el-radio-group v-model="form.status">
            <el-radio :label="1">启用</el-radio>
            <el-radio :label="0">停用</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="用例图片">
          <div class="case-image" tabindex="0" @paste="onCasePaste">
            <img v-if="form.image" :src="form.image" class="case-img" alt="" />
            <p v-else class="case-img-hint">点击此处聚焦后 Ctrl+V 粘贴图片</p>
            <el-button
              v-if="form.image"
              size="small"
              type="danger"
              plain
              @click="form.image = ''"
            >
              删除图片
            </el-button>
          </div>
        </el-form-item>
        <el-form-item label="说明" prop="description">
          <el-input v-model="form.description" type="textarea" :rows="2" placeholder="选填" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitForm">确定</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="mindVisible"
      :title="mindCase && mindCase.readonly ? '查看用例' : '用例设计'"
      fullscreen
      destroy-on-close
      class="mind-dialog"
      :close-on-click-modal="false"
      :close-on-press-escape="false"
      :before-close="handleMindClose"
      @closed="onMindClosed"
    >
      <MindMapEditor
        v-if="mindVisible && mindCase"
        :case-id="mindCase.id"
        :case-name="mindCase.case_name"
        :readonly="mindCase.readonly"
        @saved="onMindSaved"
        @back="handleMindBack"
        @dirty-change="onMindDirty"
      />
    </el-dialog>

    <!-- 悬浮 AI 助手按钮 -->
    <div class="ai-float-btn" title="AI 助手" @click="aiChatVisible = true">
      <svg class="ai-robot-icon" viewBox="0 0 48 48" fill="none" xmlns="http://www.w3.org/2000/svg">
        <rect x="10" y="22" width="28" height="20" rx="4" fill="white" stroke="white" stroke-width="0.5"/>
        <rect x="18" y="8" width="12" height="16" rx="5" fill="white"/>
        <circle cx="21" cy="16" r="2.5" fill="#409eff"/>
        <circle cx="27" cy="16" r="2.5" fill="#409eff"/>
        <rect x="21" y="28" width="6" height="2" rx="1" fill="#409eff"/>
        <rect x="15" y="32" width="18" height="4" rx="1.5" fill="#409eff"/>
        <circle cx="16" cy="6" r="2" fill="white"/>
        <rect x="14" y="11" width="4" height="6" rx="2" fill="white"/>
        <circle cx="32" cy="6" r="2" fill="white"/>
        <rect x="30" y="11" width="4" height="6" rx="2" fill="white"/>
      </svg>
    </div>

    <!-- AI 对话对话框 -->
    <AiChatDialog v-model:visible="aiChatVisible" />
  </div>
</template>

<script setup>
import { ref, reactive, onMounted, computed } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Search } from '@element-plus/icons-vue'
import {
  fetchCaseList,
  createCase,
  updateCase,
  deleteCase,
  importCaseFromFile,
  fetchShareToken,
} from '../../api/case_govern/caseGovern.js'
import { getUserCnName, getUsername } from '../../common/request.js'
import { fetchUserList } from '../../api/system/user.js'
import MindMapEditor from './MindMapEditor.vue'
import AiChatDialog from '../../components/AiChatDialog.vue'

const loading = ref(false)
const list = ref([])
const keyword = ref('')
// 分页
const page = ref(1)
const pageSize = ref(10)
const total = ref(0)
const pageSizes = [10, 20, 50, 100]
const dialogVisible = ref(false)
const saving = ref(false)
const editingId = ref(null)
const formRef = ref(null)
const mindVisible = ref(false)
const mindCase = ref(null)
const mindDirty = ref(false)
// 系统用户列表（供创建人多选下拉使用）
const userOptions = ref([])
// 模块配置（树型结构）：键为一级模块，值为其子模块列表；子模块为空数组表示仅可选择一级模块。
// 在页面选择模块时，先展示一级模块，点击后再展开其子模块，最终按「一级模块--子模块」显示。
const moduleConfig = {
  线索平台: ['线索库'],
  建联平台: ['邮件','whatsapp'],
  达人基建: ['达人','订单', '合同','结算明细','视频','投流','线索平台','权限','活动','社媒'],
  插件: ['插件'],
  其他: ['业务'],
}
const importInput = ref(null)
const importing = ref(false)
const aiChatVisible = ref(false)

const PRIORITY_LABELS = { 1: '高', 2: '中', 3: '低' }

/** 将 moduleConfig 树型配置转为 el-cascader 的 options */
const moduleCascaderOptions = Object.entries(moduleConfig).map(([group, children]) => ({
  value: group,
  label: group,
  children: (children || []).map((sub) => ({ value: sub, label: sub })),
}))

// 仅在用例库整体为空时展示引导空态；搜索无结果时保留工具栏和列表区域。
const showEmptyHint = computed(() => !loading.value && !keyword.value.trim() && total.value === 0)

/** 拆分创建人字符串为去空名单（支持中英文逗号/分号分隔，与后端一致） */
function splitCreators(raw) {
  return String(raw || '')
    .split(/[,，;；]/)
    .map((s) => s.trim())
    .filter(Boolean)
}

/** 是否用例创建人之一（匹配当前用户中文名/登录名）；无创建人记录时视为可编辑 */
function isOwner(row) {
  const creators = splitCreators(row && row.creator)
  if (!creators.length) return true
  const me = [getUserCnName(), getUsername()].filter(Boolean)
  return creators.some((c) => me.includes(c))
}

function priorityLabel(v) {
  return PRIORITY_LABELS[v] || String(v ?? '')
}

function priorityTagType(v) {
  if (v === 1) return 'danger'
  if (v === 2) return 'warning'
  return 'info'
}

// 列宽自适应：取表头与所有单元格的最长内容，× 字符宽度后 clamp 到 [min, max]
const COL_CHAR_WIDTH = 14
function colWidth(field, label, min, max) {
  let maxLen = String(label || '').length
  for (const row of list.value) {
    const v = row[field]
    const len = v == null ? 0 : String(v).length
    if (len > maxLen) maxLen = len
  }
  const w = Math.round(maxLen * COL_CHAR_WIDTH)
  return Math.min(Math.max(w, min), max)
}

const form = reactive({
  case_name: '',
  creator: [],   // 创建人：多选数组（提交时 join 成逗号字符串）
  priority: 2,
  status: 1,
  description: '',
  image: '',
})

const rules = {
  case_name: [{ required: true, message: '请输入用例名称', trigger: 'blur' }],
}

/** 编辑时级联选择器选中的路径（如 ['达人基建', '订单']） */
const modulePath = ref([])

/** 根据保存的模块字符串反解出级联路径（回显编辑框用） */
function moduleToPath(module) {
  const m = (module || '').trim()
  if (!m) return []
  const idx = m.indexOf('--')
  if (idx === -1) return [m]
  return [m.slice(0, idx), m.slice(idx + 2)]
}

/** 加载系统用户列表（供创建人多选下拉） */
async function loadUserOptions() {
  try {
    const res = await fetchUserList()
    if (res && res.code === 0 && Array.isArray(res.data)) {
      userOptions.value = res.data.map((u) => ({
        value: u.user_cn_name || u.user_name,
        label: u.user_cn_name || u.user_name,
      }))
    }
  } catch {
    userOptions.value = []
  }
}

/** 把「已保存的创建人字符串」反解为多选数组（回显编辑框） */
function creatorsToArray(creatorStr) {
  return splitCreators(creatorStr)
}

function resetForm() {
  editingId.value = null
  form.case_name = ''
  form.creator = []
  form.priority = 2
  form.status = 1
  form.description = ''
  form.image = ''
  modulePath.value = []
}

function onDialogClosed() {
  formRef.value?.resetFields()
  resetForm()
}

function openCreateDialog() {
  editingId.value = null
  resetForm()
  // 新建用例：创建人默认为当前登录用户（中文名优先，回退登录名）
  form.creator = [getUserCnName() || getUsername()].filter(Boolean)
  dialogVisible.value = true
}

function openEditDialog(row) {
  resetForm()
  editingId.value = row.id
  form.case_name = row.case_name
  form.creator = creatorsToArray(row.creator || '')
  form.priority = row.priority || 2
  form.description = row.description || ''
  form.image = row.image || ''
  modulePath.value = moduleToPath(row.module)
  dialogVisible.value = true
}

function openMindEditor(row) {
  mindCase.value = { id: row.id, case_name: row.case_name, readonly: !isOwner(row) }
  mindDirty.value = false
  mindVisible.value = true
}

function onMindDirty(val) {
  mindDirty.value = val
}

function onMindSaved() {
  mindDirty.value = false
  loadList()
}

async function confirmCloseMind() {
  if (!mindDirty.value) return true
  try {
    await ElMessageBox.confirm(
      '思维导图有未保存的修改，关闭后将丢失，确定关闭吗？',
      '提示',
      {
        type: 'warning',
        confirmButtonText: '放弃修改',
        cancelButtonText: '继续编辑',
      },
    )
    return true
  } catch {
    return false
  }
}

async function handleMindBack() {
  if (await confirmCloseMind()) {
    mindVisible.value = false
  }
}

async function handleMindClose(done) {
  if (await confirmCloseMind()) {
    done()
  }
}

function onMindClosed() {
  mindCase.value = null
  mindDirty.value = false
}

async function loadList() {
  loading.value = true
  try {
    const res = await fetchCaseList({
      page: page.value,
      page_size: pageSize.value,
      keyword: keyword.value.trim(),
    })
    if (res.code === 0 && res.data && !Array.isArray(res.data)) {
      list.value = res.data.list || []
      total.value = res.data.total || 0
    } else {
      list.value = []
      total.value = 0
    }
  } catch {
    list.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

function onSearch() {
  page.value = 1
  loadList()
}

function onPageChange() {
  loadList()
}

function onPageSizeChange() {
  page.value = 1
  loadList()
}

function onCasePaste(e) {
  const items = e.clipboardData?.items
  if (!items) return
  for (const item of items) {
    if (item.type && item.type.startsWith('image/')) {
      const file = item.getAsFile()
      if (!file) continue
      const reader = new FileReader()
      reader.onload = () => {
        form.image = reader.result
      }
      reader.readAsDataURL(file)
      e.preventDefault()
      break
    }
  }
}

async function submitForm() {
  if (!formRef.value) return
  try {
    await formRef.value.validate()
  } catch {
    return
  }
  saving.value = true
  try {
    const payload = {
      case_name: form.case_name.trim(),
      module: (modulePath.value || []).join('--').trim(),
      creator: (form.creator || []).join(','),
      priority: form.priority,
      description: form.description.trim(),
      image: form.image || '',
    }
    let res
    if (editingId.value) {
      res = await updateCase(editingId.value, payload)
    } else {
      res = await createCase({ ...payload, status: form.status })
    }
    if (res.code === 0) {
      ElMessage.success(res.message || '保存成功')
      dialogVisible.value = false
      await loadList()
      if (!editingId.value) {
        // 新建成功后直接进入思维导图设计
        const created = res.data || {}
        mindCase.value = { id: created.id, case_name: created.case_name || payload.case_name }
        mindDirty.value = false
        mindVisible.value = true
      }
    } else {
      ElMessage.error(res.message || '保存失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    saving.value = false
  }
}

function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    return navigator.clipboard.writeText(text)
  }
  return new Promise((resolve, reject) => {
    const ta = document.createElement('textarea')
    ta.value = text
    ta.style.position = 'fixed'
    ta.style.top = '0'
    ta.style.left = '0'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.focus()
    ta.select()
    try {
      document.execCommand('copy') ? resolve() : reject(new Error('copy failed'))
    } catch (e) {
      reject(e)
    } finally {
      document.body.removeChild(ta)
    }
  })
}

async function onShare(row) {
  try {
    const res = await fetchShareToken(row.id)
    if (res.code !== 0 || !res.data || !res.data.token) {
      ElMessage.error(res.message || '生成分享链接失败')
      return
    }
    const url = `${window.location.origin}/case_share/${res.data.token}`
    try {
      await copyText(url)
      ElMessage.success('分享链接已复制到剪贴板')
    } catch {
      ElMessage.error(`复制失败，请手动复制：${url}`)
    }
  } catch (e) {
    ElMessage.error(e.message || '生成分享链接失败')
  }
}

function onExport(row) {
  const url = `${window.location.origin}/case_export/${row.id}`
  window.open(url, '_blank')
}

async function onDelete(row) {
  try {
    await ElMessageBox.confirm(
      `确定删除用例「${row.case_name}」？删除后思维导图节点一并删除，不可恢复。`,
      '删除',
      { type: 'warning', confirmButtonText: '删除', confirmButtonClass: 'el-button--danger' },
    )
  } catch {
    return
  }
  try {
    const res = await deleteCase(row.id)
    if (res.code === 0) {
      ElMessage.success(res.message || '已删除')
      await loadList()
    } else {
      ElMessage.error(res.message || '删除失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '删除失败')
  }
}

function triggerImport() {
  importInput.value?.click()
}

async function onImportFileChange(e) {
  const file = e.target.files && e.target.files[0]
  e.target.value = '' // 清空，允许再次选择同一文件
  if (!file) return
  importing.value = true
  try {
    const res = await importCaseFromFile(file)
    if (res.code === 0) {
      ElMessage.success(res.message || '导入成功')
      await loadList()
      // 导入成功后直接进入思维导图设计，便于查看导入结果
      const created = res.data || {}
      if (created.id) {
        mindCase.value = { id: created.id, case_name: created.case_name || '' }
        mindDirty.value = false
        mindVisible.value = true
      }
    } else {
      ElMessage.error(res.message || '导入失败')
    }
  } catch (err) {
    ElMessage.error(err.message || '导入失败')
  } finally {
    importing.value = false
  }
}

onMounted(() => {
  loadList()
  loadUserOptions()
})

// 供 Home 的路由离开守卫调用：判断当前是否有未保存的思维导图修改
defineExpose({
  hasUnsavedChanges: () => mindDirty.value,
})
</script>

<style scoped>
.case-govern-page {
  width: 100%;
}

.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.card-title {
  font-weight: 600;
  font-size: 15px;
}

.page-hint {
  font-size: 13px;
  color: var(--el-text-color-secondary);
  margin: 0 0 12px;
  line-height: 1.5;
}

.list-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  margin-bottom: 14px;
}

.search-input {
  flex: 1;
  min-width: 200px;
  max-width: 420px;
}

.list-pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: 14px;
}

.empty-sub {
  margin: 8px 0 0;
  font-size: 13px;
  color: var(--el-text-color-secondary);
}

.case-image {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  width: 100%;
  min-height: 40px;
  padding: 8px;
  border: 1px dashed var(--el-border-color);
  border-radius: 6px;
  cursor: text;
  outline: none;
}

.case-image:focus {
  border-color: var(--el-color-primary);
}

.case-img {
  max-width: 100%;
  max-height: 160px;
  border-radius: 6px;
  border: 1px solid var(--el-border-color-lighter);
}

.case-img-hint {
  margin: 0;
  font-size: 12px;
  color: var(--el-text-color-placeholder);
}

:deep(.mind-dialog) {
  display: flex;
  flex-direction: column;
}

:deep(.mind-dialog .el-dialog__body) {
  flex: 1;
  padding: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.ai-float-btn {
  position: fixed;
  bottom: 40px;
  right: 40px;
  z-index: 1000;
  width: 56px;
  height: 56px;
  border-radius: 50%;
  background: linear-gradient(135deg, #409eff, #66b1ff);
  box-shadow: 0 4px 16px rgba(64, 158, 255, 0.4);
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: transform 0.25s, box-shadow 0.25s;
  user-select: none;
}

.ai-float-btn:hover {
  transform: scale(1.12);
  box-shadow: 0 6px 24px rgba(64, 158, 255, 0.55);
}

.ai-float-btn:active {
  transform: scale(0.95);
}

.ai-robot-icon {
  width: 36px;
  height: 36px;
  pointer-events: none;
}

/* 呼吸灯脉冲动画 */
.ai-float-btn::after {
  content: '';
  position: absolute;
  inset: -4px;
  border-radius: 50%;
  border: 2px solid rgba(64, 158, 255, 0.35);
  animation: ai-pulse 2s ease-in-out infinite;
}

@keyframes ai-pulse {
  0%, 100% {
    transform: scale(1);
    opacity: 0.6;
  }
  50% {
    transform: scale(1.08);
    opacity: 0;
  }
}
</style>
