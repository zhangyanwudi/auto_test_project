<template>
  <div class="mind-editor">
    <div class="mind-toolbar">
      <el-button v-if="showBack" size="small" @click="onBack">返回列表</el-button>
      <span class="mind-title">{{ caseName || '用例设计' }}</span>
      <div class="mind-toolbar-right">
        <span class="mind-legend">
          <span v-for="t in NODE_TYPES" :key="t.value" class="legend-item">
            <i class="legend-dot" :style="{ background: t.color }"></i>{{ t.label }}
          </span>
        </span>
        <el-button size="small" @click="expandAll">展开全部</el-button>
        <el-button size="small" @click="collapseAll">收起全部</el-button>
        <el-button
          v-if="!readonly"
          size="small"
          :disabled="!canUndoDelete"
          title="撤销最近一次删除（Ctrl+Z / ⌘Z）"
          @click="undoDelete"
        >撤销删除</el-button>
        <el-button v-if="!readonly" size="small" type="primary" :loading="saving" @click="onSave()">保存</el-button>
      </div>
    </div>

    <div class="mind-body">
      <div v-loading="loading" class="mind-canvas" @scroll.passive="notify" @click.self="clearSelection">
        <div class="mind-content" ref="contentRef">
          <svg class="mind-links" aria-hidden="true">
            <path
              v-for="(link, i) in links"
              :key="i"
              :d="link.d"
              fill="none"
              stroke="#d5d9e2"
              stroke-width="1.5"
            />
          </svg>
          <div class="mind-tree">
            <el-empty
              v-if="!loading && !tree.title && tree.children.length === 0"
              description="点击根节点，在右侧编辑节点内容后即可开始"
              :image-size="80"
            />
            <MindNode :node="tree" :selected-id="selectedId" :editing-id="editingId" :is-root="true" />
          </div>
        </div>
      </div>

      <div v-if="!readonly" class="mind-panel">
        <template v-if="selectedNode">
          <div class="panel-head">节点编辑</div>
          <div class="panel-body">
            <p class="panel-label">节点内容</p>
            <el-input
              v-model="selectedNode.title"
              type="textarea"
              :rows="5"
              class="node-title-input"
              placeholder="输入节点文本"
              :disabled="readonly"
              @input="onNodeEdit"
            />
            <p class="panel-label">节点类型</p>
            <el-select
              v-model="selectedNode.node_type"
              style="width: 100%"
              :disabled="readonly"
              @change="onNodeEdit"
            >
              <el-option
                v-for="t in NODE_TYPES"
                :key="t.value"
                :label="t.label"
                :value="t.value"
              />
            </el-select>
            <template v-if="selectedNode.node_type === 'case'">
              <p class="panel-label">冒烟测试</p>
              <div class="panel-smoke">
                <el-switch v-model="selectedNode.is_smoke" :disabled="readonly" @change="onNodeEdit" />
                <span class="panel-smoke-hint">标记为冒烟用例，优先执行</span>
              </div>
              <p class="panel-label">执行结果</p>
              <el-radio-group v-model="selectedNode.exec_result" :disabled="readonly" @change="onExecResultChange">
                <el-radio :label="''">未执行</el-radio>
                <el-radio label="pass">通过</el-radio>
                <el-radio label="fail">不通过</el-radio>
              </el-radio-group>
            </template>
            <p class="panel-label">{{ readonly ? '节点图片' : '节点图片（选中后 Ctrl+V 粘贴）' }}</p>
            <div class="panel-image">
              <img v-if="selectedNode.image" :src="selectedNode.image" class="panel-img" alt="" />
              <p v-else class="panel-img-hint">粘贴后在此显示预览</p>
              <el-button
                v-if="selectedNode.image && !readonly"
                size="small"
                type="danger"
                plain
                @click="removeSelectedImage"
              >
                删除图片
              </el-button>
            </div>
            <div v-if="!readonly" class="panel-actions">
              <el-button size="small" type="primary" plain @click="addChild(selectedNode.id)">
                <el-icon><Plus /></el-icon>新增子节点
              </el-button>
              <el-button
                v-if="selectedNode.id !== tree.id"
                size="small"
                plain
                @click="addSibling(selectedNode.id)"
              >
                <el-icon><Bottom /></el-icon>新增兄弟节点
              </el-button>
              <el-button
                v-if="selectedNode.id !== tree.id"
                size="small"
                type="danger"
                plain
                @click="removeNode(selectedNode.id)"
              >
                <el-icon><Delete /></el-icon>删除节点
              </el-button>
            </div>
          </div>
        </template>
        <div v-else class="panel-empty">
          <el-empty description="点击左侧节点进行编辑" :image-size="70" />
        </div>
      </div>
    </div>

    <!-- 冲突列表弹窗：合并时节点级冲突，逐条让用户选择保留哪边 -->
    <el-dialog
      v-model="conflictDialogVisible"
      title="节点冲突，请选择保留哪个版本"
      width="640px"
      :close-on-click-modal="false"
      :close-on-press-escape="false"
    >
      <p class="conflict-hint">以下节点在其它页签也被修改了，请逐个选择保留「对方的修改」或「我的修改」：</p>
      <div v-for="(c, idx) in conflictList" :key="idx" class="conflict-item">
        <div class="conflict-node-title">节点：{{ c.title || '（无标题）' }}</div>
        <el-radio-group v-model="c.choice">
          <el-radio value="server">
            对方（{{ c.serverTitle || '（已删除）' }}）
          </el-radio>
          <el-radio value="mine">
            我的（{{ c.mineTitle || '（已删除）' }}）
          </el-radio>
        </el-radio-group>
      </div>
      <template #footer>
        <el-button @click="cancelConflictResolve">取消</el-button>
        <el-button type="primary" @click="confirmConflictResolve">确认合并并保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, onMounted, onUnmounted, provide, nextTick } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Bottom, Delete } from '@element-plus/icons-vue'
