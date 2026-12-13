<template>
  <div class="case-gen-page">
    <el-card shadow="never" header="AI 生成用例">
      <el-form label-width="90px">
        <el-form-item label="草稿名称">
          <el-input v-model="form.name" maxlength="128" show-word-limit placeholder="不填则取需求第一行，同名草稿会被覆盖" />
        </el-form-item>
        <el-form-item label="需求内容">
          <el-input
            v-model="form.requirement"
            type="textarea"
            :rows="12"
            maxlength="20000"
            show-word-limit
            placeholder="粘贴需求文本。生成结果保存为草稿，确认后再转为正式用例。"
          />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="generating" :disabled="!form.requirement.trim()" @click="onAnalyze">
            开始分析
          </el-button>
          <span class="hint">长需求会分段生成，通常需要数分钟。关闭页面后任务仍会在后台完成，可稍后在草稿列表中查看。</span>
        </el-form-item>
      </el-form>

      <el-alert
        v-if="job && job.status === 'running'"
        :title="`正在生成：${job.stage}${job.detail ? '（' + job.detail + '）' : ''}`"
        type="info"
        :closable="false"
        show-icon
        class="result-alert"
      />

      <el-alert
        v-if="lastResult"
        :title="`草稿「${lastResult.case_name}」已生成：${lastResult.requirement_count} 条需求，${lastResult.point_count} 个测试点，${lastResult.case_count} 条用例`"
        type="success"
        :closable="false"
        show-icon
        class="result-alert"
      />
      <el-alert
        v-if="lastResult && lastResult.issues.length"
        title="自检发现以下问题，请人工确认"
        type="warning"
        :closable="false"
        show-icon
        class="result-alert"
      >
        <ul class="issue-list">
          <li v-for="(issue, idx) in lastResult.issues" :key="idx">{{ issue }}</li>
        </ul>
      </el-alert>
    </el-card>


    <el-card v-if="analysis" shadow="never" header="需求分析结果（待确认）" class="draft-card">
      <p class="hint">
        已按功能模块归并需求并做需求质检。点击模块查看该模块的需求和问题，全部问题处理后才会生成测试点和用例。
      </p>

      <div class="module-tree">
        <div class="module-parent" :class="{ active: activeModule === '' }" @click="activeModule = ''">
          <b>全部</b>
          <span class="count">{{ analysis.reqs.length }} 条需求 · {{ analysis.issues.length }} 个问题</span>
        </div>
        <div v-for="p in analysis.module_tree" :key="p.parent" class="module-group">
          <div
            class="module-parent"
            :class="{ active: activeModule === moduleKey(p.parent, '') }"
            @click="activeModule = moduleKey(p.parent, '')"
          >
            <b>{{ p.parent }}</b>
            <span class="count">{{ p.count }} 条需求 · {{ analysis.issues.filter((i) => i.parent_module === p.parent).length }} 个问题</span>
          </div>
          <div class="module-children">
            <el-tag
              v-for="c in p.children"
              :key="c.child"
              :type="activeModule === moduleKey(p.parent, c.child) ? 'primary' : 'info'"
              :effect="activeModule === moduleKey(p.parent, c.child) ? 'dark' : 'plain'"
              class="child-tag"
              @click="activeModule = moduleKey(p.parent, c.child)"
            >
              {{ c.child }}（{{ c.req_ids.length }}）
              <span v-if="analysis.issues.filter((i) => i.parent_module === p.parent && i.child_module === c.child).length">
                · {{ analysis.issues.filter((i) => i.parent_module === p.parent && i.child_module === c.child).length }} 问题
              </span>
            </el-tag>
          </div>
        </div>
      </div>

      <h4 class="issue-title">
        {{ activeModule ? `「${activeModule.replace('||', ' / ')}」` : '全部' }}：
        需求 {{ visibleReqs().length }} 条，质检问题 {{ visibleIssues().length }} 条
        <span v-if="visibleIssues().length" class="hint">（本模块未处理 {{ unresolvedInModule() }} 条）</span>
      </h4>

      <div class="req-section-title">需求原文（{{ visibleReqs().length }} 条，点击展开看原文）</div>
      <el-collapse class="req-collapse">
        <el-collapse-item v-for="r in visibleReqs()" :key="r.req_id" :name="r.req_id">
          <template #title>
            <span class="req-id">{{ r.req_id }}</span>
            <span class="req-path">{{ r.parent_module }} / {{ r.child_module }}</span>
            <span class="req-title">{{ r.title }}</span>
          </template>
          <div class="req-block-label">需求原文</div>
          <div v-if="r.text" class="req-text">{{ r.text }}</div>
          <div v-else class="hint">没有摘录原文，请点击「编辑这条需求」补充。</div>
          <template v-if="r.rules && r.rules.length">
            <div class="req-block-label ai-label">
              <el-tag size="small" type="warning" effect="plain">AI 归纳</el-tag>
              由 AI 根据原文整理，措辞可能与原文不同，以原文为准
            </div>
            <ul class="req-rules ai-rules">
              <li v-for="(rule, idx) in r.rules" :key="idx">{{ rule }}</li>
            </ul>
          </template>
        </el-collapse-item>
      </el-collapse>

      <div v-if="!visibleIssues().length" class="hint no-issue">本模块未发现需求问题</div>
      <div v-for="i in visibleIssues()" :key="i.issue_id" class="issue-card">
        <div class="issue-head">
          <el-tag :type="i.kind === '矛盾' ? 'danger' : 'warning'" size="small">{{ i.kind }}</el-tag>
          <b>{{ i.issue_id }}</b>
          <span class="issue-req">涉及需求：{{ i.req_ids.join('、') || '—' }}</span>
        </div>
        <div class="issue-summary">
          <el-tag v-if="i.pattern_code" size="small" type="info" effect="plain">{{ i.pattern_code }}</el-tag>
          {{ i.summary }}
        </div>
        <div v-if="i.suggestion" class="issue-suggestion">建议：{{ i.suggestion }}</div>
        <el-alert
          v-if="i.needs_review"
          title="涉及的需求已被修改，请重新确认这条问题是否仍然成立"
          type="warning"
          :closable="false"
          show-icon
          class="review-alert"
        />
        <el-collapse class="issue-req-collapse">
          <el-collapse-item v-for="rid in i.req_ids" :key="rid" :name="rid">
            <template #title>
              <span class="req-id">{{ rid }}</span>
              <template v-if="reqById(rid)">
                <span class="req-path">{{ reqById(rid).parent_module }} / {{ reqById(rid).child_module }}</span>
                <span class="req-title">{{ reqById(rid).title }}</span>
              </template>
              <span v-else class="req-title">未找到对应需求</span>
            </template>
            <template v-if="reqById(rid)">
              <div class="req-block-label">需求原文</div>
              <div v-if="reqById(rid).text" class="req-text">{{ reqById(rid).text }}</div>
              <div v-else class="hint">没有摘录原文，请点下方「编辑这条需求」补充。</div>
              <template v-if="reqById(rid).rules && reqById(rid).rules.length">
                <div class="req-block-label ai-label">
                  <el-tag size="small" type="warning" effect="plain">AI 归纳</el-tag>
                  由 AI 根据原文整理，措辞可能与原文不同，以原文为准
                </div>
                <ul class="req-rules ai-rules">
                  <li v-for="(rule, idx) in reqById(rid).rules" :key="idx">{{ rule }}</li>
                </ul>
              </template>
              <div class="req-actions">
                <el-button link type="primary" size="small" @click="openReqEdit(reqById(rid))">编辑这条需求</el-button>
              </div>
            </template>
          </el-collapse-item>
        </el-collapse>
        <template v-if="i.auto_skipped">
          <div class="auto-skip">
            <el-tag type="success" size="small">按模式 {{ i.pattern_code }} 自动处理</el-tag>
            <el-button link type="primary" size="small" @click="onUndo(i)">撤销，让它重新出现</el-button>
          </div>
        </template>
        <div v-else class="decision-row">
          <el-radio-group :model-value="decisions[i.issue_id]" size="small" @change="(v) => onDecide(i.issue_id, v)">
            <el-radio-button v-for="d in ISSUE_DECISIONS" :key="d" :value="d">{{ DECISION_LABEL[d] }}</el-radio-button>
          </el-radio-group>
          <span class="hint">{{ DECISION_HINT[decisions[i.issue_id]] || '请选择处理方式' }}</span>
        </div>
      </div>

      <el-dialog v-model="reqEditVisible" title="编辑需求" width="680px">
        <el-form label-width="70px">
          <el-form-item label="需求编号">
            <span>{{ reqEditForm.req_id }}</span>
          </el-form-item>
          <el-form-item label="标题">
            <el-input v-model="reqEditForm.title" maxlength="200" show-word-limit />
          </el-form-item>
          <el-form-item label="原文">
            <el-input v-model="reqEditForm.text" type="textarea" :rows="6" placeholder="需求文档中的原文，以文档为准" />
          </el-form-item>
          <el-form-item label="AI 归纳">
            <el-input
              v-model="reqEditForm.rulesText"
              type="textarea"
              :rows="4"
              placeholder="每行一条。这是 AI 对原文的整理，可删改；保存后即按你修改的内容为准"
            />
          </el-form-item>
        </el-form>
        <p class="hint">保存后，涉及该需求的质检问题会重新标记为「需复核」，需要重新确认。</p>
        <template #footer>
          <el-button @click="reqEditVisible = false">取消</el-button>
          <el-button type="primary" :loading="reqEditSaving" @click="saveReqEdit">保存</el-button>
        </template>
      </el-dialog>

      <div class="confirm-bar">
        <span class="hint">
          {{ unresolvedCount() ? `全部还有 ${unresolvedCount()} 条未处理` : '所有问题已处理' }}
        </span>
        <el-button type="primary" :loading="confirming" :disabled="unresolvedCount() > 0" @click="onConfirm">
          确认需求，生成测试点和用例
        </el-button>
      </div>
    </el-card>

    <el-card shadow="never" header="草稿用例" class="draft-card">
      <el-table v-loading="loading" :data="drafts" stripe>
        <el-table-column prop="id" label="ID" width="80" />
        <el-table-column prop="case_name" label="草稿名称" min-width="220" show-overflow-tooltip />
        <el-table-column prop="creator" label="创建人" width="140" />
        <el-table-column prop="update_time" label="更新时间" width="180" />
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="onOpenDraft(row)">查看用例</el-button>
            <el-button link type="primary" @click="onPromote(row)">转为正式</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-card v-if="currentDraft" shadow="never" class="draft-card">
      <template #header>
        <div class="card-header">
          <span>「{{ currentDraft.case_name }}」的用例（{{ cases.length }} 条）</span>
          <el-button link @click="currentDraft = null">收起</el-button>
        </div>
      </template>
      <el-table v-loading="casesLoading" :data="cases" stripe size="small">
        <el-table-column prop="group" label="模块 / 需求" min-width="180" show-overflow-tooltip />
        <el-table-column label="优先级" width="80">
          <template #default="{ row }">P{{ row.priority }}</template>
        </el-table-column>
        <el-table-column prop="type" label="类型" width="80" />
        <el-table-column prop="title" label="用例标题" min-width="220" show-overflow-tooltip />
        <el-table-column label="操作" width="160" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
            <el-button link type="primary" @click="openRewrite(row)">AI 重写</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="editVisible" title="编辑用例" width="640px">
      <CaseForm v-model="editForm" />
      <template #footer>
        <el-button @click="editVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveEdit">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="rewriteVisible" title="AI 局部重写" width="720px">
      <el-input
        v-model="rewriteInstruction"
        type="textarea"
        :rows="3"
        maxlength="500"
        show-word-limit
        placeholder="写清楚要改什么，例如：步骤要写具体按钮名称；预期结果改成可判定的提示文案"
      />
      <div class="rewrite-action">
        <el-button type="primary" :loading="rewriting" :disabled="!rewriteInstruction.trim()" @click="runRewrite">
          生成建议
        </el-button>
        <span class="hint">建议只是预览，不会直接保存</span>
      </div>

      <div v-if="rewriteResult" class="compare">
        <div class="compare-col">
          <h4>原用例</h4>
          <CaseView :value="rewriteTarget" />
        </div>
        <div class="compare-col">
          <h4>建议</h4>
          <CaseView :value="rewriteResult.proposed" />
          <el-alert
            v-if="rewriteResult.issues.length"
            :title="rewriteResult.issues.join('；')"
            type="warning"
            :closable="false"
            show-icon
            class="result-alert"
          />
        </div>
      </div>

      <template #footer>
        <el-button @click="rewriteVisible = false">关闭</el-button>
        <el-button type="primary" :disabled="!rewriteResult" :loading="saving" @click="acceptRewrite">
          采用建议并保存
        </el-button>
      </template>
    </el-dialog>

    <el-card shadow="never" header="修正记录" class="draft-card">
      <p class="hint">
        记录生成中的错误和正确写法。之后生成时，这些修正会作为约束注入提示词，避免同类错误再次出现。
      </p>
      <el-form :model="correction" label-width="90px">
        <el-form-item label="问题类型">
          <el-select v-model="correction.issue_type" placeholder="选择问题类型" style="width: 240px">
            <el-option v-for="t in ISSUE_TYPES" :key="t" :label="t" :value="t" />
          </el-select>
        </el-form-item>
        <el-form-item label="错误写法">
          <el-input v-model="correction.original_text" type="textarea" :rows="2" maxlength="500" show-word-limit />
        </el-form-item>
        <el-form-item label="正确写法">
          <el-input v-model="correction.corrected_text" type="textarea" :rows="2" maxlength="500" show-word-limit />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="correction.note" maxlength="512" placeholder="可选，说明为什么这样改" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="savingCorrection" @click="onSaveCorrection">保存修正</el-button>
        </el-form-item>
      </el-form>

      <el-table :data="corrections" stripe size="small" class="correction-table">
        <el-table-column prop="issue_type" label="问题类型" width="130" />
        <el-table-column prop="original_text" label="错误写法" min-width="200" show-overflow-tooltip />
        <el-table-column prop="corrected_text" label="正确写法" min-width="200" show-overflow-tooltip />
        <el-table-column prop="note" label="备注" width="160" show-overflow-tooltip />
        <el-table-column prop="create_time" label="记录时间" width="180" />
      </el-table>
    </el-card>

    <el-card shadow="never" header="问题模式库" class="draft-card">
      <p class="hint">
        同类问题按模式归并。同一模式需人工确认至少 3 次、且来自 2 份以上不同文档，才会自动处理；矛盾类问题永远询问。
      </p>
      <el-table :data="patterns" stripe size="small">
        <el-table-column prop="code" label="编号" width="90" />
        <el-table-column prop="kind" label="类别" width="130" />
        <el-table-column prop="description" label="模式" min-width="220" show-overflow-tooltip />
        <el-table-column label="级别" width="110">
          <template #default="{ row }">
            <el-tag :type="row.level === 'auto' ? 'success' : 'info'" size="small">
              {{ row.level === 'auto' ? '自动忽略' : '询问' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="confirm_count" label="确认次数" width="90" />
        <el-table-column prop="doc_count" label="文档数" width="80" />
        <el-table-column prop="revoke_count" label="撤销次数" width="90" />
      </el-table>
    </el-card>
  </div>
</template>

<script>
import { defineComponent, h } from 'vue'

/** 只读展示一条用例 */
const CaseView = defineComponent({
  props: { value: { type: Object, default: null } },
  setup(props) {
    return () => {
      const v = props.value || {}
      const section = (label, items) => h('div', { class: 'case-section' }, [
        h('div', { class: 'case-label' }, label),
        ...(items && items.length
          ? items.map((t, i) => h('div', { class: 'case-line' }, `${i + 1}. ${t}`))
          : [h('div', { class: 'case-line empty' }, '（无）')]),
      ])
      return h('div', { class: 'case-view' }, [
        h('div', { class: 'case-title' }, `P${v.priority || ''} ${v.type ? '[' + v.type + '] ' : ''}${v.title || ''}`),
        section('前置条件', v.preconditions),
        section('操作步骤', v.steps),
        section('预期结果', v.expect ? [v.expect] : []),
      ])
    }
  },
})

/** 用例编辑表单（字段与后端 validate_fields 一致） */
const CaseForm = defineComponent({
  props: { modelValue: { type: Object, required: true } },
  emits: ['update:modelValue'],
  setup(props, { emit }) {
    const linesText = (key, label, hint) => h('el-form-item', { label }, [
      h('el-input', {
        type: 'textarea',
        rows: 3,
        placeholder: hint,
        modelValue: (props.modelValue[key] || []).join('\n'),
        'onUpdate:modelValue': (text) => emit('update:modelValue', {
          ...props.modelValue,
          [key]: text.split('\n').map((x) => x.trim()).filter(Boolean),
        }),
      }),
    ])
    return () => h('el-form', { labelWidth: '90px' }, [
      h('el-form-item', { label: '用例标题' }, [
        h('el-input', {
          modelValue: props.modelValue.title,
          maxlength: 200,
          'onUpdate:modelValue': (v) => emit('update:modelValue', { ...props.modelValue, title: v }),
        }),
      ]),
      h('el-form-item', { label: '优先级' }, [
        h('el-select', {
          modelValue: props.modelValue.priority,
          style: 'width: 140px',
          'onUpdate:modelValue': (v) => emit('update:modelValue', { ...props.modelValue, priority: v }),
        }, [1, 2, 3].map((p) => h('el-option', { key: p, label: `P${p}`, value: p }))),
      ]),
      h('el-form-item', { label: '类型' }, [
        h('el-input', {
          modelValue: props.modelValue.type,
          maxlength: 20,
          placeholder: '如 功能、边界、异常',
          'onUpdate:modelValue': (v) => emit('update:modelValue', { ...props.modelValue, type: v }),
        }),
      ]),
      linesText('preconditions', '前置条件', '每行一条'),
      linesText('steps', '操作步骤', '每行一步，至少一步'),
      h('el-form-item', { label: '预期结果' }, [
        h('el-input', {
          type: 'textarea',
          rows: 2,
          modelValue: props.modelValue.expect,
          'onUpdate:modelValue': (v) => emit('update:modelValue', { ...props.modelValue, expect: v }),
        }),
      ]),
    ])
  },
})

export default { components: { CaseView, CaseForm } }
</script>

<script setup>
import { onMounted, onUnmounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  generateDraft,
  fetchDraftList,
  promoteDraft,
  addCorrection,
  fetchCorrections,
  fetchDraftCases,
  saveDraftCase,
  rewriteDraftCase,
  fetchJobStatus,
  analyzeRequirement,
  fetchAnalysis,
  saveAnalysisDecisions,
  updateAnalysisRequirement,
  confirmAnalysis,
  fetchPatterns,
} from '../../api/case_gen/caseGen.js'

const ISSUE_TYPES = ['预期结果不可判定', '步骤不具体', '遗漏需求规则', '重复用例', '测试点与需求不符', '其它']

const form = reactive({ name: '', requirement: '' })
const generating = ref(false)
const job = ref(null)  // { id, stage, detail, status, error, result }
const analysis = ref(null)  // 当前需求分析结果（待确认）
const decisions = reactive({})  // { Q1: '已修正' }
const confirming = ref(false)
const ISSUE_DECISIONS = ['已修正', '忽略', '确认无误']
// 「已修正」含义是「我已在需求文档里改过」，不是在这里改内容，文字上要说清楚
const DECISION_LABEL = { 已修正: '已在需求文档中修改', 忽略: '忽略', 确认无误: '确认无误' }
const DECISION_HINT = {
  已修正: '需求文档已改，请在上方「编辑这条需求」中同步修改，确保页面内容与文档一致',
  忽略: '本条不影响用例，之后会记住同类问题（后续版本生效）',
  确认无误: '问题存在但业务上可接受',
}
const reqEditVisible = ref(false)
const reqEditSaving = ref(false)
const reqEditForm = reactive({ req_id: '', title: '', text: '', rulesText: '' })

function openReqEdit(req) {
  reqEditForm.req_id = req.req_id
  reqEditForm.title = req.title || ''
  reqEditForm.text = req.text || ''
  reqEditForm.rulesText = (req.rules || []).join('\n')
  reqEditVisible.value = true
}

async function saveReqEdit() {
  if (!reqEditForm.title.trim()) return ElMessage.warning('标题不能为空')
  reqEditSaving.value = true
  try {
    const res = await updateAnalysisRequirement(analysis.value.analysis_id, reqEditForm.req_id, {
      title: reqEditForm.title,
      text: reqEditForm.text,
      rules: reqEditForm.rulesText.split('\n').map((x) => x.trim()).filter(Boolean),
    })
    if (res.code !== 0) return ElMessage.error(res.message || '保存失败')
    reqEditVisible.value = false
    ElMessage.success(res.message)
    await loadAnalysis(analysis.value.analysis_id)
  } catch (e) {
    ElMessage.error('保存失败：' + e.message)
  } finally {
    reqEditSaving.value = false
  }
}
const patterns = ref([])
const activeModule = ref('')  // 当前查看的模块：'' 表示全部；'parent' 或 'parent||child'
let pollTimer = null
let pollFails = 0
const loading = ref(false)
const drafts = ref([])
const lastResult = ref(null)

const currentDraft = ref(null)
const cases = ref([])
const casesLoading = ref(false)

const editVisible = ref(false)
const editForm = ref({})
const editingId = ref(null)
const saving = ref(false)

const rewriteVisible = ref(false)
const rewriteInstruction = ref('')
const rewriteTarget = ref(null)
const rewriteResult = ref(null)
const rewriting = ref(false)

const correction = reactive({ issue_type: '', original_text: '', corrected_text: '', note: '' })
const savingCorrection = ref(false)
const corrections = ref([])

function toForm(row) {
  return {
    title: row.title,
    priority: row.priority,
    type: row.type,
    preconditions: [...row.preconditions],
    steps: [...row.steps],
    expect: row.expect,
  }
}

async function loadDrafts() {
  loading.value = true
  try {
    const res = await fetchDraftList()
    if (res.code === 0) drafts.value = res.data || []
    else ElMessage.error(res.message || '加载草稿失败')
  } catch (e) {
    ElMessage.error('加载草稿失败：' + e.message)
  } finally {
    loading.value = false
  }
}

async function loadCorrections() {
  try {
    const res = await fetchCorrections()
    if (res.code === 0) corrections.value = res.data || []
  } catch (e) {
    ElMessage.error('加载修正记录失败：' + e.message)
  }
}

async function loadCases(draft) {
  casesLoading.value = true
  try {
    const res = await fetchDraftCases(draft.id)
    if (res.code === 0) cases.value = res.data || []
    else ElMessage.error(res.message || '加载用例失败')
  } catch (e) {
    ElMessage.error('加载用例失败：' + e.message)
  } finally {
    casesLoading.value = false
  }
}

async function onOpenDraft(row) {
  currentDraft.value = row
  await loadCases(row)
}

function stopPolling() {
  if (pollTimer) clearTimeout(pollTimer)
  pollTimer = null
}

function pollJob(jobId, kind, analysisId) {
  stopPolling()
  pollTimer = setTimeout(async () => {
    try {
      const res = await fetchJobStatus(jobId)
      pollFails = 0
      if (res.code !== 0) {
        generating.value = false
        job.value = null
        ElMessage.error(res.message || '查询进度失败')
        return
      }
      const d = res.data
      job.value = { id: jobId, ...d }
      if (d.status === 'running') return pollJob(jobId, kind, analysisId)
      generating.value = false
      job.value = null
      if (d.status === 'failed') {
        ElMessage.error(d.error || '执行失败')
        return
      }
      if (kind === 'analyze') {
        ElMessage.success('需求分析完成，请确认质检问题')
        await loadAnalysis(analysisId)
      } else {
        lastResult.value = d.result
        ElMessage.success('草稿已生成')
        await loadDrafts()
      }
    } catch (e) {
      pollFails += 1
      if (pollFails < 5) return pollJob(jobId, kind, analysisId)
      generating.value = false
      job.value = null
      ElMessage.error('查询进度失败，任务可能仍在后台运行：' + e.message)
    }
  }, 2000)
}

async function onAnalyze() {
  generating.value = true
  lastResult.value = null
  analysis.value = null
  pollFails = 0
  try {
    const res = await analyzeRequirement({ name: form.name, requirement: form.requirement })
    if (res.code !== 0) {
      generating.value = false
      ElMessage.error(res.message || '提交失败')
      return
    }
    job.value = { id: res.data.job_id, status: 'running', stage: '准备中', detail: '' }
    pollJob(res.data.job_id, 'analyze', res.data.analysis_id)
  } catch (e) {
    generating.value = false
    ElMessage.error('提交失败：' + e.message)
  }
}

async function loadAnalysis(analysisId) {
  const res = await fetchAnalysis(analysisId)
  if (res.code !== 0) return ElMessage.error(res.message || '加载分析结果失败')
  analysis.value = res.data
  for (const k of Object.keys(decisions)) delete decisions[k]
  for (const i of res.data.issues) decisions[i.issue_id] = i.decision || ''
}

async function onDecide(issueId, value) {
  decisions[issueId] = value
  try {
    const res = await saveAnalysisDecisions(analysis.value.analysis_id, { [issueId]: value })
    if (res.code !== 0) ElMessage.error(res.message || '保存失败')
    else analysis.value.pending_count = res.data.all_resolved ? 0 : analysis.value.pending_count
  } catch (e) {
    ElMessage.error('保存失败：' + e.message)
  }
}

function moduleKey(parent, child) {
  return child ? `${parent}||${child}` : parent
}

function matchModule(item, key) {
  if (!key) return true
  const [p, c] = key.split('||')
  if (item.parent_module !== p) return false
  if (c && item.child_module !== c) return false
  return true
}

const visibleReqs = () => (analysis.value ? analysis.value.reqs.filter((r) => matchModule(r, activeModule.value)) : [])
// 问题可能涉及其它模块的需求，所以按编号从全部需求中查找，不受模块筛选影响
const reqById = (rid) => (analysis.value ? analysis.value.reqs.find((r) => r.req_id === rid) : null)
const visibleIssues = () => (analysis.value ? analysis.value.issues.filter((i) => matchModule(i, activeModule.value)) : [])
const unresolvedInModule = () => visibleIssues().filter((i) => !ISSUE_DECISIONS.includes(decisions[i.issue_id])).length

async function onUndo(issue) {
  try {
    const res = await saveAnalysisDecisions(analysis.value.analysis_id, { [issue.issue_id]: '' })
    if (res.code !== 0) return ElMessage.error(res.message || '撤销失败')
    await loadAnalysis(analysis.value.analysis_id)
    await loadPatterns()
    ElMessage.success('已撤销，该模式降回询问')
  } catch (e) {
    ElMessage.error('撤销失败：' + e.message)
  }
}

async function loadPatterns() {
  try {
    const res = await fetchPatterns()
    if (res.code === 0) patterns.value = res.data || []
  } catch (e) {
    ElMessage.error('加载模式库失败：' + e.message)
  }
}

const unresolvedCount = () =>
  analysis.value ? analysis.value.issues.filter((i) => !ISSUE_DECISIONS.includes(decisions[i.issue_id])).length : 0

async function onConfirm() {
  if (unresolvedCount() > 0) return ElMessage.warning(`还有 ${unresolvedCount()} 条质检问题未处理`)
  confirming.value = true
  try {
    const res = await confirmAnalysis(analysis.value.analysis_id)
    if (res.code !== 0) return ElMessage.error(res.message || '确认失败')
    const jobId = res.data.job_id
    analysis.value = null
    generating.value = true
    job.value = { id: jobId, status: 'running', stage: '准备中', detail: '' }
    pollJob(jobId, 'generate')
  } catch (e) {
    ElMessage.error('确认失败：' + e.message)
  } finally {
    confirming.value = false
  }
}

async function onPromote(row) {
  try {
    await ElMessageBox.confirm(
      `将草稿「${row.case_name}」转为正式用例。若已存在同名正式用例，其节点会被覆盖。是否继续？`,
      '确认转为正式用例',
      { type: 'warning', confirmButtonText: '确认', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    const res = await promoteDraft(row.id)
    if (res.code === 0) {
      ElMessage.success(`已转为正式用例「${res.data.case_name}」`)
      if (currentDraft.value && currentDraft.value.id === row.id) currentDraft.value = null
      await loadDrafts()
    } else {
      ElMessage.error(res.message || '转换失败')
    }
  } catch (e) {
    ElMessage.error('转换失败：' + e.message)
  }
}

function openEdit(row) {
  editingId.value = row.id
  editForm.value = toForm(row)
  editVisible.value = true
}

async function saveEdit() {
  if (!editForm.value.title.trim()) return ElMessage.warning('用例标题不能为空')
  if (!editForm.value.steps.length) return ElMessage.warning('至少需要一个操作步骤')
  if (!editForm.value.expect.trim()) return ElMessage.warning('预期结果不能为空')
  saving.value = true
  try {
    const res = await saveDraftCase(currentDraft.value.id, editingId.value, editForm.value)
    if (res.code === 0) {
      ElMessage.success('已保存')
      editVisible.value = false
      await loadCases(currentDraft.value)
    } else {
      ElMessage.error(res.message || '保存失败')
    }
  } catch (e) {
    ElMessage.error('保存失败：' + e.message)
  } finally {
    saving.value = false
  }
}

function openRewrite(row) {
  editingId.value = row.id
  rewriteTarget.value = row
  rewriteInstruction.value = ''
  rewriteResult.value = null
  rewriteVisible.value = true
}

async function runRewrite() {
  rewriting.value = true
  rewriteResult.value = null
  try {
    const res = await rewriteDraftCase(currentDraft.value.id, editingId.value, rewriteInstruction.value)
    if (res.code === 0) rewriteResult.value = res.data
    else ElMessage.error(res.message || '生成建议失败')
  } catch (e) {
    ElMessage.error('生成建议失败：' + e.message)
  } finally {
    rewriting.value = false
  }
}

async function acceptRewrite() {
  saving.value = true
  try {
    const res = await saveDraftCase(currentDraft.value.id, editingId.value, rewriteResult.value.proposed)
    if (res.code === 0) {
      ElMessage.success('已采用建议并保存')
      rewriteVisible.value = false
      await loadCases(currentDraft.value)
    } else {
      ElMessage.error(res.message || '保存失败')
    }
  } catch (e) {
    ElMessage.error('保存失败：' + e.message)
  } finally {
    saving.value = false
  }
}

async function onSaveCorrection() {
  if (!correction.issue_type || !correction.original_text.trim() || !correction.corrected_text.trim()) {
    ElMessage.warning('问题类型、错误写法、正确写法均不能为空')
    return
  }
  savingCorrection.value = true
  try {
    const res = await addCorrection({ ...correction })
    if (res.code === 0) {
      ElMessage.success(res.message)
      correction.original_text = ''
      correction.corrected_text = ''
      correction.note = ''
      await loadCorrections()
    } else {
      ElMessage.error(res.message || '保存失败')
    }
  } catch (e) {
    ElMessage.error('保存失败：' + e.message)
  } finally {
    savingCorrection.value = false
  }
}

onMounted(() => {
  loadDrafts()
  loadCorrections()
  loadPatterns()
})

onUnmounted(stopPolling)
</script>

<style scoped>
.case-gen-page {
  padding: 16px;
}
.hint {
  margin-left: 12px;
  color: var(--el-text-color-secondary, #909399);
  font-size: 13px;
}
.result-alert {
  margin-top: 12px;
}
.issue-list {
  margin: 4px 0 0;
  padding-left: 20px;
}
.draft-card {
  margin-top: 16px;
}
.correction-table {
  margin-top: 12px;
}
.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.rewrite-action {
  margin-top: 12px;
  display: flex;
  align-items: center;
}
.compare {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
  margin-top: 16px;
}
.compare-col h4 {
  margin: 0 0 8px;
}
.case-title {
  font-weight: 600;
  margin-bottom: 8px;
}
.case-section {
  margin-bottom: 8px;
}
.case-label {
  color: var(--el-text-color-secondary, #909399);
  font-size: 13px;
}
.case-line {
  font-size: 14px;
  line-height: 1.6;
}
.case-line.empty {
  color: var(--el-text-color-placeholder, #c0c4cc);
}
@media (max-width: 720px) {
  .compare {
    grid-template-columns: 1fr;
  }
}
.module-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}
.label {
  color: var(--el-text-color-secondary, #909399);
}
.module-tag {
  margin-right: 4px;
}
.issue-title {
  margin: 16px 0 8px;
}
.issue-card {
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 4px;
  padding: 10px 12px;
  margin-bottom: 10px;
}
.issue-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}
.issue-req {
  color: var(--el-text-color-secondary, #909399);
  font-size: 13px;
}
.issue-summary {
  margin-bottom: 4px;
}
.issue-suggestion {
  color: var(--el-text-color-secondary, #909399);
  font-size: 13px;
  margin-bottom: 8px;
}
.confirm-bar {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 12px;
  margin-top: 12px;
}
.module-tree {
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 4px;
  padding: 8px;
}
.module-group {
  border-top: 1px dashed var(--el-border-color-lighter, #ebeef5);
  padding-top: 6px;
  margin-top: 6px;
}
.module-group:first-of-type {
  border-top: none;
  margin-top: 0;
  padding-top: 0;
}
.module-parent {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 6px 8px;
  border-radius: 4px;
  cursor: pointer;
}
.module-parent:hover,
.module-parent.active {
  background: var(--el-color-primary-light-9, #ecf5ff);
}
.module-parent .count {
  color: var(--el-text-color-secondary, #909399);
  font-size: 13px;
}
.module-children {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 4px 8px 4px 16px;
}
.child-tag {
  cursor: pointer;
}
.no-issue {
  padding: 12px 0;
}
.auto-skip {
  display: flex;
  align-items: center;
  gap: 8px;
}
.req-section-title {
  margin: 12px 0 6px;
  color: var(--el-text-color-secondary, #909399);
  font-size: 13px;
}
.req-collapse {
  max-height: 320px;
  overflow: auto;
  border-top: 1px solid var(--el-border-color-lighter, #ebeef5);
}
.req-id {
  font-weight: 600;
  margin-right: 8px;
}
.req-path {
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
  margin-right: 8px;
}
.req-title {
  font-size: 14px;
}
.req-text {
  white-space: pre-wrap;
  line-height: 1.7;
  font-size: 13px;
  padding: 4px 0;
}
.req-rules {
  margin: 4px 0 0;
  padding-left: 20px;
  font-size: 13px;
  line-height: 1.7;
}
.issue-reqs {
  margin-top: 8px;
  padding: 8px 10px;
  background: var(--el-fill-color-light, #f5f7fa);
  border-radius: 4px;
}
.issue-req-block + .issue-req-block {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--el-border-color-lighter, #ebeef5);
}
.issue-req-title {
  font-size: 13px;
}
.issue-req-text {
  white-space: pre-wrap;
  font-size: 13px;
  line-height: 1.7;
  color: var(--el-text-color-regular, #606266);
  margin-top: 4px;
}
.review-alert {
  margin-bottom: 8px;
}
.issue-req-collapse {
  margin: 8px 0;
  border-top: none;
}
.req-actions {
  margin-top: 6px;
}
.decision-row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.req-block-label {
  margin: 8px 0 4px;
  font-size: 12px;
  color: var(--el-text-color-secondary, #909399);
}
.ai-label {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.ai-rules {
  border-left: 3px solid var(--el-color-warning, #e6a23c);
  background: var(--el-color-warning-light-9, #fdf6ec);
  padding: 6px 10px 6px 24px;
  border-radius: 0 4px 4px 0;
}
</style>
