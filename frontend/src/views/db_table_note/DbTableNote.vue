<template>
  <div class="db-table-note-page">
    <el-card shadow="never">
      <div class="layout">
        <!-- 上半：左侧表列表 + 右侧 SQL 编辑 -->
        <div class="top-area">
          <!-- 左侧：连接 + 表列表（表项可内联展开字段） -->
          <div class="left-panel">
            <div class="conn-row">
              <el-select
                v-model="currentConnId"
                placeholder="选择数据库连接"
                style="flex: 1"
                @change="onConnChange"
              >
                <el-option
                  v-for="c in connections"
                  :key="c.id"
                  :label="c.name"
                  :value="c.id"
                />
              </el-select>
              <el-dropdown trigger="click" @command="onConnCommand">
                <el-button size="small" :icon="Setting">管理</el-button>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item command="add">新增连接</el-dropdown-item>
                    <el-dropdown-item v-if="currentConnId" command="edit">编辑当前连接</el-dropdown-item>
                    <el-dropdown-item v-if="currentConnId" command="delete" divided>删除当前连接</el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
            </div>

            <el-input
              v-model="tableKeyword"
              clearable
              placeholder="搜索表名、注释…"
              class="table-search"
              :prefix-icon="Search"
              @input="onTableSearch"
            />

            <div class="table-list" v-loading="tableLoading">
              <el-empty v-if="!tableLoading && !tables.length" description="暂无表数据" :image-size="60" />
              <div
                v-for="t in tables"
                :key="t.table_name"
                class="table-item"
                :class="{ 'is-active': t.table_name === currentTable }"
              >
                <div class="table-row" @click="selectTable(t)">
                  <el-icon
                    class="expand-arrow"
                    :class="{ 'is-expanded': isFieldsExpanded(t) }"
                    @click.stop="toggleTableFields(t)"
                  >
                    <ArrowRight v-if="!isFieldsExpanded(t)" />
                    <ArrowDown v-else />
                  </el-icon>
                  <div class="table-main">
                    <div class="table-name">
                      {{ t.table_name }}
                      <el-tag v-if="t.has_note" size="small" type="success" effect="plain">已备注</el-tag>
                    </div>
                    <div class="table-comment" :title="t.comment">
                      <el-icon class="comment-icon"><ChatLineRound /></el-icon>
                      <span class="comment-text">{{ t.comment || '暂无注释' }}</span>
                      <el-icon
                        class="note-edit-icon"
                        title="编辑表备注"
                        @click.stop="openNoteDialog(t)"
                      >
                        <EditPen />
                      </el-icon>
                    </div>
                  </div>
                </div>

                <div v-if="isFieldsExpanded(t)" class="table-fields" v-loading="isFieldsLoading(t)">
                  <div class="fields-mini-head">
                    <span class="fields-mini-title">字段备注</span>
                    <el-button size="small" type="primary" text @click="saveFieldNotes(t)">
                      保存
                    </el-button>
                  </div>
                  <el-input
                    v-model="fieldKeywords[t.table_name]"
                    size="small"
                    clearable
                    placeholder="搜索字段名、备注…"
                    class="fields-search"
                    :prefix-icon="Search"
                  />
                  <div
                    v-for="row in filteredFields(t)"
                    :key="row.name"
                    class="field-item"
                  >
                    <div class="field-head" @click="toggleFieldOpen(t, row)">
                      <span class="field-name" :title="row.name">{{ row.name }}</span>
                      <span class="field-comment" :title="row.manual || row.comment">{{ row.manual || row.comment || '无注释' }}</span>
                      <el-icon class="field-arrow" :class="{ 'is-open': isFieldOpen(t, row) }">
                        <ArrowRight v-if="!isFieldOpen(t, row)" />
                        <ArrowDown v-else />
                      </el-icon>
                    </div>
                    <div v-if="isFieldOpen(t, row)" class="field-edit">
                      <el-input
                        :model-value="row.manual || row.comment || ''"
                        type="textarea"
                        :autosize="{ minRows: 2, maxRows: 16 }"
                        :class="{ 'is-db-comment': isDbComment(row) }"
                        placeholder="填写字段备注，枚举值逐条换行"
                        @update:model-value="(val) => onFieldManualInput(t, row, val)"
                      />
                    </div>
                  </div>
                  <el-empty
                    v-if="!isFieldsLoading(t) && !filteredFields(t).length"
                    description="无匹配字段"
                    :image-size="40"
                  />
                </div>
              </div>
            </div>
          </div>

          <!-- 右侧：表信息 + 执行 SQL -->
          <div class="right-panel">
            <template v-if="!currentTable">
              <el-empty description="请在左侧选择一张表" />
            </template>
            <template v-else>
              <div class="note-head">
                <div class="note-head-left">
                  <span class="note-title">{{ currentTable }}</span>
                  <span class="note-comment" :title="currentTableComment">{{ currentTableComment }}</span>
                </div>
                <div class="note-actions">
                  <el-button size="small" :loading="noteSaving" @click="reloadNote">重置</el-button>
                  <el-button size="small" type="primary" :loading="noteSaving" @click="saveSqlRecords">保存 SQL</el-button>
                  <el-button size="small" type="primary" :disabled="!currentConnId || !currentTable || importing" @click="triggerCsvImport">
                    {{ importing ? '导入中…' : '导入 CSV' }}
                  </el-button>
                  <input ref="csvFileInput" type="file" accept=".csv,text/csv" hidden @change="onCsvFileSelected" />
                  <el-button
                    size="small"
                    type="success"
                    :loading="executing"
                    :disabled="!noteForm.sqlRecords.trim()"
                    @click="runSql"
                  >
                    执行 SQL
                  </el-button>
                  <el-button size="small" :loading="executing" @click="clearResult">清空结果</el-button>
                </div>
              </div>

              <p class="panel-label">相关执行 SQL（多条 SQL 用换行分隔，关键字自动高亮）</p>
              <div
                ref="sqlEditorRef"
                class="sql-editor sql-highlight"
                contenteditable="plaintext-only"
                spellcheck="false"
                data-placeholder="记录这张表相关的执行 SQL，如查询、更新语句等"
                @input="onSqlInput"
                @paste="onSqlPaste"
                @blur="onSqlBlur"
                @compositionstart="onCompositionStart"
                @compositionend="onCompositionEnd"
              ></div>
            </template>
          </div>
        </div>

        <!-- 下半：执行结果，全宽独占 -->
        <div v-if="result" class="result-area">
          <div class="result-head">
            <span class="result-title">执行结果</span>
            <span v-if="result.is_write" class="result-meta">
              影响 {{ result.affected }} 行
            </span>
            <span v-else class="result-meta">
              共 {{ result.row_count }} 行{{ result.truncated ? '（已截断，最多显示 ' + maxRows + ' 行）' : '' }}
            </span>
            <div v-if="!result.is_write" class="result-actions">
              <el-button size="small" :disabled="!result.columns?.length" @click="exportQueryCsv">导出当前结果 CSV</el-button>
            </div>
          </div>
          <el-alert
            v-if="result.is_write"
            :title="'执行成功，影响 ' + result.affected + ' 行'"
            type="success"
            :closable="false"
            show-icon
          />
          <template v-else>
            <el-table
              v-if="result.columns && result.columns.length"
              ref="resultTableRef"
              :data="result.rows"
              size="small"
              border
              max-height="420"
              empty-text="查询无数据"
              highlight-current-row
              :row-class-name="tableRowClassName"
              @current-change="onResultRowChange"
            >
              <el-table-column
                v-for="(col, idx) in result.columns"
                :key="idx"
                :prop="String(idx)"
                :label="col"
                :width="resultColumnWidths[idx]"
                show-overflow-tooltip
              >
                <template #default="{ row, $index }">
                  <div v-if="isCellOverflow(row[idx])" class="cell-with-copy">
                    <span class="cell-text">{{ formatCellValue(row[idx]) }}</span>
                    <el-icon
                      class="cell-copy-icon"
                      title="复制内容"
                      @click.stop="copyCell(row[idx], $index)"
                    >
                      <CopyDocument />
                    </el-icon>
                  </div>
                  <span v-else>{{ formatCellValue(row[idx]) }}</span>
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-else description="无返回结果" :image-size="60" />
          </template>
        </div>
      </div>
    </el-card>

    <!-- 连接配置弹窗 -->
    <el-dialog
      v-model="connDialogVisible"
      :title="connEditingId ? '编辑连接' : '新增连接'"
      width="520px"
      destroy-on-close
      @closed="onConnDialogClosed"
    >
      <el-form ref="connFormRef" :model="connForm" :rules="connRules" label-width="90px">
        <el-form-item label="连接标识" prop="id">
          <el-input v-model="connForm.id" :disabled="!!connEditingId" placeholder="唯一标识，如 kolsys" />
        </el-form-item>
        <el-form-item label="显示名称" prop="name">
          <el-input v-model="connForm.name" placeholder="如 达人系统库" />
        </el-form-item>
        <el-form-item label="数据库类型" prop="db_type">
          <el-select v-model="connForm.db_type" style="width: 100%" @change="onConnDbTypeChange">
            <el-option label="MySQL" value="mysql" />
            <el-option label="PostgreSQL" value="postgre" />
          </el-select>
        </el-form-item>
        <el-form-item label="地址" prop="host">
          <el-input v-model="connForm.host" placeholder="如 127.0.0.1" />
        </el-form-item>
        <el-form-item label="端口" prop="port">
          <el-input v-model="connForm.port" :placeholder="connForm.db_type === 'postgre' ? '默认 5432' : '默认 3306'" />
        </el-form-item>
        <el-form-item label="用户名" prop="user">
          <el-input v-model="connForm.user" placeholder="数据库用户名" />
        </el-form-item>
        <el-form-item label="密码" prop="password">
          <el-input
            v-model="connForm.password"
            type="password"
            show-password
            :placeholder="connEditingId ? '留空表示保持原密码不变' : '数据库密码'"
          />
        </el-form-item>
        <el-form-item label="数据库" prop="database">
          <el-input v-model="connForm.database" :placeholder="connForm.db_type === 'postgre' ? '库名，如 postgres' : '库名，如 kolsys'" />
        </el-form-item>
        <el-form-item v-if="connForm.db_type === 'postgre'" label="模式" prop="schema_name">
          <el-input v-model="connForm.schema_name" placeholder="默认 public" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="connDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="connSaving" @click="submitConn">确定</el-button>
      </template>
    </el-dialog>

    <!-- 表备注编辑弹窗 -->
    <el-dialog
      v-model="noteDialogVisible"
      title="表备注"
      width="560px"
      destroy-on-close
    >
      <div class="note-dialog-table">{{ noteDialogTable }}</div>
      <el-input
        v-model="noteDialogForm.note"
        type="textarea"
        :rows="6"
        placeholder="记录这张表是什么表、用途等说明"
      />
      <template #footer>
        <el-button @click="noteDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="noteSaving" @click="saveNoteDialog">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, nextTick, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Setting, Search, ChatLineRound, EditPen, ArrowRight, ArrowDown, CopyDocument } from '@element-plus/icons-vue'