import { fetchMindTree, saveMindTree, updateNodeExecResult } from '../../api/case_govern/caseGovern.js'
import { mergeTrees, treeContentEqual, treeShapeEqual, collectNodes, applyServerIds, ensureNodeKeys } from './mergeUtils.js'
import { copiedNode } from './mindClipboard.js'
import MindNode from './MindNode.vue'

const NODE_TYPES = [
  { value: 'module', label: '模块', color: '#409eff' },
  { value: 'case', label: '用例', color: '#67c23a' },
  { value: 'step', label: '步骤', color: '#909399' },
  { value: 'expect', label: '预期', color: '#e6a23c' },
  { value: 'precondition', label: '前置条件', color: '#b882ff' },
  { value: 'result', label: '结果', color: '#13c2c2' },
]

const props = defineProps({
  caseId: { type: [Number, String], required: true },
  caseName: { type: String, default: '' },
  readonly: { type: Boolean, default: false },
  // 只读场景（导出/分享）下加载后强制全部展开，仅前端展示，不写回数据库
  expandOnLoad: { type: Boolean, default: false },
  // 是否显示工具栏「返回列表」按钮（分享页等用自定义关闭按钮替代）
  showBack: { type: Boolean, default: true },
})
const emit = defineEmits(['saved', 'back', 'dirty-change', 'loaded'])

let uidCounter = 0
function uid() {
  uidCounter += 1
  return `n_${uidCounter}`
}

function newNode(title = '', nodeType = 'case') {
  return { id: uid(), title, node_type: nodeType, is_smoke: false, exec_result: '', image: '', children: [] }
}

const tree = reactive(newNode('', 'module'))
const selectedId = ref(null)
const editingId = ref(null)
const editSnapshot = ref('')
const loading = ref(false)
const saving = ref(false)
const dirty = ref(false)
// 乐观锁版本号：加载时从后端获取，保存时带上用于冲突检测
const version = ref('')
// 加载时的树快照（三方合并的 base），load 成功后深拷贝
const baseSnapshot = ref(null)
// 冲突列表弹窗
const conflictDialogVisible = ref(false)
const conflictList = ref([])
const conflictPendingSave = ref(null)
// 保存前已删除的节点记录（用于「撤销删除」恢复），保存成功后清空
const deletedStack = ref([])
const canUndoDelete = computed(() => deletedStack.value.length > 0)
const dragSourceId = ref(null)
const dropTargetId = ref(null)
// 放置模式：inside=成为子节点 before=同级插到目标前 after=同级插到目标后
const dropMode = ref('inside')
const links = ref([])
const contentRef = ref(null)
const nodeEls = {}

const selectedNode = computed(() => findNode(tree, selectedId.value))

function findNode(node, id) {
  if (!node || id == null) return null
  if (node.id === id) return node
  for (const ch of node.children || []) {
    const found = findNode(ch, id)
    if (found) return found
  }
  return null
}

function findParent(root, id) {
  if (!root) return null
  for (const ch of root.children || []) {
    if (ch.id === id) return root
    const found = findParent(ch, id)
    if (found) return found
  }
  return null
}

// 记录右侧面板执行结果变更前的旧值，用于持久化失败时回滚
let execResultBeforeEdit = ''

function select(id) {
  selectedId.value = id
  editingId.value = null
  const node = findNode(tree, id)
  execResultBeforeEdit = node ? (node.exec_result || '') : ''
}

function edit(id) {
  if (props.readonly) return
  selectedId.value = id
  editingId.value = id
  const node = findNode(tree, id)
  editSnapshot.value = node ? node.title || '' : ''
}

function cancelEdit(id) {
  if (id != null && editingId.value !== id) return
  const node = findNode(tree, id)
  if (node) {
    node.title = editSnapshot.value
  }
  editingId.value = null
  notify()
}

