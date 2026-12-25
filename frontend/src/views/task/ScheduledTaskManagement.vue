<template>
  <div class="task-scheduled-page">
    <el-card shadow="never">
      <template #header>
        <header class="card-head">
          <span class="card-title">定时任务</span>
        </header>
      </template>
      <p class="page-hint">
        配置基于标准 5 段 Cron；启用后由系统调度进程按表达式触发。
        文件任务须在 stdout 最后一行返回 JSON：
        <code>{"success": true}</code> 或
        <code>{"success": false, "message": "失败原因"}</code>（失败时 message 必填）；测试套任务会复用巡检报告并返回套级结果。
      </p>

      <el-empty
        v-if="showEmptyHint"
        description="暂无定时任务"
        :image-size="72"
      >
        <el-button type="primary" @click="openCreateDialog">新建任务</el-button>
        <p class="empty-sub">列表将展示已创建的任务；请先新建一条任务。</p>
      </el-empty>

      <template v-else>
        <div class="list-toolbar">
          <el-input
            v-model="taskSearchKeyword"
            clearable
            placeholder="搜索任务名称、编码、说明、Cron、执行文件…"
            class="task-search-input"
            :prefix-icon="Search"
          />
          <el-button type="primary" @click="openCreateDialog">新建任务</el-button>
        </div>
        <el-table
          v-loading="loading"
          :data="filteredList"
          border
          stripe
          class="task-table"
          style="width: 100%"
        >
        <template #empty>
          <el-empty description="无匹配任务" :image-size="56" />
        </template>
        <el-table-column prop="id" label="ID" width="70" />
        <el-table-column prop="task_name" label="任务名称" min-width="130" show-overflow-tooltip />
        <el-table-column prop="task_code" label="任务编码" min-width="120" show-overflow-tooltip />
        <el-table-column prop="cron_expression" label="Cron" min-width="120" show-overflow-tooltip />
        <el-table-column label="执行对象" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="(row.execution_type || 'file') === 'file'">
              文件：{{ row.task_file_name || '—' }}
            </span>
            <span v-else-if="row.execution_type === 'suite'">
              测试套：{{ (row.suites || []).map((suite) => suite.suite_name || suite.suite_id).join('、') || row.suite_name || row.suite_id || '—' }}
            </span>
            <span v-else>—</span>
          </template>
        </el-table-column>
        <el-table-column prop="description" label="说明" min-width="140" show-overflow-tooltip />
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag :type="row.status === 1 ? 'success' : 'info'">
              {{ row.status === 1 ? '启用' : '停用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="last_run_time" label="最近执行" min-width="170" show-overflow-tooltip />
        <el-table-column label="任务结果" min-width="220">
          <template #default="{ row }">
            <div class="run-result-cell">
              <el-tag v-if="row.is_running === true" type="warning" size="small">运行中</el-tag>
              <el-tag v-else-if="row.last_run_success === true" type="success" size="small">成功</el-tag>
              <el-tag v-else-if="row.last_run_success === false" type="danger" size="small">失败</el-tag>
              <span v-else class="run-result-muted">未执行</span>
              <span
                v-if="row.last_run_message"
                class="run-result-msg"
                :title="row.last_run_message"
              >
                {{ row.last_run_message }}
              </span>
              <el-button
                v-if="row.last_run_success != null"
                link
                type="primary"
                size="small"
                class="run-result-detail-btn"
                @click="openRunLogsDialog(row)"
              >
                日志
              </el-button>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="380" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" size="small" @click="openEditDialog(row)">编辑</el-button>
            <el-button
              size="small"
              type="success"
              plain
              :loading="runningTaskId === row.id"
              :disabled="runNowRowDisabled(row)"
              @click="runTaskNow(row)"
            >
              立即运行
            </el-button>
            <el-button
              size="small"
              :type="row.status === 1 ? 'warning' : 'success'"
              @click="toggleStatus(row)"
            >
              {{ row.status === 1 ? '停用' : '启用' }}
            </el-button>
            <el-button
              type="danger"
              size="small"
              :disabled="row.status === 1"
              @click="onDelete(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      </template>
    </el-card>

    <el-dialog
      v-model="dialogVisible"
      :title="editingId ? '编辑定时任务' : '新建定时任务'"
      width="640px"
      destroy-on-close
      @closed="onDialogClosed"
    >
      <el-form ref="formRef" :model="form" :rules="rules" label-width="100px">
        <el-form-item label="执行类型" prop="execution_type">
          <el-radio-group v-model="form.execution_type" @change="onExecutionTypeChange">
            <el-radio label="file">文件</el-radio>
            <el-radio label="suite">测试套</el-radio>
            <el-radio label="other">其他</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item
          v-if="form.execution_type === 'file'"
          label="执行文件"
          prop="task_file_name"
        >
          <div ref="filePickerRoot" class="file-picker-root">
            <el-input
              v-model="fileSearchKeyword"
              clearable
              placeholder="搜索文件名"
              class="file-search"
              @focus="filePickerVisible = true"
              @click.stop="filePickerVisible = true"
            />
            <div v-if="filePickerVisible" v-loading="taskFilesLoading" class="file-list-wrap" @click.stop>
              <el-empty
                v-if="!taskFilesLoading && displayedTaskFiles.length === 0"
                description="无匹配文件"
                :image-size="48"
              />
              <el-scrollbar v-else max-height="220px">
                <el-radio-group
                  v-model="form.task_file_name"
                  class="file-radio-group"
                  @change="onFileSelected"
                >
                  <div v-for="name in displayedTaskFiles" :key="name" class="file-row">
                    <el-radio :label="name">{{ name }}</el-radio>
                  </div>
                </el-radio-group>
              </el-scrollbar>
              <p v-if="fileListHint" class="file-list-hint">{{ fileListHint }}</p>
            </div>
          </div>
        </el-form-item>
        <el-form-item v-if="form.execution_type === 'suite'" label="测试套" prop="suite_ids">
          <el-select
            v-model="form.suite_ids"
            multiple
            collapse-tags
            collapse-tags-tooltip
            v-loading="suitesLoading"
            placeholder="按选择顺序依次执行，可选择多个测试套"
            style="width: 100%"
            @change="formRef?.validateField('suite_ids')"
          >
            <el-option
              v-for="suite in suitesCache"
              :key="suite.id"
              :label="`${suite.name}（${suite.case_count || 0} 个用例）`"
              :value="suite.id"
            />
          </el-select>
          <p v-if="form.suite_ids.length" class="form-hint">执行顺序（按选择顺序）：{{ form.suite_ids.map(suiteName).join(' → ') }}</p>
          <p v-if="!suitesLoading && suitesCache.length === 0" class="form-hint">
            暂无已保存的测试套，请先在“巡检用例库”创建并保存。
          </p>
        </el-form-item>
        <el-form-item v-if="form.execution_type === 'suite'" label="写入授权">
          <div>
            <el-checkbox v-model="form.allow_business_writes">允许执行 SAVE_ENABLED 用例的业务写入</el-checkbox>
            <p class="form-hint">定时任务无人值守；若测试套包含写入用例，需明确授权后才能创建或保存。</p>
          </div>
        </el-form-item>
        <el-form-item v-if="form.execution_type === 'suite'" label="结果通知">
          <div style="width: 100%">
            <el-select
              v-model="form.notification_robot_id"
              clearable
              placeholder="不发送通知，或选择一个机器人"
              style="width: 100%"
            >
              <el-option
                v-for="robot in notificationRobots"
                :key="robot.id"
                :label="robot.name"
                :value="robot.id"
              />
            </el-select>
            <p class="form-hint">选择后，测试套每次执行成功或失败都会向该机器人发送结果；机器人凭据由后端配置管理。</p>
            <p v-if="!robotsLoading && notificationRobots.length === 0" class="form-hint">尚未配置可用机器人，请先在后端 page_config.json 配置。</p>
          </div>
        </el-form-item>
        <el-form-item label="任务名称" prop="task_name">
          <el-input v-model="form.task_name" placeholder="展示名称" />
        </el-form-item>
        <el-form-item label="任务编码" prop="task_code">
          <el-input
            v-model="form.task_code"
            placeholder="唯一英文标识，如 nightly_sync"
            :disabled="!!editingId"
          />
        </el-form-item>
        <el-form-item label="执行计划" required>
          <el-radio-group v-model="form.schedule_mode" @change="onModeChange" class="mode-row">
            <el-radio label="daily">每天</el-radio>
            <el-radio label="weekly">每周</el-radio>
            <el-radio label="monthly">每月</el-radio>
            <el-radio label="custom">自定义 Cron</el-radio>
          </el-radio-group>
          <div v-if="form.schedule_mode === 'custom'" class="sub-block">
            <el-input
              v-model="form.custom_cron"
              placeholder="5 段，以空格分隔，如：30 9 * * *"
            />
            <p class="form-hint">格式：分 时 日 月 周；* 表示任意。示例 0 2 * * * 表示每天 2:00。</p>
          </div>
          <div v-else class="sub-block time-grid">
            <el-time-picker
              v-model="form.timeValue"
              format="HH:mm"
              value-format="HH:mm"
              placeholder="选择时刻"
            />
            <el-select
              v-if="form.schedule_mode === 'weekly'"
              v-model="form.weekday"
              placeholder="星期"
              style="width: 120px; margin-left: 12px"
            >
              <el-option
                v-for="w in weekOptions"
                :key="w.value"
                :label="w.label"
                :value="w.value"
              />
            </el-select>
            <el-input-number
              v-if="form.schedule_mode === 'monthly'"
              v-model="form.monthDay"
              :min="1"
              :max="31"
              controls-position="right"
              class="mday"
            />
            <span v-if="form.schedule_mode === 'monthly'" class="mday-lbl">号</span>
          </div>
        </el-form-item>
        <el-form-item label="说明" prop="description">
          <el-input v-model="form.description" type="textarea" :rows="2" placeholder="选填" />
        </el-form-item>
        <el-form-item v-if="!editingId" label="状态" prop="status">
          <el-radio-group v-model="form.status">
            <el-radio :label="1">启用</el-radio>
            <el-radio :label="0">停用</el-radio>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitForm">确定</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="runLogsVisible"
      :title="runLogDetailView ? `执行详情 - ${runLogsTaskName}` : `执行日志 - ${runLogsTaskName}`"
      width="720px"
      destroy-on-close
      @closed="onRunLogsDialogClosed"
    >
      <!-- 列表视图 -->
      <div v-if="!runLogDetailView" v-loading="runLogsLoading">
        <el-empty v-if="!runLogsLoading && runLogs.length === 0" description="暂无执行记录" :image-size="72" />
        <template v-else>
          <el-table :data="runLogs" border stripe style="width: 100%">
            <el-table-column prop="start_time" label="执行时间" min-width="170" show-overflow-tooltip />
            <el-table-column label="触发方式" width="100">
              <template #default="{ row }">
                {{ row.trigger_type === 'cron' ? '定时调度' : '立即运行' }}
              </template>
            </el-table-column>
            <el-table-column label="执行时长" width="120">
              <template #default="{ row }">
                {{ formatDuration(row.duration_ms) }}
              </template>
            </el-table-column>
            <el-table-column label="结果" width="80">
              <template #default="{ row }">
                <el-tag :type="row.success ? 'success' : 'danger'" size="small">
                  {{ row.success ? '成功' : '失败' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="90" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click="openRunLogDetail(row)">
                  详情
                </el-button>
              </template>
            </el-table-column>
          </el-table>
          <div class="list-pagination">
            <el-pagination
              v-model:current-page="runLogsPage"
              v-model:page-size="runLogsPageSize"
              :page-sizes="runLogsPageSizes"
              :total="runLogsTotal"
              layout="total, sizes, prev, pager, next, jumper"
              background
              @size-change="onRunLogsPageSizeChange"
              @current-change="onRunLogsPageChange"
            />
          </div>
        </template>
      </div>
      <!-- 详情视图：复用结果弹窗的展示结构 -->
      <div v-else class="run-result-body">
        <div class="run-result-head">
          <el-tag :type="runResultView.success ? 'success' : 'danger'" size="large">
            {{ runResultView.success ? 'true · 成功' : 'false · 失败' }}
          </el-tag>
          <span v-if="runResultView.taskName" class="run-result-task-name">{{ runResultView.taskName }}</span>
        </div>
        <p class="run-result-message">
          <span class="run-result-label">返回说明：</span>{{ runResultView.message || '—' }}
        </p>
        <template v-if="runResultView.suiteResults.length">
          <p class="run-result-section-title">测试套执行结果（{{ runResultView.suiteResults.length }} 个）</p>
          <div v-for="suite in runResultView.suiteResults" :key="suite.suite_id" class="scheduled-suite-result">
            <div class="suite-case-head">
              <el-tag size="small" :type="suite.success ? 'success' : 'danger'">{{ suite.success ? '成功' : '失败' }}</el-tag>
              <strong>{{ suite.order }}. {{ suite.suite_name || suite.suite_id }}</strong>
              <span>{{ suite.message }}</span>
            </div>
            <div v-if="suite.results?.length" class="suite-case-list">
              <div v-for="item in suite.results" :key="item.run_id || item.case_key" class="suite-case-item">
                <div class="suite-case-head">
                  <el-tag size="small" :type="item.status === 'passed' ? 'success' : item.status === 'failed' ? 'danger' : 'info'">
                    {{ item.status === 'passed' ? '通过' : item.status === 'failed' ? '失败' : '跳过' }}
                  </el-tag>
                  <span class="suite-case-name">{{ item.name || item.case_key }}</span>
                  <el-button v-if="item.run_id" link type="primary" size="small" :loading="caseReportLoading" :disabled="caseReportLoading" @click="toggleCaseReport(item)">
                    {{ selectedCaseReport?.run_id === item.run_id ? '收起步骤' : '查看步骤/截图' }}
                  </el-button>
                </div>
                <div v-if="item.message" class="suite-case-message">{{ item.message }}</div>
              </div>
            </div>
          </div>
        </template>
        <template v-if="runResultView.metaText">
          <p class="run-result-section-title">
            运行环境
            <el-button link type="primary" size="small" @click="toggleRunResultSection('meta')">
              {{ runResultSections.meta ? '收起' : '展开' }}
            </el-button>
          </p>
          <pre v-show="runResultSections.meta" class="run-result-pre">{{ runResultView.metaText }}</pre>
        </template>
        <template v-if="runResultView.successMsgs.length">
          <p class="run-result-section-title">
            成功消息（{{ countTextLines(runResultView.successMsgs.join('\n')) }} 行）
            <el-button link type="primary" size="small" @click="toggleRunResultSection('successMsgs')">
              {{ runResultSections.successMsgs ? '收起' : '展开' }}
            </el-button>
          </p>
          <pre v-show="runResultSections.successMsgs" class="run-result-pre">{{ runResultView.successMsgs.join('\n') }}</pre>
        </template>
        <template v-if="runResultView.failMsgs.length">
          <p class="run-result-section-title">
            失败消息（{{ countTextLines(runResultView.failMsgs.join('\n')) }} 行）
            <el-button link type="primary" size="small" @click="toggleRunResultSection('failMsgs')">
              {{ runResultSections.failMsgs ? '收起' : '展开' }}
            </el-button>
          </p>
          <pre v-show="runResultSections.failMsgs" class="run-result-pre run-result-pre-err">{{ runResultView.failMsgs.join('\n') }}</pre>
        </template>
        <template v-if="runResultView.caseResults.length">
          <p class="run-result-section-title">
            测试套用例报告（{{ runResultView.caseResults.length }} 个）
          </p>
          <div class="suite-case-list">
            <div v-for="item in runResultView.caseResults" :key="item.run_id || item.case_key" class="suite-case-item">
              <div class="suite-case-head">
                <el-tag
                  size="small"
                  :type="item.status === 'passed' ? 'success' : item.status === 'failed' ? 'danger' : 'info'"
                >
                  {{ item.status === 'passed' ? '通过' : item.status === 'failed' ? '失败' : '跳过' }}
                </el-tag>
                <span class="suite-case-name">{{ item.name || item.case_key }}</span>
                <el-button
                  v-if="item.run_id"
                  link
                  type="primary"
                  size="small"
                  :loading="caseReportLoading"
                  :disabled="caseReportLoading"
                  @click="toggleCaseReport(item)"
                >
                  {{ selectedCaseReport?.run_id === item.run_id ? '收起步骤' : '查看步骤/截图' }}
                </el-button>
              </div>
              <div v-if="item.message" class="suite-case-message">{{ item.message }}</div>
            </div>
          </div>
        </template>
        <div v-if="selectedCaseReport" class="suite-case-report">
          <div class="suite-case-report-title">
            {{ selectedCaseReport.name || selectedCaseReport.case_key }} · 执行步骤
          </div>
          <div v-if="selectedCaseReport.steps?.length" class="suite-step-list">
            <div
              v-for="(step, index) in selectedCaseReport.steps"
              :key="step.seq || index"
              class="suite-step-row"
              :class="{ failed: step.status === 'failed' }"
            >
              <span class="suite-step-seq">{{ step.seq || index + 1 }}</span>
              <div class="suite-step-content">
                <div class="suite-step-text">{{ step.text }}</div>
                <div v-if="step.detail" class="suite-step-detail">{{ step.detail }}</div>
              </div>
              <el-tag size="small" :type="step.status === 'failed' ? 'danger' : 'success'">
                {{ step.status === 'failed' ? '失败' : '成功' }}
              </el-tag>
            </div>
          </div>
          <el-empty v-else description="该用例没有步骤记录" :image-size="48" />
          <template v-if="caseReportShotUrl">
            <p class="run-result-section-title">失败现场截图</p>
            <el-image
              :src="caseReportShotUrl"
              :preview-src-list="[caseReportShotUrl]"
              fit="contain"
              class="suite-case-shot"
            />
          </template>
        </div>
        <template v-if="runResultView.stdout">
          <p class="run-result-section-title">
            标准输出（{{ countTextLines(runResultView.stdout) }} 行）
            <el-button link type="primary" size="small" @click="toggleRunResultSection('stdout')">
              {{ runResultSections.stdout ? '收起' : '展开' }}
            </el-button>
          </p>
          <pre v-show="runResultSections.stdout" class="run-result-pre">{{ runResultView.stdout }}</pre>
        </template>
        <template v-if="runResultView.stderr">
          <p class="run-result-section-title">
            标准错误（{{ countTextLines(runResultView.stderr) }} 行）
            <el-button link type="primary" size="small" @click="toggleRunResultSection('stderr')">
              {{ runResultSections.stderr ? '收起' : '展开' }}
            </el-button>
          </p>
          <pre v-show="runResultSections.stderr" class="run-result-pre run-result-pre-err">{{ runResultView.stderr }}</pre>
        </template>
      </div>
      <template #footer>
        <el-button v-if="runLogDetailView" @click="runLogDetailView = false">返回</el-button>
        <el-button type="primary" @click="runLogsVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted, onUnmounted, computed, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Search } from '@element-plus/icons-vue'
import { requestWithToken } from '../../common/request.js'
import {
  fetchScheduledTaskList,
  fetchTaskFileNames,
  fetchTaskNotificationRobots,
  fetchTaskRunLogs,
  createScheduledTask,
  updateScheduledTask,
  setScheduledTaskStatus,
  deleteScheduledTask,
  runScheduledTaskNow,
} from '../../api/task/scheduledTask.js'
import { fetchCaseRun, fetchSuites } from '../../api/patrol/index.js'

const TASK_FILE_DISPLAY_LIMIT = 100

const weekOptions = [
  { value: 1, label: '周一' },
  { value: 2, label: '周二' },
  { value: 3, label: '周三' },
  { value: 4, label: '周四' },
  { value: 5, label: '周五' },
  { value: 6, label: '周六' },
  { value: 0, label: '周日' },
]

const loading = ref(false)
const list = ref([])
/** 列表关键词（前端过滤，不请求接口） */
const taskSearchKeyword = ref('')
const dialogVisible = ref(false)
const saving = ref(false)
const editingId = ref(null)
const formRef = ref(null)
/** 正在「立即运行」的任务 id，用于按钮 loading */
const runningTaskId = ref(null)
const runResultView = reactive({
  success: false,
  taskName: '',
  message: '',
  metaText: '',
  successMsgs: [],
  failMsgs: [],
  caseResults: [],
  suiteResults: [],
  stdout: '',
  stderr: '',
})
/** 详情视图各 section 是否展开（默认折叠，避免大文本撑爆弹窗） */
const runResultSections = reactive({
  meta: false,
  successMsgs: false,
  failMsgs: false,
  stdout: false,
  stderr: false,
})
const selectedCaseReport = ref(null)
const caseReportLoading = ref(false)
const caseReportShotUrl = ref('')

const runLogsVisible = ref(false)
const runLogsLoading = ref(false)
const runLogs = ref([])
const runLogsTaskName = ref('')
const runLogsTaskId = ref(null)
/** 日志弹窗当前是否处于「详情」视图（false-列表视图） */
const runLogDetailView = ref(false)
/** 日志分页 */
const runLogsPage = ref(1)
const runLogsPageSize = ref(10)
const runLogsTotal = ref(0)
const runLogsPageSizes = [10, 20, 50, 100]

const showEmptyHint = computed(() => !loading.value && list.value.length === 0)

function rowMatchesTaskSearch(row) {
  const kw = (taskSearchKeyword.value || '').trim().toLowerCase()
  if (!kw) return true
  const parts = [
    row.id,
    row.task_name,
    row.task_code,
    row.description,
    row.cron_expression,
    row.task_file_name,
    row.suite_name,
    row.execution_type,
    row.last_run_time,
    row.last_run_message,
    row.last_run_success,
  ]
    .filter(Boolean)
    .map((x) => String(x).toLowerCase())
  return parts.some((s) => s.includes(kw))
}

const filteredList = computed(() => list.value.filter((row) => rowMatchesTaskSearch(row)))

const form = reactive({
  execution_type: 'file',
  task_file_name: '',
  suite_ids: [],
  allow_business_writes: false,
  notification_robot_id: '',
  task_name: '',
  task_code: '',
  description: '',
  schedule_mode: 'daily',
  timeValue: '09:00',
  weekday: 1,
  monthDay: 1,
  custom_cron: '0 0 * * *',
  status: 1,
})

/** 接口返回的 task_file 目录下全量文件名（前端缓存，搜索在本地过滤） */
const taskFilesCache = ref([])
const taskFilesLoading = ref(false)
const fileSearchKeyword = ref('')
const filePickerVisible = ref(false)
const filePickerRoot = ref(null)
const suitesCache = ref([])
const suitesLoading = ref(false)
const notificationRobots = ref([])
const robotsLoading = ref(false)

const rules = {
  task_name: [{ required: true, message: '请输入任务名称', trigger: 'blur' }],
  task_code: [{ required: true, message: '请输入任务编码', trigger: 'blur' }],
  task_file_name: [
    {
      validator(_rule, value, callback) {
        if (form.execution_type !== 'file') {
          callback()
          return
        }
        if (!value || !String(value).trim()) {
          callback(new Error('请选择执行文件'))
          return
        }
        callback()
      },
      trigger: 'change',
    },
  ],
  suite_ids: [
    {
      validator(_rule, value, callback) {
        if (form.execution_type !== 'suite' || (Array.isArray(value) && value.length > 0)) {
          callback()
          return
        }
        callback(new Error('至少选择一个测试套'))
      },
      trigger: 'change',
    },
  ],
}

const filteredTaskFiles = computed(() => {
  const kw = (fileSearchKeyword.value || '').trim().toLowerCase()
  const all = taskFilesCache.value
  if (!kw) return all
  return all.filter((n) => String(n).toLowerCase().includes(kw))
})

const displayedTaskFiles = computed(() => {
  const filtered = filteredTaskFiles.value
  let names = filtered.slice(0, TASK_FILE_DISPLAY_LIMIT)
  const sel = String(form.task_file_name || '')
  if (sel && form.execution_type === 'file' && !names.includes(sel)) {
    names = [sel, ...names].slice(0, TASK_FILE_DISPLAY_LIMIT)
  }
  return names
})

const fileListHint = computed(() => {
  const total = filteredTaskFiles.value.length
  if (total <= TASK_FILE_DISPLAY_LIMIT) return ''
  return `共 ${total} 个匹配，仅展示前 ${TASK_FILE_DISPLAY_LIMIT} 个，请缩小搜索范围`
})

const expectedCron = computed(() => {
  if (form.schedule_mode === 'custom') {
    return (form.custom_cron || '').trim()
  }
  const t = String(form.timeValue || '0:0')
  const [hStr, mStr] = t.split(':')
  const hour = parseInt(hStr, 10) || 0
  const minute = parseInt(mStr, 10) || 0
  if (form.schedule_mode === 'daily') {
    return `${minute} ${hour} * * *`
  }
  if (form.schedule_mode === 'weekly') {
    return `${minute} ${hour} * * ${form.weekday}`
  }
  if (form.schedule_mode === 'monthly') {
    const d = Math.min(31, Math.max(1, Number(form.monthDay) || 1))
    return `${minute} ${hour} ${d} * *`
  }
  return '0 0 * * *'
})

/** 是否为 Cron 段中的纯数字（用于每天/每周/每月可视化，不含步长、范围等复杂语法） */
function isPlainCronInt(part, min, max) {
  const s = String(part ?? '').trim()
  if (!/^\d+$/.test(s)) return false
  const n = parseInt(s, 10)
  return n >= min && n <= max
}

function parseCronToForm(expr) {
  const trimmed = String(expr || '').trim()
  const parts = trimmed.split(/\s+/)
  if (parts.length !== 5) {
    form.schedule_mode = 'custom'
    form.custom_cron = trimmed || '0 0 * * *'
    return
  }
  const [a, b, c, d, e] = parts

  if (c === '*' && d === '*' && e === '*' && isPlainCronInt(a, 0, 59) && isPlainCronInt(b, 0, 23)) {
    const minute = parseInt(a, 10)
    const hour = parseInt(b, 10)
    form.timeValue = `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`
    form.schedule_mode = 'daily'
    return
  }
  if (
    c === '*' &&
    d === '*' &&
    e !== '*' &&
    isPlainCronInt(a, 0, 59) &&
    isPlainCronInt(b, 0, 23) &&
    isPlainCronInt(e, 0, 6)
  ) {
    const minute = parseInt(a, 10)
    const hour = parseInt(b, 10)
    form.timeValue = `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`
    form.schedule_mode = 'weekly'
    form.weekday = parseInt(e, 10)
    return
  }
  if (
    c !== '*' &&
    d === '*' &&
    e === '*' &&
    isPlainCronInt(a, 0, 59) &&
    isPlainCronInt(b, 0, 23) &&
    isPlainCronInt(c, 1, 31)
  ) {
    const minute = parseInt(a, 10)
    const hour = parseInt(b, 10)
    const dom = parseInt(c, 10)
    form.timeValue = `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`
    form.schedule_mode = 'monthly'
    form.monthDay = dom
    return
  }
  form.schedule_mode = 'custom'
  form.custom_cron = trimmed || '0 0 * * *'
}

function resetForm() {
  editingId.value = null
  form.execution_type = 'file'
  form.task_file_name = ''
  form.suite_ids = []
  form.allow_business_writes = false
  form.notification_robot_id = ''
  form.task_name = ''
  form.task_code = ''
  form.description = ''
  form.schedule_mode = 'daily'
  form.timeValue = '09:00'
  form.weekday = 1
  form.monthDay = 1
  form.custom_cron = '0 0 * * *'
  form.status = 1
  fileSearchKeyword.value = ''
  filePickerVisible.value = false
}

function onExecutionTypeChange() {
  if (form.execution_type !== 'file') {
    form.task_file_name = ''
    fileSearchKeyword.value = ''
    filePickerVisible.value = false
  } else {
    loadTaskFilesIntoCache()
    formRef.value?.validateField('task_file_name')
  }
  if (form.execution_type !== 'suite') {
    form.suite_ids = []
    form.allow_business_writes = false
    form.notification_robot_id = ''
  } else {
    loadSuitesIntoCache()
    loadNotificationRobots()
    formRef.value?.validateField('suite_ids')
  }
}

async function loadNotificationRobots() {
  robotsLoading.value = true
  try {
    const res = await fetchTaskNotificationRobots()
    notificationRobots.value = res.code === 0 && Array.isArray(res.data) ? res.data : []
  } catch {
    notificationRobots.value = []
  } finally {
    robotsLoading.value = false
  }
}

async function loadSuitesIntoCache() {
  suitesLoading.value = true
  try {
    const res = await fetchSuites()
    suitesCache.value = res.code === 0 && Array.isArray(res.data) ? res.data : []
  } catch {
    suitesCache.value = []
  } finally {
    suitesLoading.value = false
  }
}

async function loadTaskFilesIntoCache() {
  taskFilesLoading.value = true
  try {
    const res = await fetchTaskFileNames()
    if (res.code === 0 && Array.isArray(res.data)) {
      taskFilesCache.value = res.data.map((x) => String(x))
    } else {
      taskFilesCache.value = []
    }
  } catch {
    taskFilesCache.value = []
  } finally {
    taskFilesLoading.value = false
  }
}

function suiteName(suiteId) {
  const suite = suitesCache.value.find((item) => String(item.id) === String(suiteId))
  return suite?.name || String(suiteId)
}

function onFileSelected() {
  filePickerVisible.value = false
  formRef.value?.validateField('task_file_name')
}

function onDocumentClick(event) {
  if (filePickerVisible.value && !filePickerRoot.value?.contains(event.target)) {
    filePickerVisible.value = false
  }
}

watch(
  () => dialogVisible.value,
  (visible) => {
    if (!visible) return
    if (form.execution_type === 'file') loadTaskFilesIntoCache()
    if (form.execution_type === 'suite') {
      loadSuitesIntoCache()
      loadNotificationRobots()
    }
  },
)

function onModeChange() {
  if (form.schedule_mode === 'custom' && !form.custom_cron) {
    form.custom_cron = '0 0 * * *'
  }
}

function onDialogClosed() {
  formRef.value?.resetFields()
  resetForm()
}

function openCreateDialog() {
  editingId.value = null
  resetForm()
  dialogVisible.value = true
}

function openEditDialog(row) {
  resetForm()
  editingId.value = row.id
  form.execution_type = ['file', 'suite', 'other'].includes(row.execution_type) ? row.execution_type : 'file'
  form.task_file_name = row.task_file_name || ''
  form.suite_ids = Array.isArray(row.suite_ids) && row.suite_ids.length ? [...row.suite_ids] : (row.suite_id ? [row.suite_id] : [])
  form.allow_business_writes = Boolean(row.allow_business_writes)
  form.notification_robot_id = row.notification_robot_id || ''
  form.task_name = row.task_name
  form.task_code = row.task_code
  form.description = row.description || ''
  parseCronToForm(row.cron_expression)
  dialogVisible.value = true
}

async function loadList() {
  loading.value = true
  try {
    const res = await fetchScheduledTaskList()
    list.value = res.code === 0 && Array.isArray(res.data) ? res.data : []
  } catch {
    list.value = []
  } finally {
    loading.value = false
  }
}

async function submitForm() {
  if (!formRef.value) return
  try {
    await formRef.value.validate()
  } catch {
    return
  }
  const cron = expectedCron.value
  const cronParts = String(cron).trim().split(/\s+/)
  if (cronParts.length !== 5) {
    ElMessage.error('请填写合法的 5 段 Cron（空格分隔）')
    return
  }
  saving.value = true
  try {
    const payload = {
      task_name: form.task_name.trim(),
      task_code: form.task_code.trim(),
      description: form.description.trim(),
      cron_expression: cron,
      execution_type: form.execution_type,
      task_file_name: form.execution_type === 'file' ? String(form.task_file_name || '').trim() : '',
      suite_ids: form.execution_type === 'suite' ? [...form.suite_ids] : [],
      allow_business_writes: form.execution_type === 'suite' && form.allow_business_writes,
      notification_robot_id: form.execution_type === 'suite' ? form.notification_robot_id : '',
    }
    let res
    if (editingId.value) {
      res = await updateScheduledTask(editingId.value, {
        task_name: payload.task_name,
        description: payload.description,
        cron_expression: payload.cron_expression,
        execution_type: payload.execution_type,
        task_file_name: payload.task_file_name,
        suite_ids: payload.suite_ids,
        allow_business_writes: payload.allow_business_writes,
        notification_robot_id: payload.notification_robot_id,
      })
    } else {
      res = await createScheduledTask({ ...payload, status: form.status })
    }
    if (res.code === 0) {
      ElMessage.success(res.message || '保存成功')
      dialogVisible.value = false
      await loadList()
    } else {
      ElMessage.error(res.message || '保存失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    saving.value = false
  }
}

function isRunNowDisabled(row) {
  const type = row.execution_type || 'file'
  if (type === 'other') return true
  if (type === 'file' && !(row.task_file_name || '').trim()) return true
  if (type === 'suite' && !(Array.isArray(row.suite_ids) ? row.suite_ids.length : row.suite_id)) return true
  if (row.is_running === true) return true
  return false
}

function runNowRowDisabled(row) {
  if (isRunNowDisabled(row)) return true
  if (runningTaskId.value !== null && runningTaskId.value !== row.id) return true
  return false
}

function _asMsgList(value) {
  if (Array.isArray(value)) {
    return value.map((x) => String(x).trim()).filter(Boolean)
  }
  if (typeof value === 'string') {
    const s = value.trim()
    return s ? [s] : []
  }
  return []
}

function fillRunResultView(row, runResult) {
  const rr = runResult || {
    success: row.last_run_success,
    message: row.last_run_message,
    detail: row.last_run_detail,
  }
  const d = rr.detail && typeof rr.detail === 'object' ? rr.detail : row.last_run_detail || {}
  const tr = d.task_result && typeof d.task_result === 'object' ? d.task_result : null
  runResultView.success = tr?.success === true || rr.success === true
  runResultView.taskName = row.task_name || ''
  runResultView.message = tr?.message || rr.message || row.last_run_message || ''
  const meta = [
    d.command != null && `命令：${JSON.stringify(d.command)}`,
    d.cwd && `工作目录：${d.cwd}`,
    d.script_path && `脚本：${d.script_path}`,
    d.expected_path && `期望路径：${d.expected_path}`,
    d.returncode != null && `退出码：${d.returncode}`,
  ].filter(Boolean)
  runResultView.metaText = meta.join('\n')
  runResultView.successMsgs = _asMsgList(d.success_msgs)
  runResultView.failMsgs = _asMsgList(d.fail_msgs)
  runResultView.suiteResults = Array.isArray(d.suites) ? d.suites : []
  runResultView.caseResults = runResultView.suiteResults.length ? [] : (Array.isArray(d.results) ? d.results : [])
  clearCaseReport()
  runResultView.stdout = String(d.stdout || '').trim()
  runResultView.stderr = String(d.stderr || '').trim()
  // 每次切换到详情视图，重置各 section 为折叠
  Object.keys(runResultSections).forEach((k) => { runResultSections[k] = false })
}

function clearCaseReport() {
  if (caseReportShotUrl.value) URL.revokeObjectURL(caseReportShotUrl.value)
  caseReportShotUrl.value = ''
  selectedCaseReport.value = null
}

async function toggleCaseReport(item) {
  if (!item?.run_id || !item?.case_key) return
  if (selectedCaseReport.value?.run_id === item.run_id) {
    clearCaseReport()
    return
  }

  clearCaseReport()
  caseReportLoading.value = true
  try {
    const res = await fetchCaseRun(item.case_key, item.run_id)
    if (res.code !== 0) {
      ElMessage.error(res.message || '读取用例步骤报告失败')
      return
    }
    selectedCaseReport.value = res.data
    if (res.data.screenshot_url) {
      const shot = await requestWithToken(res.data.screenshot_url)
      if (shot.ok) caseReportShotUrl.value = URL.createObjectURL(await shot.blob())
    }
  } catch (e) {
    ElMessage.error(e.message || '读取用例步骤报告失败')
  } finally {
    caseReportLoading.value = false
  }
}

function toggleRunResultSection(key) {
  runResultSections[key] = !runResultSections[key]
}

function countTextLines(text) {
  if (!text) return 0
  return String(text).split('\n').length
}

function formatDuration(durationMs) {
  const ms = Number(durationMs) || 0
  if (ms < 1000) return `${ms}ms`
  const seconds = ms / 1000
  if (seconds < 60) return `${seconds.toFixed(1)}s`
  const minutes = Math.floor(seconds / 60)
  const remain = Math.round(seconds % 60)
  return `${minutes}m${remain}s`
}

async function loadRunLogs() {
  runLogsLoading.value = true
  try {
    const res = await fetchTaskRunLogs(runLogsTaskId.value, {
      page: runLogsPage.value,
      page_size: runLogsPageSize.value,
    })
    if (res.code === 0 && res.data && typeof res.data === 'object' && Array.isArray(res.data.list)) {
      runLogs.value = res.data.list
      runLogsTotal.value = res.data.total || 0
    } else {
      runLogs.value = []
      runLogsTotal.value = 0
    }
  } catch {
    runLogs.value = []
    runLogsTotal.value = 0
  } finally {
    runLogsLoading.value = false
  }
}

async function openRunLogsDialog(row) {
  runLogsTaskName.value = row.task_name || ''
  runLogsTaskId.value = row.id
  runLogDetailView.value = false
  runLogsPage.value = 1
  runLogsVisible.value = true
  await loadRunLogs()
}

function onRunLogsPageChange() {
  loadRunLogs()
}

function onRunLogsPageSizeChange() {
  runLogsPage.value = 1
  loadRunLogs()
}

function onRunLogsDialogClosed() {
  runLogs.value = []
  runLogsTaskName.value = ''
  runLogsTaskId.value = null
  runLogDetailView.value = false
  runLogsPage.value = 1
  runLogsPageSize.value = 10
  runLogsTotal.value = 0
  clearCaseReport()
  runResultView.caseResults = []
}

async function openNotificationLinkedRun() {
  const params = new URLSearchParams(window.location.search)
  const taskId = Number(params.get('task_id'))
  const runLogId = Number(params.get('run_log_id'))
  if (!Number.isInteger(taskId) || taskId <= 0 || !Number.isInteger(runLogId) || runLogId <= 0) {
    await loadList()
    return
  }

  await loadList()
  const task = list.value.find((item) => Number(item.id) === taskId)
  if (!task) {
    ElMessage.warning('找不到该定时任务，或当前账号无权查看')
    return
  }

  try {
    const res = await fetchTaskRunLogs(taskId, { log_id: runLogId })
    if (res.code !== 0 || !res.data || typeof res.data !== 'object') {
      ElMessage.warning(res.message || '该次执行详情不存在')
      return
    }
    runLogsTaskName.value = task.task_name || ''
    runLogsTaskId.value = taskId
    fillRunResultView(task, {
      success: res.data.success,
      message: res.data.message,
      detail: res.data.detail,
    })
    runLogDetailView.value = true
    runLogsVisible.value = true
  } catch (e) {
    ElMessage.error(e.message || '读取执行详情失败')
  }
}

function openRunLogDetail(runLog) {
  // 在日志弹窗内切换到详情视图，不再新开结果弹窗
  fillRunResultView(
    {
      task_name: runLogsTaskName.value,
      last_run_success: runLog.success,
      last_run_message: runLog.message,
      last_run_detail: runLog.detail,
    },
    {
      success: runLog.success,
      message: runLog.message,
      detail: runLog.detail,
    },
  )
  runLogDetailView.value = true
}

async function runTaskNow(row) {
  if (runningTaskId.value !== null) return
  runningTaskId.value = row.id
  try {
    const res = await runScheduledTaskNow(row.id)
    if (res.code !== 0) {
      ElMessage.error(res.message || '请求失败')
      return
    }
    ElMessage.success(res.message || '已开始执行')
    await loadList()
    startRunPolling(row.id)
  } catch (e) {
    ElMessage.error(e.message || '请求失败')
  } finally {
    runningTaskId.value = null
  }
}

/** 立即运行后轮询刷新，直到任务运行结束（is_running=false） */
function startRunPolling(taskId) {
  let attempts = 0
  const MAX_ATTEMPTS = 200 // 约 200 * 2s = 400s，超出则停止轮询
  const timer = setInterval(async () => {
    attempts += 1
    if (attempts > MAX_ATTEMPTS) {
      clearInterval(timer)
      return
    }
    try {
      await loadList()
      const row = list.value.find((x) => x.id === taskId)
      if (!row || row.is_running !== true) {
        clearInterval(timer)
      }
    } catch {
      clearInterval(timer)
    }
  }, 2000)
}

async function toggleStatus(row) {
  const next = row.status === 1 ? 0 : 1
  const tip = next === 0 ? '确定停用该任务？' : '确定启用该任务？'
  try {
    await ElMessageBox.confirm(tip, '提示', { type: 'warning' })
  } catch {
    return
  }
  try {
    const res = await setScheduledTaskStatus(row.id, next)
    if (res.code === 0) {
      ElMessage.success('已更新')
      await loadList()
    } else {
      ElMessage.error(res.message || '操作失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '操作失败')
  }
}

async function onDelete(row) {
  try {
    await ElMessageBox.confirm(
      `确定删除任务「${row.task_name}」？删除后不可恢复。`,
      '删除',
      { type: 'warning', confirmButtonText: '删除', confirmButtonClass: 'el-button--danger' },
    )
  } catch {
    return
  }
  try {
    const res = await deleteScheduledTask(row.id)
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

onMounted(() => {
  const params = new URLSearchParams(window.location.search)
  if (params.has('task_id') && params.has('run_log_id')) {
    openNotificationLinkedRun()
  } else {
    loadList()
  }
  document.addEventListener('click', onDocumentClick)
})

onUnmounted(() => {
  document.removeEventListener('click', onDocumentClick)
  clearCaseReport()
})
</script>

<style scoped>
.task-scheduled-page {
  width: 100%;
}

.list-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  margin-bottom: 14px;
}

.task-search-input {
  flex: 1;
  min-width: 200px;
  max-width: 420px;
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

.page-hint code {
  font-size: 12px;
  padding: 1px 4px;
  border-radius: 4px;
  background: var(--el-fill-color-light);
  color: var(--el-text-color-primary);
}

.task-table {
  margin-top: 0;
}

.empty-sub {
  margin: 8px 0 0;
  font-size: 13px;
  color: var(--el-text-color-secondary);
}

.form-hint {
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--el-text-color-secondary);
  line-height: 1.5;
}

.mode-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
}

.sub-block {
  margin-top: 12px;
  width: 100%;
}

.time-grid {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
}

.mday {
  width: 120px;
  margin-left: 12px;
}

.mday-lbl {
  margin-left: 6px;
  color: var(--el-text-color-secondary);
  font-size: 14px;
}

.file-picker-root {
  width: 100%;
}

.file-search {
  width: 100%;
}

.file-list-wrap {
  width: 100%;
  margin-top: 8px;
  border: 1px solid var(--el-border-color);
  border-radius: 4px;
  padding: 8px 10px;
  background: var(--el-fill-color-blank);
}

.file-radio-group {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 0;
}

.file-row {
  width: 100%;
  padding: 2px 0;
}

.file-list-hint {
  margin: 8px 0 0;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.run-result-cell {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  line-height: 1.4;
}

.run-result-msg {
  flex: 1;
  min-width: 0;
  font-size: 12px;
  color: var(--el-text-color-regular);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.run-result-muted {
  font-size: 12px;
  color: var(--el-text-color-placeholder);
}

.run-result-detail-btn {
  padding: 0 4px;
}

.run-result-head {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}

.run-result-task-name {
  font-weight: 600;
  color: var(--el-text-color-primary);
  min-width: 0;
  overflow-wrap: anywhere;
}

.run-result-message {
  margin: 0 0 16px;
  font-size: 14px;
  line-height: 1.6;
  color: var(--el-text-color-regular);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.run-result-label {
  color: var(--el-text-color-secondary);
  margin-right: 4px;
}

.scheduled-suite-result { margin: 0 0 12px; padding: 10px; border: 1px solid var(--el-border-color-lighter); border-radius: 6px; }
.scheduled-suite-result > .suite-case-head > span { color: var(--el-text-color-secondary); overflow-wrap: anywhere; }
.suite-case-list { display: flex; flex-direction: column; gap: 8px; margin-bottom: 12px; }
.suite-case-item { padding: 9px 11px; border: 1px solid var(--el-border-color-lighter); border-radius: 6px; }
.suite-case-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.suite-case-name { flex: 1; min-width: 180px; font-weight: 600; overflow-wrap: anywhere; }
.suite-case-message { margin: 6px 0 0; color: var(--el-text-color-regular); white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word; }
.suite-case-report { margin: 10px 0 16px; padding: 10px; border: 1px solid var(--el-border-color-lighter); border-radius: 6px; }
.suite-case-report-title { margin-bottom: 8px; font-weight: 600; }
.suite-step-list { border: 1px solid var(--el-border-color-lighter); border-radius: 6px; overflow: hidden; }
.suite-step-row { display: grid; grid-template-columns: 28px minmax(0, 1fr) auto; gap: 8px; align-items: start; padding: 7px 10px; border-bottom: 1px solid var(--el-border-color-lighter); font-size: 12px; }
.suite-step-row:last-child { border-bottom: 0; }
.suite-step-row.failed { background: var(--el-color-danger-light-9); }
.suite-step-seq { color: var(--el-text-color-secondary); font-family: monospace; }
.suite-step-content { min-width: 0; }
.suite-step-text, .suite-step-detail { white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word; }
.suite-step-detail { margin-top: 3px; color: var(--el-color-danger); font-size: 11px; }
.suite-case-shot { width: 100%; max-height: 420px; margin-bottom: 10px; }

.run-result-section-title {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0 0 6px;
  font-size: 13px;
  font-weight: 600;
  color: var(--el-text-color-secondary);
}

.run-result-body {
  max-height: 60vh;
  overflow: auto;
}

.run-result-pre {
  margin: 0 0 14px;
  padding: 10px 12px;
  max-height: 300px;
  overflow: auto;
  font-size: 12px;
  line-height: 1.5;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
  background: var(--el-fill-color-light);
  border-radius: 6px;
  border: 1px solid var(--el-border-color-lighter);
}

.run-result-pre-err {
  color: var(--el-color-danger);
}

.list-pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: 14px;
  min-width: 0;
}

/* 弹窗宽度有限时允许分页控件换行，避免“共 N 条”和每页条数被截断 */
.list-pagination :deep(.el-pagination) {
  flex-wrap: wrap;
  justify-content: flex-end;
  row-gap: 8px;
  max-width: 100%;
}

.list-pagination :deep(.el-pagination__total),
.list-pagination :deep(.el-pagination__sizes),
.list-pagination :deep(.el-pagination__jump) {
  white-space: nowrap;
  flex-shrink: 0;
}
</style>