import {
  fetchConnectionList,
  saveConnection,
  deleteConnection,
  fetchTableList,
  fetchTableNote,
  fetchTableFields,
  saveTableNote,
  executeSql,
  importQueryCsv,
} from '../../api/db_table_note/index.js'

const connections = ref([])
const currentConnId = ref('')
const prevConnId = ref('')   // 上一次的连接 id，用于切换连接时正确落库到旧连接
const tables = ref([])
const tableKeyword = ref('')
const tableLoading = ref(false)
const currentTable = ref('')
const currentTableComment = ref('')
const noteSaving = ref(false)

/* ---- 执行 SQL ---- */
const executing = ref(false)
const result = ref(null)   // { columns: [...], rows: [[...]], row_count, truncated }
const maxRows = 500        // 与后端 MAX_QUERY_ROWS 一致，仅用于提示文案
const resultTableRef = ref(null)
const resultCurrentRow = ref(null)  // 当前选中行
const copiedRowIndex = ref(null)    // 最近一次复制操作所在行的索引
const csvFileInput = ref(null)
const importing = ref(false)

// 结果列宽：按内容自适应，内容超过 COL_MAX_WIDTH 则固定为该值；留白用于内容较短的列
const COL_MIN_WIDTH = 80
const COL_MAX_WIDTH = 500
const COL_CHAR_WIDTH = 14  // 每个字符约占用 14px