function finishEdit(id) {
  if (props.readonly) return
  // 仅当失焦的节点仍是当前编辑节点时才结束编辑，避免 Tab 建子节点等切换场景误触发
  if (id != null && editingId.value !== id) return
  editingId.value = null
  selectedId.value = null
  // 仅当节点标题真正发生变化时才自动保存；
  // 避免「新增空节点后直接失焦（未输入任何内容）」也触发保存，导致连续加节点一直保存。
  const node = findNode(tree, id)
  const titleChanged = node && (node.title || '') !== (editSnapshot.value || '')
  if (titleChanged && dirty.value) {
    onSave(true)
  }
}

function clearSelection() {
  selectedId.value = null
  editingId.value = null
}

function markDirty() {
  if (!dirty.value) {
    dirty.value = true
    emit('dirty-change', true)
  }
}

function onNodeEdit() {
  if (props.readonly) return
  markDirty()
  notify()
}

// 右侧面板「执行结果」变更：已保存节点立即持久化，避免依赖「保存」按钮导致标记丢失
function onExecResultChange(val) {
  if (props.readonly) return
  const node = selectedNode.value
  if (!node) return
  const old = execResultBeforeEdit
  execResultBeforeEdit = val
  const isPersisted = typeof node.id === 'number' || /^\d+$/.test(String(node.id))
  if (!isPersisted) {
    markDirty()
    return
  }
  updateNodeExecResult(props.caseId, node.id, val)
    .then((res) => {
      // 标记执行结果会刷新主表 update_time，同步更新本地乐观锁版本号，避免下次保存误判冲突
      if (res && res.data && res.data.version) {
        version.value = res.data.version
      }
      ElMessage.success(
        val === 'pass' ? '已标记为通过' : val === 'fail' ? '已标记为不通过' : '已重置为未执行',
      )
    })
    .catch((e) => {
      node.exec_result = old
      notify()
      ElMessage.error(e.message || '标记失败')
    })
}

function setTitle(id, value) {
  if (props.readonly) return
  const node = findNode(tree, id)
  if (!node) return
  node.title = value
  markDirty()
  notify()
}

function addChild(id) {
  if (props.readonly) return
  const parent = findNode(tree, id)
  if (!parent) return
  parent.children = parent.children || []
  const child = newNode('', 'case')
  parent.children.push(child)
  selectedId.value = child.id
  editingId.value = child.id
  editSnapshot.value = ''  // 新节点标题快照为空，用于 finishEdit 判断是否真的改过标题
  markDirty()
  notify()
}

function addSibling(id) {
  if (props.readonly) return
  if (id === tree.id) return
  const parent = findParent(tree, id)
  if (!parent) return
  const idx = parent.children.findIndex((c) => c.id === id)
  const sibling = newNode('', 'case')
  parent.children.splice(idx + 1, 0, sibling)
  selectedId.value = sibling.id
  editingId.value = sibling.id
  editSnapshot.value = ''  // 新节点标题快照为空
  markDirty()
  notify()
}

async function removeNode(id) {
  if (props.readonly) return
  if (id === tree.id) return
  const node = findNode(tree, id)
  if (!node) return
  const parent = findParent(tree, id)
  if (!parent) return
  const idx = parent.children.findIndex((c) => c.id === id)
  if (idx === -1) return
  const title = node.title || '未命名'
  const hasChildren = (node.children || []).length > 0
  const hint = hasChildren ? '（含其全部子节点）' : ''
  try {
    await ElMessageBox.confirm(
      `确定删除节点「${title}」${hint}吗？删除后可通过「撤销删除」恢复。`,
      '删除节点',
      {
        type: 'warning',
        confirmButtonText: '删除',
        cancelButtonText: '取消',
        confirmButtonClass: 'el-button--danger',
      },
    )
  } catch {
    return // 用户取消
  }
  // 记录删除位置与完整子树，保存前可撤销恢复
  deletedStack.value.push({
    node: JSON.parse(JSON.stringify(node)),
    parentId: parent.id,
    index: idx,
  })
  parent.children = parent.children.filter((c) => c.id !== id)
  selectedId.value = parent.id
  if (editingId.value === id) {
    editingId.value = null
  }
  markDirty()
  notify()
  ElMessage.success(`已删除节点「${title}」，可点击「撤销删除」恢复`)
}

function undoDelete() {
  if (props.readonly) return
  const record = deletedStack.value.pop()
  if (!record) return
  const parent = findParent(tree, record.parentId)
  if (!parent) return
  const idx = Math.min(record.index, parent.children.length)
  parent.children.splice(idx, 0, record.node)
  selectedId.value = record.node.id
  editingId.value = null
  markDirty()
  notify()
  ElMessage.success('已撤销删除')
}

function moveNode(sourceId, targetId, mode = 'inside') {
  console.log('[mind] moveNode enter', { sourceId, targetId, mode })
  if (props.readonly) { console.log('[mind] moveNode return: readonly'); return }
  if (!sourceId || !targetId || sourceId === targetId) { console.log('[mind] moveNode return: id check'); return }
  if (sourceId === tree.id) { console.log('[mind] moveNode return: root'); return } // 根节点不可移动
  if (mode !== 'inside' && mode !== 'before' && mode !== 'after') mode = 'inside'
  const source = findNode(tree, sourceId)
  if (!source) { console.log('[mind] moveNode return: no source'); return }
  // 目标不能是源节点自身或其子孙，避免成环
  if (findNode(source, targetId)) { console.log('[mind] moveNode return: cycle'); return }
  const target = findNode(tree, targetId)
  if (!target) { console.log('[mind] moveNode return: no target'); return }
  const sourceParent = findParent(tree, sourceId)
  if (!sourceParent) { console.log('[mind] moveNode return: no sourceParent'); return }

  if (mode === 'inside') {
    if (sourceParent.id === targetId) return // 已是该目标的子节点
    // 从原父节点移除
    sourceParent.children = sourceParent.children.filter((c) => c.id !== sourceId)
    // 连接到目标节点（成为子节点）
    target.children = target.children || []
    target.children.push(source)
    if (target.collapsed) target.collapsed = false
  } else {
    // 同级排序：目标为根节点时插到其子列表最前/最后；否则插到目标节点前/后
    const targetParent = targetId === tree.id ? tree : findParent(tree, targetId)
    if (!targetParent) return
    // 先统一从原位置移除（可能与目标同父，也可能不同父）
    sourceParent.children = sourceParent.children.filter((c) => c.id !== sourceId)
    const siblings = targetParent.children || []
    let insertAt
    if (targetId === tree.id) {
      insertAt = mode === 'before' ? 0 : siblings.length
    } else {
      const idx = siblings.findIndex((c) => c.id === targetId)
      if (idx === -1) return
      insertAt = mode === 'before' ? idx : idx + 1
    }
    siblings.splice(insertAt, 0, source)
  }

  selectedId.value = sourceId
  markDirty()
  notify()
  ElMessage.success('节点已移动')
}

function cloneNodeWithNewIds(node) {
  // 复制出的节点必须拿到新的 _k，否则会和原节点 key 重复
  const clone = { ...node, id: uid(), _k: undefined, children: [] }
  if (Array.isArray(node.children)) {
    clone.children = node.children.map((ch) => cloneNodeWithNewIds(ch))
  }
  return clone
}

function copyNode(id) {
  if (props.readonly) return
  if (id === tree.id) return // 根节点（整个用例）不复制
  const node = findNode(tree, id)
  if (!node) return
  copiedNode.value = JSON.parse(JSON.stringify(node))
  ElMessage.success('节点已复制')
}

function pasteNode(targetId) {
  if (props.readonly) return
  if (!copiedNode.value) {
    ElMessage.warning('请先复制节点')
    return
  }
  const target = findNode(tree, targetId)
  if (!target) return
  const clone = cloneNodeWithNewIds(copiedNode.value)
  target.children = target.children || []
  target.children.push(clone)
  if (target.collapsed) target.collapsed = false
  selectedId.value = clone.id
  editingId.value = null
  markDirty()
  notify()
  ElMessage.success('节点已粘贴')
}

function setDragSource(id) {
  dragSourceId.value = id
}

function clearDragSource() {
  dragSourceId.value = null
}

function setDropTarget(id, mode = 'inside') {
  dropTargetId.value = id
  dropMode.value = mode
}

function clearDropTarget() {
  dropTargetId.value = null
  dropMode.value = 'inside'
}

function toggleCollapse(id) {
  const node = findNode(tree, id)
  if (!node) return
  node.collapsed = !node.collapsed
  // 查看（只读）模式下允许临时收起/展开，但不标记修改、不保存，不影响创建人的折叠状态
  if (!props.readonly) {
    markDirty()
  }
  notify()
}

async function toggleExecResult(id) {
  // 只读（非创建人）只可查看，不允许标记执行结果
  if (props.readonly) return
  const node = findNode(tree, id)
  if (!node) return
  const old = node.exec_result
  // 循环切换：未执行 -> 通过 -> 不通过 -> 未执行
  const next = old === 'pass' ? 'fail' : old === 'fail' ? '' : 'pass'
  node.exec_result = next
  notify()
  // 已保存到数据库的节点（数字 id）可单独持久化执行结果；
  // 新建未保存的节点（临时 id）仍需随整棵树一起保存
  const isPersisted = typeof id === 'number' || /^\d+$/.test(String(id))
  if (isPersisted) {
    try {
      const res = await updateNodeExecResult(props.caseId, id, next)
      // 该接口会刷新用例主表 update_time，须同步最新乐观锁版本号；
      // 否则下一次保存会带着过期 version 被误判 409，进而可能触发合并死循环。
      if (res && res.data && res.data.version) {
        version.value = res.data.version
      }
      ElMessage.success(
        next === 'pass' ? '已标记为通过' : next === 'fail' ? '已标记为不通过' : '已重置为未执行',
      )
    } catch (e) {
      node.exec_result = old
      notify()
      ElMessage.error(e.message || '标记失败')
    }
  } else {
    markDirty()
  }
}