const currentConn = computed(() =>
  connections.value.find((c) => c.id === currentConnId.value)
)

/** 计算每列宽度：取表头与所有单元格内容的最长长度，× 字符宽度后 clamp 到 [min, max] */
const resultColumnWidths = computed(() => {
  const r = result.value
  if (!r || !Array.isArray(r.columns) || !r.columns.length) return []
  return r.columns.map((col, idx) => {
    let maxLen = String(col || '').length
    const rows = Array.isArray(r.rows) ? r.rows : []
    for (const row of rows) {
      if (!Array.isArray(row)) continue
      const v = row[idx]
      const len = v == null ? 0 : String(v).length
      if (len > maxLen) maxLen = len
    }
    const w = Math.round(maxLen * COL_CHAR_WIDTH)
    return Math.min(Math.max(w, COL_MIN_WIDTH), COL_MAX_WIDTH)
  })
})

/** 单元格显示文本（null → 空串） */
function formatCellValue(v) {
  if (v == null) return ''
  return String(v)
}

/** 判断单元格内容是否超出列宽（超长 → 显示复制图标） */
function isCellOverflow(v) {
  const text = formatCellValue(v)
  if (!text) return false
  return text.length * COL_CHAR_WIDTH > COL_MAX_WIDTH
}

/** 复制单元格内容（记录所在行，复制后高亮该行便于回找） */
async function copyCell(v, rowIndex) {
  const text = formatCellValue(v)
  if (!text) return
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text)
    } else {
      const ta = document.createElement('textarea')
      ta.value = text
      ta.style.position = 'fixed'
      ta.style.top = '0'
      ta.style.left = '0'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.focus()
      ta.select()
      document.execCommand('copy')
      document.body.removeChild(ta)
    }
    // 标记最近复制行，并在表格中选中该行，方便回头定位
    copiedRowIndex.value = rowIndex
    const rows = Array.isArray(result.value?.rows) ? result.value.rows : []
    if (resultTableRef.value && rows[rowIndex]) {
      resultTableRef.value.setCurrentRow(rows[rowIndex])
    }
    ElMessage.success('已复制')
  } catch {
    ElMessage.error('复制失败')
  }
}

/** 表格当前行变化（点击行）时记录选中行 */
function onResultRowChange(row) {
  resultCurrentRow.value = row
}

/** 行样式：复制过的行打标记、当前选中行高亮 */
function tableRowClassName({ row, rowIndex }) {
  const rows = Array.isArray(result.value?.rows) ? result.value.rows : []
  const classes = []
  if (rowIndex === copiedRowIndex.value) {
    classes.push('row-copied')
  }
  return classes.join(' ')
}

const noteForm = reactive({
  note: '',
  sqlRecords: '',
})

// 已保存快照：切换表/连接前对比，有未保存改动则自动落库
const savedSqlSnapshot = ref('')
const savedFieldNotesSnapshot = ref('')
// 记录哪些表字段有未保存的手动改动
const dirtyFields = ref({})  // { table_name: true }

/* ---- 表备注弹窗 ---- */
const noteDialogVisible = ref(false)
const noteDialogTable = ref('')
const noteDialogForm = reactive({ note: '' })

/* ---- 字段注释（左侧表项内联展开） ---- */
// 每个表独立记录：字段列表、展开态、加载态
const fieldsMap = ref({})        // { table_name: [ {name, comment, manual} ] }
const fieldsExpanded = ref({})   // { table_name: true }
const fieldsLoadingMap = ref({}) // { table_name: true }
const fieldKeywords = ref({})    // { table_name: 关键字 }
const fieldOpenMap = ref({})     // { table_name: 当前展开编辑的字段名 }

/* ---- 连接 ---- */
const connDialogVisible = ref(false)
const connSaving = ref(false)
const connEditingId = ref(null)
const connFormRef = ref(null)

const connForm = reactive({
  id: '',
  name: '',
  db_type: 'mysql',
  host: '',
  port: 3306,
  user: '',
  password: '',
  database: '',
  schema_name: 'public',
})

const connRules = {
  id: [{ required: true, message: '请输入连接标识', trigger: 'blur' }],
  host: [{ required: true, message: '请输入地址', trigger: 'blur' }],
  user: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
  database: [{ required: true, message: '请输入数据库名', trigger: 'blur' }],
}

/* 切换数据库类型时，若端口仍是另一类型的默认值则同步切换默认端口 */
function onConnDbTypeChange(type) {
  const DEFAULT_PORT = { mysql: 3306, postgre: 5432 }
  const current = Number(connForm.port)
  if (!current || current === DEFAULT_PORT.mysql || current === DEFAULT_PORT.postgre) {
    connForm.port = DEFAULT_PORT[type] || 3306
  }
}

function resetConnForm() {
  connEditingId.value = null
  connForm.id = ''
  connForm.name = ''
  connForm.db_type = 'mysql'
  connForm.host = ''
  connForm.port = 3306
  connForm.user = ''
  connForm.password = ''
  connForm.database = ''
  connForm.schema_name = 'public'
}

function openConnDialog(conn) {
  resetConnForm()
  if (conn) {
    connEditingId.value = conn.id
    connForm.id = conn.id
    connForm.name = conn.name
    connForm.db_type = conn.db_type || 'mysql'
    connForm.host = conn.host
    connForm.port = conn.port
    connForm.user = conn.user
    connForm.password = ''
    connForm.database = conn.database
    connForm.schema_name = conn.schema_name || 'public'
  }
  connDialogVisible.value = true
}

function onConnDialogClosed() {
  connFormRef.value?.resetFields()
  resetConnForm()
}

async function loadConnections() {
  try {
    const res = await fetchConnectionList()
    connections.value = res.code === 0 && Array.isArray(res.data) ? res.data : []
  } catch {
    connections.value = []
  }
}