function removeSelectedImage() {
  if (props.readonly) return
  if (selectedNode.value) {
    selectedNode.value.image = ''
    markDirty()
    notify()
  }
}

function walkNodes(node, fn) {
  fn(node)
  for (const ch of node.children || []) {
    walkNodes(ch, fn)
  }
}

function setAllCollapsed(collapsed) {
  walkNodes(tree, (n) => {
    if (n.children && n.children.length) {
      n.collapsed = collapsed
    }
  })
  notify()
}

function expandAll() {
  setAllCollapsed(false)
}

function collapseAll() {
  setAllCollapsed(true)
}

/* ---- SVG 贝塞尔连线 ---- */

function registerNode(id, el) {
  if (el) nodeEls[id] = el
}

function unregisterNode(id) {
  delete nodeEls[id]
}

let recomputeTimer = null
// 渲染 key 见 mergeUtils.ensureNodeKeys：与数据库 id 解耦，保存后回写数字 id 不会重建节点组件。
function notify() {
  ensureNodeKeys(tree)
  if (recomputeTimer) {
    clearTimeout(recomputeTimer)
  }
  recomputeTimer = setTimeout(() => {
    recomputeTimer = null
    recomputeLinks()
  }, 30)
}

function collectEdges(node, out) {
  if (node.collapsed) return
  for (const ch of node.children || []) {
    out.push([node.id, ch.id])
    collectEdges(ch, out)
  }
}

function buildCurve(x1, y1, x2, y2) {
  const dx = Math.max(36, (x2 - x1) * 0.5)
  return `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`
}

function recomputeLinks() {
  nextTick(() => {
    const contentEl = contentRef.value
    if (!contentEl) return
    const rect = contentEl.getBoundingClientRect()
    const edges = []
    collectEdges(tree, edges)
    const data = []
    for (const [pid, cid] of edges) {
      // 实时从 DOM 查找节点元素，避免节点移动重新挂载时 nodeEls 引用失效
      const pe = contentEl.querySelector(`[data-node-id="${pid}"]`)
      const ce = contentEl.querySelector(`[data-node-id="${cid}"]`)
      if (!pe || !ce) continue
      const pr = pe.getBoundingClientRect()
      const cr = ce.getBoundingClientRect()
      data.push({
        d: buildCurve(
          pr.right - rect.left,
          pr.top + pr.height / 2 - rect.top,
          cr.left - rect.left,
          cr.top + cr.height / 2 - rect.top,
        ),
      })
    }
    links.value = data
  })
}

provide('mindOps', { select, edit, finishEdit, cancelEdit, addChild, addSibling, removeNode, moveNode, copyNode, pasteNode, toggleCollapse, toggleExecResult, setTitle, setDragSource, clearDragSource, setDropTarget, clearDropTarget, registerNode, unregisterNode, notify })
provide('mindReadonly', props.readonly)
provide('mindDrag', { dragSourceId, dropTargetId, dropMode })

function serializeNode(node) {
  // 节点 id：数据库已有节点带数字 id；前端新建的临时 id（n_xxx）序列化为 null 表示新建
  const dbId = (typeof node.id === 'number' || (typeof node.id === 'string' && /^\d+$/.test(node.id)))
    ? node.id
    : null
  return {
    id: dbId,
    title: node.title || '',
    node_type: node.node_type || 'case',
    is_smoke: !!node.is_smoke,
    exec_result: node.exec_result || '',
    collapsed: !!node.collapsed,
    image: node.image || '',
    children: (node.children || []).map(serializeNode),
  }
}

async function load() {
  loading.value = true
  try {
    const res = await fetchMindTree(props.caseId)
    if (res.code === 0 && res.data) {
      // 后端返回 { tree, version }（乐观锁版本号）
      const d = res.data.tree || res.data
      version.value = res.data.version || ''
      tree.id = d.id != null ? d.id : tree.id
      tree.title = d.title || ''
      tree.node_type = d.node_type || 'module'
      tree.is_smoke = !!d.is_smoke
      tree.exec_result = d.exec_result || ''
      tree.collapsed = !!d.collapsed
      tree.image = d.image || ''
      tree.children = d.children || []
      ensureNodeKeys(tree)
      selectedId.value = tree.id
      // 导出/分享等只读场景：加载后强制全部展开，仅影响前端展示，不修改已保存的折叠状态
      if (props.expandOnLoad) {
        setAllCollapsed(false)
      }
      // 保存 base 快照（三方合并基准）
      baseSnapshot.value = JSON.parse(JSON.stringify(serializeNode(tree)))
      notify()
    }
  } catch {
    // 静默失败
  } finally {
    loading.value = false
  }
  emit('loaded')
}