async function submitConn() {
  if (!connFormRef.value) return
  try {
    await connFormRef.value.validate()
  } catch {
    return
  }
  connSaving.value = true
  try {
    const res = await saveConnection({
      id: connForm.id.trim(),
      name: connForm.name.trim(),
      db_type: connForm.db_type,
      host: connForm.host.trim(),
      port: connForm.port,
      user: connForm.user.trim(),
      password: connForm.password,
      database: connForm.database.trim(),
      schema_name: (connForm.schema_name || '').trim() || 'public',
    })
    if (res.code === 0) {
      ElMessage.success(res.message || '保存成功')
      connDialogVisible.value = false
      await loadConnections()
      if (!connEditingId.value && connForm.id) {
        currentConnId.value = connForm.id
        prevConnId.value = connForm.id
        await loadTables()
      }
    } else {
      ElMessage.error(res.message || '保存失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    connSaving.value = false
  }
}

function onConnCommand(command) {
  if (command === 'add') {
    openConnDialog()
  } else if (command === 'edit') {
    openConnDialog(currentConn.value)
  } else if (command === 'delete') {
    onDeleteConn(currentConn.value)
  }
}

async function onDeleteConn(conn) {
  try {
    await ElMessageBox.confirm(`确定删除连接「${conn.name}」？`, '删除', {
      type: 'warning',
      confirmButtonText: '删除',
      confirmButtonClass: 'el-button--danger',
    })
  } catch {
    return
  }
  try {
    const res = await deleteConnection(conn.id)
    if (res.code === 0) {
      ElMessage.success(res.message || '已删除')
      if (currentConnId.value === conn.id) {
        currentConnId.value = ''
        prevConnId.value = ''
        tables.value = []
        currentTable.value = ''
      }
      await loadConnections()
    } else {
      ElMessage.error(res.message || '删除失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '删除失败')
  }
}

/* ---- 表列表 ---- */
async function loadTables() {
  if (!currentConnId.value) {
    tables.value = []
    return
  }
  tableLoading.value = true
  try {
    const res = await fetchTableList(currentConnId.value, tableKeyword.value)
    if (res.code !== 0) {
      // 后端返回的失败原因（如连接失败、驱动缺失）需展示给用户，不能静默清空
      ElMessage.error(res.message || '获取表列表失败')
    }
    tables.value = res.code === 0 && Array.isArray(res.data) ? res.data : []
  } catch (e) {
    ElMessage.error(e.message || '获取表列表失败')
    tables.value = []
  } finally {
    tableLoading.value = false
  }
}

async function onConnChange() {
  // 切换连接前，先把当前表未保存的 SQL / 字段备注落库
  // 注意：此时 currentConnId 已被 el-select 更新为新连接，需用切换前的 prevConnId 保存到旧连接
  await autoSaveCurrent(prevConnId.value || currentConnId.value)
  prevConnId.value = currentConnId.value
  currentTable.value = ''
  currentTableComment.value = ''
  noteForm.note = ''
  noteForm.sqlRecords = ''
  fieldsMap.value = {}
  fieldsExpanded.value = {}
  fieldsLoadingMap.value = {}
  fieldKeywords.value = {}
  fieldOpenMap.value = {}
  dirtyFields.value = {}
  savedSqlSnapshot.value = ''
  savedFieldNotesSnapshot.value = ''
  clearResult()
  loadTables()
}

function onTableSearch() {
  loadTables()
}

async function selectTable(t) {
  if (t.table_name === currentTable.value) return
  // 切换表前，先把上一张表未保存的 SQL / 字段备注落库
  await autoSaveCurrent()
  currentTable.value = t.table_name
  currentTableComment.value = t.comment || ''
  clearResult()
  loadNote(t.table_name)
}

/* ---- 字段注释（左侧内联展开） ---- */
function isFieldsExpanded(t) {
  return !!fieldsExpanded.value[t.table_name]
}

function isFieldsLoading(t) {
  return !!fieldsLoadingMap.value[t.table_name]
}

async function toggleTableFields(t) {
  if (isFieldsExpanded(t)) {
    fieldsExpanded.value[t.table_name] = false
    return
  }
  fieldsExpanded.value[t.table_name] = true
  if (!fieldsMap.value[t.table_name]) {
    await loadFieldsForTable(t.table_name)
  }
}

/** 字段列表搜索：按字段名或备注（手动 + 数据库注释）过滤 */
function filteredFields(t) {
  const kw = (fieldKeywords.value[t.table_name] || '').trim().toLowerCase()
  const rows = fieldsMap.value[t.table_name] || []
  if (!kw) return rows
  return rows.filter((row) => {
    const name = (row.name || '').toLowerCase()
    const manual = (row.manual || '').toLowerCase()
    const comment = (row.comment || '').toLowerCase()
    return name.includes(kw) || manual.includes(kw) || comment.includes(kw)
  })
}

function isFieldOpen(t, row) {
  return fieldOpenMap.value[t.table_name] === row.name
}

/** 点击字段行：默认收起，点击展开该字段的备注编辑区（同表一次只展开一个） */
function toggleFieldOpen(t, row) {
  const open = isFieldOpen(t, row)
  fieldOpenMap.value[t.table_name] = open ? '' : row.name
}

async function loadFieldsForTable(tableName) {
  if (!currentConnId.value || !tableName) return
  fieldsLoadingMap.value[tableName] = true
  try {
    const res = await fetchTableFields(currentConnId.value, tableName)
    if (res.code === 0 && Array.isArray(res.data)) {
      fieldsMap.value[tableName] = res.data
    } else {
      ElMessage.error(res.message || '加载字段失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '加载字段失败')
  } finally {
    fieldsLoadingMap.value[tableName] = false
  }
}

/** 组装某表的字段手动备注为 {字段名: 备注}，仅保留非空项 */
function buildFieldNotesFor(tableName) {
  const map = {}
  for (const f of fieldsMap.value[tableName] || []) {
    const manual = (f.manual || '').trim()
    if (manual) map[f.name] = manual
  }
  return map
}

/** 字段备注框输入：内容回写到 manual 并标记脏（框内初始展示 手动备注 || 数据库注释） */
function onFieldManualInput(t, row, val) {
  row.manual = val == null ? '' : val
  dirtyFields.value[t.table_name] = true
}

/** 是否正在显示数据库注释（无手动备注）→ 用于灰色区分 */
function isDbComment(row) {
  return !(row.manual || '').trim() && !!(row.comment || '').trim()
}

/**
 * 切换表/连接前，自动保存当前表未保存的内容：
 * - 右侧 SQL 输入框与快照不一致时保存 sql_records
 * - 字段有手动改动时保存 field_notes
 */
async function autoSaveCurrent(connId) {
  const cid = connId || currentConnId.value
  if (!cid || !currentTable.value) return
  const sqlDirty = noteForm.sqlRecords !== savedSqlSnapshot.value
  const fieldDirty = !!dirtyFields.value[currentTable.value]

  if (!sqlDirty && !fieldDirty) return

  noteSaving.value = true
  try {
    const payload = { connection_id: cid, table_name: currentTable.value }
    if (sqlDirty) payload.sql_records = noteForm.sqlRecords
    if (fieldDirty) payload.field_notes = buildFieldNotesFor(currentTable.value)

    const res = await saveTableNote(payload)
    if (res.code === 0) {
      savedSqlSnapshot.value = noteForm.sqlRecords
      savedFieldNotesSnapshot.value = JSON.stringify(buildFieldNotesFor(currentTable.value))
      delete dirtyFields.value[currentTable.value]
    } else {
      ElMessage.error(res.message || '自动保存失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '自动保存失败')
  } finally {
    noteSaving.value = false
  }
}

/** 只保存某表的字段手动备注（不碰 note / sql_records） */
async function saveFieldNotes(t) {
  if (!currentConnId.value) return
  noteSaving.value = true
  try {
    const map = buildFieldNotesFor(t.table_name)
    const res = await saveTableNote({
      connection_id: currentConnId.value,
      table_name: t.table_name,
      field_notes: map,
    })
    if (res.code === 0) {
      ElMessage.success('字段备注已保存')
      delete dirtyFields.value[t.table_name]
      savedFieldNotesSnapshot.value = JSON.stringify(map)
      await loadTables()
    } else {
      ElMessage.error(res.message || '保存失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    noteSaving.value = false
  }
}

/* ---- 备注（表备注弹窗 + 执行 SQL） ---- */
async function loadNote(tableName) {
  if (!currentConnId.value || !tableName) return
  try {
    const res = await fetchTableNote(currentConnId.value, tableName)
    if (res.code === 0 && res.data) {
      noteForm.note = res.data.note || ''
      noteForm.sqlRecords = res.data.sql_records || ''
    }
  } catch {
    noteForm.note = ''
    noteForm.sqlRecords = ''
  }
  // 同步快照，作为「未保存改动」的基准
  savedSqlSnapshot.value = noteForm.sqlRecords
}

async function reloadNote() {
  await loadNote(currentTable.value)
}

/** 打开表备注编辑弹窗（携带当前表名与已加载的 note） */
function openNoteDialog(t) {
  noteDialogTable.value = t.table_name
  // 优先用弹窗对应的表 note（t.note 由 table_list 返回），避免依赖右侧选中的表
  noteDialogForm.note = t.note || ''
  noteDialogVisible.value = true
}

async function saveNoteDialog() {
  if (!currentConnId.value || !noteDialogTable.value) return
  noteSaving.value = true
  try {
    const res = await saveTableNote({
      connection_id: currentConnId.value,
      table_name: noteDialogTable.value,
      note: noteDialogForm.note,
    })
    if (res.code === 0) {
      ElMessage.success(res.message || '保存成功')
      noteDialogVisible.value = false
      await loadTables()
      // 若编辑的正是右侧选中的表，同步本地 note
      if (noteDialogTable.value === currentTable.value) {
        noteForm.note = noteDialogForm.note
      }
    } else {
      ElMessage.error(res.message || '保存失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    noteSaving.value = false
  }
}

/** SQL 关键字集合（大写） */
const SQL_KEYWORDS = new Set([
  'SELECT', 'FROM', 'WHERE', 'AND', 'OR', 'NOT', 'IN', 'IS', 'NULL', 'LIKE',
  'AS', 'ON', 'JOIN', 'LEFT', 'RIGHT', 'INNER', 'OUTER', 'FULL', 'CROSS',
  'GROUP', 'BY', 'ORDER', 'HAVING', 'LIMIT', 'OFFSET', 'DISTINCT', 'UNION',
  'ALL', 'CASE', 'WHEN', 'THEN', 'ELSE', 'END', 'INSERT', 'INTO', 'VALUES',
  'UPDATE', 'SET', 'DELETE', 'CREATE', 'TABLE', 'ALTER', 'DROP', 'TRUNCATE',
  'ADD', 'COLUMN', 'INDEX', 'PRIMARY', 'KEY', 'FOREIGN', 'REFERENCES',
  'ASC', 'DESC', 'BETWEEN', 'EXISTS', 'COUNT', 'SUM', 'AVG', 'MIN', 'MAX',
])

const sqlEditorRef = ref(null)

/** 生成带高亮的 SQL HTML（关键字着色，字符串/数字/注释区分） */
function buildHighlightedSql(text) {
  const raw = text || ''
  if (!raw) return ''
  // 归一化弯引号为直引号，避免字符串引号不匹配（如 'xxx’）导致 token 无法闭合、后续关键字不高亮
  const normalized = raw.replace(/[‘’]/g, "'").replace(/[“”]/g, '"')
  const escaped = normalized
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
  // 单次匹配 token，按优先级分类：注释 > 字符串 > 数字 > 关键字。
  // 全局匹配不重叠，注释/字符串整体作为一个 token，内部不会再被二次高亮（避免嵌套 span 乱码）。
  const tokenRe = /(--[^\n]*|'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*"|\b\d+\.?\d*\b|\b[A-Za-z_][A-Za-z0-9_]*\b)/g
  return escaped.replace(tokenRe, (m) => {
    if (m.startsWith('--')) return `<span class="sql-cmt">${m}</span>`
    if (m.startsWith("'") || m.startsWith('"')) return `<span class="sql-str">${m}</span>`
    if (/^\d/.test(m)) return `<span class="sql-num">${m}</span>`
    return SQL_KEYWORDS.has(m.toUpperCase()) ? `<span class="sql-kw">${m}</span>` : m
  })
}

// 末尾补一个空格：textarea 在内容以换行结尾时会多渲染一行，而 <pre> 不会，
// 导致两层 scrollHeight 相差一行、滚动到底部后选区错位；补空格让两层高度一致

/**
 * SQL 格式化：仅将 SQL 关键字转大写，完全保留原有空白/换行/缩进（不做 trim、折叠、子句重排）。
 * 在粘贴 / 失焦时自动调用，不弹窗确认。
 */
function formatSqlText() {
  const raw = noteForm.sqlRecords || ''
  if (!raw.trim()) return

  // 保存当前选区：格式化会重新赋值导致选区丢失，需在格式化后原样恢复

  // 归一化弯引号，保证字符串引号匹配
  const normalized = raw.replace(/[‘’]/g, "'").replace(/[“”]/g, '"')

  // 按字符扫描，仅处理引号与注释之外的关键字（不触碰引号内字符串，也不改动任何空白字符）
  let inSingle = false
  let inDouble = false
  let inLineComment = false
  let result = ''
  let i = 0
  const n = normalized.length

  while (i < n) {
    const ch = normalized[i]
    const next = normalized[i + 1]

    // 行注释 --
    if (!inSingle && !inDouble && ch === '-' && next === '-') {
      inLineComment = true
      result += ch + next
      i += 2
      continue
    }

    if (inLineComment) {
      if (ch === '\n') {
        inLineComment = false
      }
      result += ch
      i += 1
      continue
    }

    // 字符串起始/结束
    if (!inDouble && ch === "'") {
      inSingle = !inSingle
      result += ch
      i += 1
      continue
    }
    if (!inSingle && ch === '"') {
      inDouble = !inDouble
      result += ch
      i += 1
      continue
    }

    if (inSingle || inDouble) {
      result += ch
      i += 1
      continue
    }

    // 标识符：连续字母/数字/下划线，若命中关键字则转大写
    if (/[A-Za-z_]/.test(ch)) {
      let j = i
      while (j < n && /[A-Za-z0-9_]/.test(normalized[j])) j += 1
      const word = normalized.slice(i, j)
      const up = word.toUpperCase()
      result += SQL_KEYWORDS.has(up) ? up : word
      i = j
      continue
    }

    result += ch
    i += 1
  }

  // 结果与当前值相同时不赋值，避免无意义重渲染
  if (result !== raw) {
    // 文本长度不变（仅关键字大小写/引号变化），选区偏移仍有效，由 watch 重渲染时保留光标
    noteForm.sqlRecords = result
  }
}

/* ---- 可编辑高亮编辑区：contenteditable 同时负责输入与高亮，编辑和预览是同一层，选区与滚动天然一致 ---- */

/** 读取选区在纯文本中的起止偏移（选区不在编辑区内时视为末尾） */
function getSqlOffsets(el) {
  const len = el.textContent.length
  const sel = window.getSelection()
  if (!sel || !sel.rangeCount || !el.contains(sel.anchorNode)) return { start: len, end: len }
  const range = sel.getRangeAt(0)
  const measure = (node, offset) => {
    const r = document.createRange()
    r.selectNodeContents(el)
    r.setEnd(node, offset)
    return r.toString().length
  }
  return {
    start: measure(range.startContainer, range.startOffset),
    end: measure(range.endContainer, range.endOffset),
  }
}

/** 按纯文本偏移设置选区 */
function setSqlOffsets(el, start, end) {
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT)
  let pos = 0
  let startNode = null
  let startOff = 0
  let endNode = null
  let endOff = 0
  let node
  while ((node = walker.nextNode())) {
    const len = node.textContent.length
    if (!startNode && start <= pos + len) {
      startNode = node
      startOff = start - pos
    }
    if (!endNode && end <= pos + len) {
      endNode = node
      endOff = end - pos
      break
    }
    pos += len
  }
  if (!startNode) {
    startNode = el
    startOff = el.childNodes.length
  }
  if (!endNode) {
    endNode = startNode
    endOff = startOff
  }
  const r = document.createRange()
  r.setStart(startNode, startOff)
  r.setEnd(endNode, endOff)
  const sel = window.getSelection()
  sel.removeAllRanges()
  sel.addRange(r)
}

/** 按文本重渲染高亮；编辑区有焦点时保留光标/选区 */
function renderSqlEditor(text, offsets) {
  const el = sqlEditorRef.value
  if (!el) return
  const focused = document.activeElement === el
  el.innerHTML = buildHighlightedSql(text)
  if (focused && offsets) setSqlOffsets(el, offsets.start, offsets.end)
}

let sqlComposing = false
function onCompositionStart() {
  sqlComposing = true
}
function onCompositionEnd() {
  sqlComposing = false
  onSqlInput()
}

/** 输入：同步文本并重新高亮，光标保持原位置 */
function onSqlInput() {
  if (sqlComposing) return
  const el = sqlEditorRef.value
  if (!el) return
  const offsets = getSqlOffsets(el)
  const text = el.textContent
  noteForm.sqlRecords = text
  renderSqlEditor(text, offsets)
}

/** 外部改动（切换表、加载、格式化）时重渲染高亮 */
watch(() => noteForm.sqlRecords, (v) => {
  const el = sqlEditorRef.value
  if (!el || el.textContent === (v || '')) return
  const focused = document.activeElement === el
  renderSqlEditor(v || '', focused ? getSqlOffsets(el) : null)
})

/** 手动接管粘贴：替换选中区间，随后格式化 + 高亮 */
function onSqlPaste(e) {
  const el = sqlEditorRef.value
  if (!el) return
  e.preventDefault()
  const pasted = (e.clipboardData || window.clipboardData).getData('text') || ''
  const { start, end } = getSqlOffsets(el)
  const old = el.textContent
  const next = old.slice(0, start) + pasted + old.slice(end)
  const caret = start + pasted.length
  noteForm.sqlRecords = next
  renderSqlEditor(next, { start: caret, end: caret })
  formatSqlText()
}

/** 失焦：格式化关键字（高亮保持显示） */
function onSqlBlur() {
  formatSqlText()
}


/** 只保存右侧执行 SQL（不碰 note / field_notes） */
async function saveSqlRecords() {
  if (!currentConnId.value || !currentTable.value) return
  noteSaving.value = true
  try {
    const res = await saveTableNote({
      connection_id: currentConnId.value,
      table_name: currentTable.value,
      sql_records: noteForm.sqlRecords,
    })
    if (res.code === 0) {
      ElMessage.success('SQL 已保存')
      savedSqlSnapshot.value = noteForm.sqlRecords
    } else {
      ElMessage.error(res.message || '保存失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    noteSaving.value = false
  }
}

/** 取编辑区「选中的 SQL」，无选中则返回整段内容 */
function getSelectedSql() {
  const el = sqlEditorRef.value
  const full = noteForm.sqlRecords || ''
  if (!el) return full.trim()
  const { start, end } = getSqlOffsets(el)
  if (start === end) return full.trim()
  return full.slice(start, end).trim()
}

/** 判断 SQL 是否为「无 WHERE 的删改操作」（UPDATE/DELETE，需二次确认） */
function isWriteSql(sql) {
  const stripped = sql
    .replace(/--[^\n]*/g, ' ')
    .replace(/\/\*[\s\S]*?\*\//g, ' ')
    .replace(/'(?:[^'\\]|\\.)*'/g, ' ')
    .replace(/"(?:[^"\\]|\\.)*"/g, ' ')
  const first = (stripped.trim().split(/\s+/, 1) || [''])[0].toUpperCase()
  if (first !== 'UPDATE' && first !== 'DELETE') return false
  return !/\bWHERE\b/i.test(stripped)
}

/** 执行 SQL：优先执行选中的 SQL；UPDATE/DELETE 无 WHERE 时确认后再执行（INSERT 直接执行） */
async function runSql() {
  if (!currentConnId.value) return
  const sql = getSelectedSql()
  if (!sql) {
    ElMessage.warning('请输入或选中要执行的 SQL')
    return
  }

  let force = false
  if (isWriteSql(sql)) {
    try {
      await ElMessageBox.confirm(
        '该语句没有 WHERE 条件，将影响全表数据，是否继续执行？',
        '危险操作确认',
        {
          type: 'warning',
          confirmButtonText: '仍要执行',
          cancelButtonText: '取消',
          confirmButtonClass: 'el-button--danger',
        },
      )
      force = true
    } catch {
      return
    }
  }

  executing.value = true
  try {
    const res = await executeSql(currentConnId.value, sql, force)
    if (res.code === 0 && res.data) {
      copiedRowIndex.value = null
      resultCurrentRow.value = null
      if (res.data.is_write) {
        // 写操作：无结果集，展示影响行数
        result.value = {
          columns: [],
          rows: [],
          row_count: res.data.affected,
          truncated: false,
          is_write: true,
          affected: res.data.affected,
        }
      } else {
        result.value = res.data
      }
    } else {
      ElMessage.error(res.message || '执行失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '执行失败')
  } finally {
    executing.value = false
  }
}

function csvEscape(value) {
  const text = value == null ? '' : String(value)
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
}

function exportQueryCsv() {
  const data = result.value
  if (!data || data.is_write || !Array.isArray(data.columns)) return
  const csv = [data.columns, ...(data.rows || [])]
    .map((row) => row.map(csvEscape).join(','))
    .join('\r\n')
  const blob = new Blob(['﻿', csv], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `${currentTable.value || 'query-result'}_query_result.csv`
  link.click()
  URL.revokeObjectURL(url)
}

function triggerCsvImport() {
  if (!currentConnId.value || !currentTable.value) return
  csvFileInput.value?.click()
}

async function onCsvFileSelected(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file) return
  try {
    const targetConnection = currentConn.value?.name || currentConnId.value
    const message = [
      `文件：${file.name}`,
      `导入位置：${targetConnection} / ${currentTable.value}`,
      '',
      '自增/生成字段（如 id）由目标库重新生成，不使用文件中的值。',
      '其他字段按 INSERT 导入；如主键或唯一键重复，整批回滚。',
      '',
      '确认开始导入？',
    ].join('\n')
    await ElMessageBox.confirm(message, '确认导入数据', {
      type: 'warning',
      width: 'min(520px, calc(100vw - 32px))',
      confirmButtonText: '确认导入',
      cancelButtonText: '取消',
      customClass: 'db-table-note-import-confirm',
    })
  } catch {
    return
  }
  importing.value = true
  try {
    const res = await importQueryCsv(currentConnId.value, currentTable.value, file)
    if (res.code === 0) {
      const ignored = res.data?.ignored_generated_columns || []
      const generatedTip = ignored.length ? `；已忽略自增/生成字段：${ignored.join('、')}` : ''
      ElMessage.success(`导入成功，共 ${res.data?.imported ?? 0} 行${generatedTip}`)
    } else {
      ElMessage.error(res.message || '导入失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '导入失败')
  } finally {
    importing.value = false
  }
}

function clearResult() {
  result.value = null
  resultCurrentRow.value = null
  copiedRowIndex.value = null
}

onMounted(async () => {
  await loadConnections()
  if (connections.value.length) {
    currentConnId.value = connections.value[0].id
    prevConnId.value = currentConnId.value
    await loadTables()
  }
})
</script>

<style scoped>
.db-table-note-page {
  width: 100%;
}

:global(.db-table-note-import-confirm .el-message-box__message) {
  white-space: pre-line;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.layout {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 520px;
}

.top-area {
  display: flex;
  gap: 16px;
  align-items: stretch;
}

.left-panel {
  width: 360px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.conn-row {
  display: flex;
  gap: 8px;
  align-items: center;
}

.table-search {
  width: 100%;
}

.table-list {
  flex: 1;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  padding: 6px;
  overflow-y: auto;
  max-height: 560px;
  box-sizing: border-box;
  background: var(--el-fill-color-blank);
}

.table-item {
  padding: 8px 10px;
  border-radius: 6px;
  border-left: 3px solid transparent;
  transition: background-color 0.15s, border-color 0.15s;
}

.table-item:hover {
  background: var(--el-color-primary-light-9);
  border-left-color: var(--el-color-primary-light-3);
}

.table-item.is-active {
  background: var(--el-color-primary-light-8);
  border-left-color: var(--el-color-primary);
}

.table-row {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  cursor: pointer;
}

.expand-arrow {
  flex-shrink: 0;
  margin-top: 4px;
  font-size: 14px;
  color: var(--el-text-color-secondary);
  cursor: pointer;
  transition: transform 0.15s, color 0.15s;
}

.expand-arrow:hover {
  color: var(--el-color-primary);
}

.table-main {
  flex: 1;
  min-width: 0;
}

.table-name {
  font-family: 'SF Mono', 'JetBrains Mono', Consolas, Menlo, monospace;
  font-size: 13px;
  font-weight: 600;
  color: var(--el-color-primary);
  display: flex;
  align-items: center;
  gap: 6px;
  word-break: break-all;
  line-height: 1.5;
}

.table-item.is-active .table-name {
  color: var(--el-color-primary-dark-2);
}

.table-comment {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-top: 4px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
  overflow: hidden;
}

.comment-icon {
  flex-shrink: 0;
  font-size: 13px;
  color: var(--el-text-color-placeholder);
}

.comment-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-style: italic;
  color: var(--el-text-color-regular);
}

.note-edit-icon {
  flex-shrink: 0;
  margin-left: auto;
  font-size: 13px;
  color: var(--el-text-color-placeholder);
  cursor: pointer;
  opacity: 0;
  transition: opacity 0.15s, color 0.15s;
}

.table-item:hover .note-edit-icon {
  opacity: 1;
}

.note-edit-icon:hover {
  color: var(--el-color-primary);
}

.table-fields {
  margin-top: 8px;
  padding: 8px;
  border-radius: 6px;
  background: var(--el-fill-color-light);
}

.fields-mini-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 6px;
}

.fields-mini-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--el-text-color-regular);
}

.fields-search {
  margin-bottom: 6px;
}

.field-item {
  margin-bottom: 4px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 4px;
  background: var(--el-fill-color-blank);
}

.field-item:last-child {
  margin-bottom: 0;
}

.field-head {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 8px;
  cursor: pointer;
  transition: background-color 0.15s;
}

.field-head:hover {
  background: var(--el-color-primary-light-9);
}

.field-name {
  flex-shrink: 0;
  max-width: 130px;
  font-family: 'SF Mono', 'JetBrains Mono', Consolas, Menlo, monospace;
  font-size: 12px;
  font-weight: 600;
  color: var(--el-text-color-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.field-comment {
  flex: 1;
  min-width: 0;
  font-size: 12px;
  color: var(--el-text-color-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.field-arrow {
  flex-shrink: 0;
  font-size: 12px;
  color: var(--el-text-color-placeholder);
  transition: transform 0.15s, color 0.15s;
}

.field-arrow.is-open {
  color: var(--el-color-primary);
}

.field-edit {
  padding: 6px 8px 8px;
  border-top: 1px dashed var(--el-border-color-lighter);
}

.field-edit :deep(.el-textarea__inner) {
  font-size: 12px;
  line-height: 1.6;
}

/* 显示数据库注释时置灰，与字段名右侧的注释颜色一致；手动注释保持默认色 */
.field-edit .is-db-comment :deep(.el-textarea__inner) {
  color: var(--el-text-color-secondary);
}

.right-panel {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.note-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.note-head-left {
  display: flex;
  align-items: baseline;
  gap: 10px;
  min-width: 0;
}

.note-title {
  font-size: 16px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.note-comment {
  font-size: 13px;
  color: var(--el-text-color-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.panel-label {
  font-size: 13px;
  color: var(--el-text-color-regular);
  margin: 6px 0 4px;
}

.note-actions {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}

/* 单层可编辑高亮：编辑区自身滚动，编辑与高亮同层，失焦/输入不切换、不丢滚动位置 */
.sql-editor {
  height: 560px;
  padding: 10px 12px 40px;
  box-sizing: border-box;
  border: 1px solid var(--el-border-color);
  border-radius: 4px;
  background: #fff;
  overflow: auto;
  font-family: 'SF Mono', 'JetBrains Mono', Consolas, Menlo, monospace;
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
  overflow-wrap: break-word;
  word-break: normal;
  tab-size: 4;
  color: var(--el-text-color-primary);
  caret-color: #000;
  outline: none;
}

.sql-editor:focus {
  border-color: var(--el-color-primary);
}

.sql-editor:empty::before {
  content: attr(data-placeholder);
  color: var(--el-text-color-placeholder);
}

.sql-editor :deep(.sql-kw) {
  color: #d63384;
  font-weight: 600;
}

.sql-editor :deep(.sql-str) {
  color: #0a3069;
}

.sql-editor :deep(.sql-num) {
  color: #953800;
}

.sql-editor :deep(.sql-cmt) {
  color: #6e7781;
  font-style: italic;
}

.sql-highlight :deep(.sql-kw) {
  color: #d63384;
  font-weight: 600;
}

.sql-highlight :deep(.sql-str) {
  color: #0a3069;
}

.sql-highlight :deep(.sql-num) {
  color: #953800;
}

.sql-highlight :deep(.sql-cmt) {
  color: #6e7781;
  font-style: italic;
}

.note-dialog-table {
  font-family: 'SF Mono', 'JetBrains Mono', Consolas, Menlo, monospace;
  font-size: 13px;
  font-weight: 600;
  color: var(--el-color-primary);
  margin-bottom: 10px;
}

.result-area {
  width: 100%;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  padding: 10px 12px;
  box-sizing: border-box;
}

.result-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}

.result-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.result-meta {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.cell-with-copy {
  display: flex;
  align-items: center;
  gap: 6px;
}

.cell-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
  min-width: 0;
}

.cell-copy-icon {
  flex-shrink: 0;
  font-size: 14px;
  color: #909399;
  cursor: pointer;
}

.cell-copy-icon:hover {
  color: #409eff;
}

/* 最近复制操作所在行：淡蓝底标记，便于回头定位 */
:deep(.el-table .row-copied > td) {
  background-color: #ecf5ff !important;
}
</style>