// 保存串行化队列：连续快速编辑（如连续加节点后自动保存）会并发触发多次 onSave，
// 若各自带着旧的 base_version 并发提交，后端乐观锁会判 409，进而陷入「合并→重存→又 409」死循环，
// 导致保存按钮一直转圈。用队列把保存串起来，保证每次提交都带上前一次保存后的最新 version。
let saveChain = Promise.resolve()
let savePending = 0

async function onSave(silent = false) {
  savePending += 1
  saving.value = true
  const prev = saveChain
  saveChain = prev
    .then(() => doSave(silent))
    .finally(() => {
      savePending -= 1
      if (savePending <= 0) {
        savePending = 0
        saving.value = false
      }
    })
  await saveChain
}

async function doSave(silent = false, baseVersion) {
  // baseVersion：本次提交用的乐观锁版本号；缺省用全局 version.value。
  // 合并重存时须显式传入「服务器最新 version」，否则仍带旧 version 会再次 409。
  const submitVersion = baseVersion != null ? baseVersion : version.value
  // 提交瞬间的快照：sent 为提交内容，liveAtSend 为对应的本地节点（先序，与 sent 位置一一对应）
  const sent = serializeNode(tree)
  const liveAtSend = collectNodes(tree)
  try {
    const res = await saveMindTree(props.caseId, sent, submitVersion)
    if (res.code === 0) {
      // 保存成功后更新本地乐观锁版本号（后端返回了最新 version）
      if (res.data && res.data.version) {
        version.value = res.data.version
      }
      // 回写服务端分配的 id，并更新三方合并基准，避免后续保存把已落库节点当成新节点
      adoptSavedTree(sent, liveAtSend, res.data && res.data.tree)
      if (silent !== true) {
        ElMessage.success(res.message || '用例已保存')
      }
      // 提交期间若用户又改了内容，保持未保存状态，等待下一次保存
      dirty.value = !treeContentEqual(sent, serializeNode(tree))
      deletedStack.value = []
      emit('dirty-change', false)
      emit('saved')
    } else if (res.code === 409) {
      // 乐观锁冲突：用局部变量承接服务器最新 version，不立即污染全局 version.value。
      // 若这里直接改全局 version，用户取消合并后全局 version 已是最新，而树仍是旧内容，
      // 下次保存会绕过乐观锁校验，直接覆盖掉其它页签/用户的修改。
      const latestVersion = (res.data && res.data.version) || ''
      await handleMergeConflict(res, latestVersion)
    } else {
      ElMessage.error(res.message || '保存失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '保存失败')
  }
}

/**
 * 保存成功后采用服务端树：结构与提交树一致时按先序位置回写 id，并把三方合并基准更新为服务端树。
 * 结构不一致（服务端未按提交落库）时不做处理，保留原状。
 *
 * 注意：不能用 treeContentEqual 作为回写前提。服务端会做标题归一（如空标题→「未命名」、
 * 首尾空格 strip），只要有一处细微差异，本地就会长期持有临时 id；下次保存失败重试触发
 * 三方合并时，同一节点会被当成「服务端新增 + 本地新增」各保留一份（父节点下出现两个同名节点）。
 */
function adoptSavedTree(sent, liveNodes, serverTree) {
  if (!serverTree || !treeShapeEqual(sent, serverTree)) return
  applyServerIds(liveNodes, collectNodes(serverTree))
  baseSnapshot.value = JSON.parse(JSON.stringify(serverTree))
}

/** 处理保存冲突：三方合并，冲突节点弹列表让用户逐条选择 */
async function handleMergeConflict(res, latestVersion = '') {
  const serverTree = res.data?.server_tree
  if (!serverTree) {
    // 后端没返回 server 树（异常），退化为简单提示
    ElMessage.error(res.message || '该用例已被修改，请刷新后重试')
    return
  }
  const base = baseSnapshot.value
  const mine = serializeNode(tree)
  const server = serverTree

  // 自冲突：服务端内容与本地完全一致，通常是上一次保存的响应丢失但已落库。
  // 此时不应合并（否则会把同一批节点当成「双方新增」而重复），只需采用服务端 id 与版本号。
  if (treeContentEqual(mine, server)) {
    applyServerIds(collectNodes(tree), collectNodes(server))
    baseSnapshot.value = JSON.parse(JSON.stringify(server))
    if (latestVersion) version.value = latestVersion
    dirty.value = false
    emit('dirty-change', false)
    return
  }

  const { mergedTree, conflicts } = mergeTrees(base, server, mine)

  // 无冲突：直接用合并结果重新保存（静默保存，避免重复弹成功提示）
  if (!conflicts.length) {
    // 应用合并结果到本地树
    applyTreeToLocal(mergedTree)
    // 当前已在保存队列内部（doSave 调用链上），直接串行重存；
    // 若再走 onSave 入队会 await 到包含当前任务的 saveChain，导致自等待死锁。
    // 用服务器最新 version 重存，避免再次 409。
    await doSave(true, latestVersion)
    return
  }

  // 有冲突：弹冲突列表（把最新 version 暂存，确认合并后用它重存）
  conflictList.value = conflicts.map((c) => ({
    ...c,
    choice: 'mine', // 默认保留 mine（B 自己的）
  }))
  conflictDialogVisible.value = true
  conflictPendingSave.value = { mergedTree, latestVersion }
}

/** 把合并后的树应用回本地响应式 tree */
function applyTreeToLocal(node, target = tree) {
  target.id = node.id != null ? node.id : target.id
  target.title = node.title || ''
  target.node_type = node.node_type || 'case'
  target.is_smoke = !!node.is_smoke
  target.exec_result = node.exec_result || ''
  target.collapsed = !!node.collapsed
  target.image = node.image || ''
  target.children = (node.children || []).map((ch) => {
    const child = newNode('', 'case')
    applyTreeToLocal(ch, child)
    return child
  })
}

/** 取消冲突合并：放弃本次合并，清空待保存状态（不更新 version，保留用户本地修改） */
function cancelConflictResolve() {
  conflictDialogVisible.value = false
  conflictPendingSave.value = null
  conflictList.value = []
}

/** 冲突列表确认：把用户选择应用到合并树，再重新保存 */
async function confirmConflictResolve() {
  if (!conflictPendingSave.value) return
  const { mergedTree, latestVersion } = conflictPendingSave.value

  // 根据用户在冲突列表中的选择，替换合并树里对应节点内容
  const replaceNodeById = (node, id, chosenNode) => {
    if (node.id === id) {
      if (chosenNode == null) {
        // 选择「删除」（chosenNode 为 null）
        return null
      }
      node.title = chosenNode.title || ''
      node.node_type = chosenNode.node_type || 'case'
      node.is_smoke = !!chosenNode.is_smoke
      node.exec_result = chosenNode.exec_result || ''
      node.collapsed = !!chosenNode.collapsed
      node.image = chosenNode.image || ''
      node.children = (chosenNode.children || []).map((ch) => {
        const c = { id: ch.id, title: ch.title || '', node_type: ch.node_type || 'case', is_smoke: !!ch.is_smoke, exec_result: ch.exec_result || '', collapsed: !!ch.collapsed, image: ch.image || '', children: [] }
        return c
      })
      return node
    }
    node.children = (node.children || []).map((ch) => replaceNodeById(ch, id, chosenNode)).filter(Boolean)
    return node
  }

  // 按冲突列表的 choice 应用
  for (const c of conflictList.value) {
    const chosenNode = c.choice === 'server' ? c.serverNode : (c.choice === 'mine' ? c.mineNode : null)
    replaceNodeById(mergedTree, c.id, chosenNode)
  }

  // 应用合并结果到本地树
  applyTreeToLocal(mergedTree)
  conflictDialogVisible.value = false
  conflictPendingSave.value = null

  // 用最新 version 重新保存（与 handleMergeConflict 无冲突分支一致，直接串行重存）
  await doSave(false, latestVersion)
}

function onBack() {
  emit('back')
}

function onGlobalKeydown(e) {
  if (props.readonly) return
  const t = e.target
  const tag = (t && t.tagName) || ''
  // 文本输入类元素：快捷键交给浏览器原生处理（编辑文字、复制文字）
  if (['INPUT', 'TEXTAREA', 'SELECT'].includes(tag) || (t && t.isContentEditable)) {
    return
  }
  // 焦点在按钮/链接上（如点击工具栏后）时，复制粘贴快捷键仍需生效
  const isCopyPaste = (e.ctrlKey || e.metaKey) && ['c', 'C', 'v', 'V'].includes(e.key)
  if (!isCopyPaste && ['BUTTON', 'A'].includes(tag)) {
    return
  }
  // F2：进入编辑（标准重命名键）
  if (e.key === 'F2') {
    if (selectedId.value != null) {
      e.preventDefault()
      edit(selectedId.value)
    }
    return
  }
  // Ctrl+Z / Cmd+Z：撤销最近一次删除
  if ((e.ctrlKey || e.metaKey) && (e.key === 'z' || e.key === 'Z')) {
    if (deletedStack.value.length) {
      e.preventDefault()
      undoDelete()
    }
    return
  }
  // Ctrl+C / Cmd+C：复制选中节点（含其子树）
  if ((e.ctrlKey || e.metaKey) && (e.key === 'c' || e.key === 'C')) {
    if (selectedId.value != null) {
      e.preventDefault()
      copyNode(selectedId.value)
    }
    return
  }
  // Ctrl+V / Cmd+V：粘贴到选中节点
  if ((e.ctrlKey || e.metaKey) && (e.key === 'v' || e.key === 'V')) {
    if (selectedId.value != null) {
      e.preventDefault()
      pasteNode(selectedId.value)
    }
    return
  }
  if (selectedId.value == null) return
  // Delete / Backspace：删除选中节点（根节点除外）
  if (e.key === 'Delete' || e.key === 'Backspace') {
    if (selectedId.value === tree.id) return
    e.preventDefault()
    removeNode(selectedId.value)
  } else if (e.key === 'Enter') {
    // Enter：新建同级节点；根节点则新建子节点
    e.preventDefault()
    if (selectedId.value === tree.id) {
      addChild(selectedId.value)
    } else {
      addSibling(selectedId.value)
    }
  } else if (e.key === 'Tab') {
    // Tab：在当前选中节点下新建子节点并进入编辑
    e.preventDefault()
    addChild(selectedId.value)
  }
}

function onPaste(e) {
  if (props.readonly) return
  const node = selectedNode.value
  if (!node) return
  const items = e.clipboardData?.items
  if (!items) return
  for (const item of items) {
    if (item.type && item.type.startsWith('image/')) {
      const file = item.getAsFile()
      if (!file) continue
      const reader = new FileReader()
      reader.onload = () => {
        node.image = reader.result
        markDirty()
        notify()
      }
      reader.readAsDataURL(file)
      e.preventDefault()
      break
    }
  }
}

onMounted(() => {
  load()
  window.addEventListener('paste', onPaste)
  window.addEventListener('resize', notify)
  window.addEventListener('keydown', onGlobalKeydown)
})

// 刷新/关闭标签页时，未保存修改给出浏览器原生提示
function onBeforeUnload(e) {
  if (!dirty.value) return
  e.preventDefault()
  e.returnValue = ''
}

watch(dirty, (val) => {
  if (val) {
    window.addEventListener('beforeunload', onBeforeUnload)
  } else {
    window.removeEventListener('beforeunload', onBeforeUnload)
  }
})

onUnmounted(() => {
  window.removeEventListener('paste', onPaste)
  window.removeEventListener('resize', notify)
  window.removeEventListener('keydown', onGlobalKeydown)
  window.removeEventListener('beforeunload', onBeforeUnload)
  if (recomputeTimer) {
    clearTimeout(recomputeTimer)
    recomputeTimer = null
  }
})
</script>

<style scoped>
.mind-editor {
  display: flex;
  flex-direction: column;
  height: 100%;
  border: 1px solid var(--el-border-color);
  border-radius: 6px;
  overflow: hidden;
}

.mind-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--el-border-color);
  background: #fafafa;
}

.mind-title {
  font-weight: 600;
  font-size: 14px;
  color: #303133;
}

.mind-toolbar-right {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 10px;
}

.mind-legend {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.legend-dot {
  width: 10px;
  height: 10px;
  border-radius: 3px;
  display: inline-block;
}

.mind-body {
  flex: 1;
  display: flex;
  min-height: 0;
}

.mind-canvas {
  flex: 1;
  overflow: auto;
  padding: 200px;
  background:
    linear-gradient(90deg, rgba(0, 0, 0, 0.02) 1px, transparent 1px),
    linear-gradient(rgba(0, 0, 0, 0.02) 1px, transparent 1px);
  background-size: 20px 20px;
}

.mind-content {
  position: relative;
  display: inline-block;
  min-width: 100%;
}

.mind-links {
  position: absolute;
  left: 0;
  top: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
  overflow: visible;
}

.mind-links path {
  fill: none;
  stroke: #d5d9e2;
  stroke-width: 1.5;
}

.mind-tree {
  position: relative;
}

.mind-panel {
  width: 280px;
  flex-shrink: 0;
  border-left: 1px solid var(--el-border-color);
  background: #fff;
  display: flex;
  flex-direction: column;
}

.panel-head {
  padding: 12px 14px;
  font-weight: 600;
  font-size: 13px;
  color: #303133;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.panel-body {
  padding: 14px;
  overflow-y: auto;
}

.panel-label {
  margin: 12px 0 6px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.panel-label:first-child {
  margin-top: 0;
}

.node-title-input :deep(.el-textarea__inner) {
  height: 278px;
}

.panel-smoke {
  display: flex;
  align-items: center;
  gap: 8px;
}

.panel-smoke-hint {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.panel-image {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
}

.panel-img {
  max-width: 100%;
  max-height: 160px;
  border-radius: 6px;
  border: 1px solid var(--el-border-color-lighter);
}

.panel-img-hint {
  margin: 0;
  font-size: 12px;
  color: var(--el-text-color-placeholder);
}

.panel-actions {
  margin-top: 16px;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.panel-empty {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
}

.conflict-hint {
  font-size: 13px;
  color: #909399;
  margin: 0 0 12px;
}

.conflict-item {
  padding: 10px 12px;
  margin-bottom: 10px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
}

.conflict-node-title {
  font-size: 13px;
  font-weight: 600;
  color: #303133;
  margin-bottom: 6px;
  word-break: break-all;
}
</style>
