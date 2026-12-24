<template>
  <div class="gantt-page">
    <header class="page-head">
      <div><div class="eyebrow">PROJECT PLANNING</div><h1>甘特图</h1><p>按时间线追踪任务安排与状态</p></div>
      <div class="head-actions"><el-select v-model="statusFilter" clearable placeholder="全部状态" class="filter-select"><el-option v-for="s in statuses" :key="s" :label="s" :value="s" /></el-select><el-button type="primary" @click="openCreate">＋ 新建任务</el-button></div>
    </header>
    <section class="summary-row">
      <article class="summary-card"><span class="summary-label">任务总数</span><strong class="total-text">{{ tasks.length }}</strong><span class="summary-note">当前项目计划</span></article>
      <article class="summary-card"><span class="summary-label">进行中</span><strong class="blue-text">{{ tasks.filter(t => taskStatus(t) === '进行中').length }}</strong><span class="summary-note">持续推进中</span></article>
      <article class="summary-card"><span class="summary-label">已完成</span><strong class="green-text">{{ tasks.filter(t => taskStatus(t) === '已完成').length }}</strong><span class="summary-note">任务已交付</span></article>
      <article class="summary-card"><span class="summary-label">未进行</span><strong class="pending-text">{{ tasks.filter(t => taskStatus(t) === '未进行').length }}</strong><span class="summary-note">等待开始的任务</span></article>
    </section>
    <section class="timeline-card">
      <div class="timeline-toolbar"><div class="range-control"><el-button circle plain size="small" @click="shiftRange(-7)">‹</el-button><el-button text @click="resetRange">今天</el-button><el-button circle plain size="small" @click="shiftRange(7)">›</el-button><strong>{{ rangeLabel }}</strong></div><div class="toolbar-right"><span class="legend-dot"></span><span>任务周期</span><el-button text type="primary" @click="loadTasks">刷新</el-button></div></div>
      <div v-loading="loading" class="gantt-scroll">
        <div class="gantt-board" :style="{ '--label-width': '145px', '--day-width': `${dayWidth}px` }">
          <div class="timeline-head"><div class="task-label-head">负责人 / 任务</div><div class="days-head"><div v-for="day in days" :key="day.key" class="day-cell" :class="{ today: day.today, weekend: day.weekend }"><b>{{ day.day }}</b><small>{{ day.weekday }}</small></div></div></div>
          <div v-for="person in peopleRows" :key="person.name" class="person-row" :style="{ '--person-row-height': `${Math.max(1, person.laneCount) * 38 + 16}px` }">
            <div class="person-info"><span class="person-avatar">{{ person.name.slice(0, 1) }}</span><div class="person-meta"><strong :title="person.name">{{ person.name }}</strong><small>{{ person.items.length }} 项任务</small></div></div>
            <div class="track"><span v-for="d in days" :key="d.key" class="track-cell" :class="{ weekend: d.weekend, today: d.today }"></span><div class="task-bars-layer" :style="{ '--lane-count': person.laneCount }"><div v-for="item in person.items" :key="item.task.id" class="task-bar" :style="barStyle(item.task, item.lane)" :title="`${item.task.name} · ${item.task.start_date} 至 ${item.task.end_date} · ${taskStatus(item.task)}`" @click="openEdit(item.task)"><span class="bar-text">{{ item.task.name }}</span><el-dropdown trigger="click" @click.stop @command="cmd => handleCommand(cmd, item.task)"><button class="bar-more" aria-label="任务操作" @click.stop>···</button><template #dropdown><el-dropdown-menu><el-dropdown-item command="delete">删除任务</el-dropdown-item></el-dropdown-menu></template></el-dropdown></div></div></div>
          </div>
          <el-empty v-if="!loading && !visibleTasks.length" description="当前日期范围内没有任务" :image-size="90"><el-button type="primary" @click="openCreate">新建任务</el-button></el-empty>
        </div>
      </div>
      <footer class="timeline-foot"><span>共 {{ visibleTasks.length }} 项任务</span><span>使用任务右侧菜单删除</span></footer>
    </section>
    <el-dialog v-model="dialogVisible" class="gantt-dialog" :title="editingId ? '编辑任务' : '新建任务'" width="560px" destroy-on-close>
      <el-form ref="formRef" :model="form" :rules="rules" label-position="top">
        <el-form-item label="任务名称" prop="name"><el-input v-model="form.name" maxlength="160" placeholder="例如：完成产品需求评审" /></el-form-item>
        <el-form-item label="负责人" prop="owner"><el-select v-model="form.owner" filterable clearable placeholder="输入姓名或账号筛选并选择" style="width:100%" :loading="usersLoading"><el-option v-for="user in userOptions" :key="user.value" :label="user.label" :value="user.value" /></el-select><div class="field-hint">仅可选择系统中的启用用户</div></el-form-item>
        <div class="form-grid"><el-form-item label="开始日期" prop="start_date"><el-date-picker v-model="form.start_date" type="date" value-format="YYYY-MM-DD" placeholder="选择开始日期" style="width:100%" /></el-form-item><el-form-item label="结束日期" prop="end_date"><el-date-picker v-model="form.end_date" type="date" value-format="YYYY-MM-DD" placeholder="选择结束日期" style="width:100%" /></el-form-item></div>
        <div class="form-grid dev-time-grid"><el-form-item label="开发开始时间（选填）"><el-date-picker v-model="form.dev_start_date" type="date" value-format="YYYY-MM-DD" placeholder="选择开发开始日期" style="width:100%" /></el-form-item><el-form-item label="开发结束时间（选填）"><el-date-picker v-model="form.dev_end_date" type="date" value-format="YYYY-MM-DD" placeholder="选择开发结束日期" style="width:100%" /></el-form-item></div>
        <el-form-item label="说明"><el-input v-model="form.description" type="textarea" :rows="2" maxlength="1000" show-word-limit /></el-form-item>
      </el-form>
      <template #footer><el-button @click="dialogVisible = false">取消</el-button><el-button type="primary" :loading="saving" @click="saveTask">保存任务</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { createGanttTask, deleteGanttTask, fetchGanttTasks, updateGanttTask } from '../../api/task/gantt.js'
import { fetchUserList } from '../../api/system/user.js'

const statuses = ['未进行', '进行中', '已完成']
const tasks = ref([])
const userOptions = ref([])
const usersLoading = ref(false)
const loading = ref(false)
const saving = ref(false)
const statusFilter = ref('')
const dialogVisible = ref(false)
const editingId = ref(null)
const formRef = ref()
const today = new Date()
const rangeStart = ref(new Date(today.getFullYear(), today.getMonth(), today.getDate() - 3))
const rangeDays = 11
const dayWidth = 54
const blankForm = () => ({ name: '', owner: '', group_name: '项目任务', start_date: dateString(today), end_date: dateString(new Date(today.getFullYear(), today.getMonth(), today.getDate() + 3)), dev_start_date: '', dev_end_date: '', progress: 0, color: randomTaskColor(), description: '' })
const form = reactive(blankForm())
const rules = { name: [{ required: true, message: '请输入任务名称', trigger: 'blur' }], start_date: [{ required: true, message: '请选择开始日期', trigger: 'change' }], end_date: [{ required: true, message: '请选择结束日期', trigger: 'change' }] }
function dateString(d) { const y = d.getFullYear(); const m = String(d.getMonth() + 1).padStart(2, '0'); const day = String(d.getDate()).padStart(2, '0'); return `${y}-${m}-${day}` }
function randomTaskColor() { const h = Math.random() * 360; const s = 0.68 + Math.random() * 0.12; const l = 0.46 + Math.random() * 0.08; const c = (1 - Math.abs(2 * l - 1)) * s; const x = c * (1 - Math.abs((h / 60) % 2 - 1)); const m = l - c / 2; const [r, g, b] = h < 60 ? [c, x, 0] : h < 120 ? [x, c, 0] : h < 180 ? [0, c, x] : h < 240 ? [0, x, c] : h < 300 ? [x, 0, c] : [c, 0, x]; return `#${[r, g, b].map(v => Math.round((v + m) * 255).toString(16).padStart(2, '0')).join('')}` }
function parseDate(s) { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d) }
const days = computed(() => Array.from({ length: rangeDays }, (_, i) => { const d = new Date(rangeStart.value); d.setDate(d.getDate() + i); return { key: dateString(d), day: String(d.getDate()).padStart(2, '0'), weekday: ['日', '一', '二', '三', '四', '五', '六'][d.getDay()], weekend: d.getDay() === 0 || d.getDay() === 6, today: dateString(d) === dateString(new Date()) } }))
const rangeLabel = computed(() => { const a = days.value[0]?.key; const b = days.value.at(-1)?.key; return a && b ? `${a.replaceAll('-', '.')} — ${b.replaceAll('-', '.')}` : '' })
const filteredTasks = computed(() => statusFilter.value ? tasks.value.filter(t => taskStatus(t) === statusFilter.value) : tasks.value)
const visibleTasks = computed(() => { const start = dateString(rangeStart.value); const end = dateString(new Date(rangeStart.value.getFullYear(), rangeStart.value.getMonth(), rangeStart.value.getDate() + rangeDays - 1)); return filteredTasks.value.filter(task => task.end_date >= start && task.start_date <= end) })
function taskStatus(task) { return task.status }
const peopleRows = computed(() => {
  const byOwner = new Map()
  for (const task of visibleTasks.value) {
    const name = task.owner || '未分配'
    if (!byOwner.has(name)) byOwner.set(name, [])
    byOwner.get(name).push(task)
  }
  return [...byOwner.entries()].map(([name, ownerTasks]) => {
    const laneEnds = []
    const items = [...ownerTasks].sort((a, b) => a.start_date.localeCompare(b.start_date) || a.end_date.localeCompare(b.end_date)).map(task => {
      let lane = laneEnds.findIndex(endDate => endDate < task.start_date)
      if (lane < 0) lane = laneEnds.length
      laneEnds[lane] = task.end_date
      return { task, lane }
    })
    return { name, items, laneCount: laneEnds.length }
  }).sort((a, b) => a.name.localeCompare(b.name, 'zh-CN'))
})
function barStyle(task, lane = 0) { const start = parseDate(task.start_date); const end = parseDate(task.end_date); const origin = rangeStart.value; const startOffset = Math.round((start - origin) / 86400000); const span = Math.max(1, Math.round((end - start) / 86400000) + 1); const left = Math.max(0, startOffset); const right = Math.min(rangeDays, startOffset + span); const visible = Math.max(0, right - left); return { gridColumn: `${left + 1} / ${right + 1}`, gridRow: lane + 1, display: visible ? 'flex' : 'none', backgroundColor: task.color || '#338ced', opacity: taskStatus(task) === '未进行' ? '.88' : '1' } }
async function loadTasks() { loading.value = true; try { const res = await fetchGanttTasks(); if (res.code === 0) tasks.value = (res.data || []).map(task => !task.color || task.color.toLowerCase() === '#687386' ? { ...task, color: randomTaskColor() } : task); else ElMessage.error(res.message || '任务加载失败') } catch (e) { ElMessage.error(e.message || '任务加载失败') } finally { loading.value = false } }
async function loadUserOptions() { usersLoading.value = true; try { const res = await fetchUserList(); if (res.code !== 0) throw new Error(res.message || '用户列表加载失败'); userOptions.value = (res.data || []).filter(user => Number(user.user_status) === 1).map(user => ({ value: user.user_cn_name || user.user_name, label: user.user_cn_name && user.user_cn_name !== user.user_name ? `${user.user_cn_name}（${user.user_name}）` : user.user_name })) } catch (e) { userOptions.value = []; ElMessage.error(e.message || '用户列表加载失败') } finally { usersLoading.value = false } }
function openCreate() { editingId.value = null; Object.assign(form, blankForm()); dialogVisible.value = true }
function openEdit(task) { editingId.value = task.id; Object.assign(form, { ...task }); dialogVisible.value = true }
async function saveTask() { try { await formRef.value.validate(); if (form.end_date < form.start_date) { ElMessage.warning('结束日期不能早于开始日期'); return } if (Boolean(form.dev_start_date) !== Boolean(form.dev_end_date)) { ElMessage.warning('开发时间请同时填写开始和结束日期'); return } if (form.dev_start_date && form.dev_end_date < form.dev_start_date) { ElMessage.warning('开发结束时间不能早于开始时间'); return } saving.value = true; const payload = { ...form, color: form.color || randomTaskColor() }; const res = editingId.value ? await updateGanttTask(editingId.value, payload) : await createGanttTask(payload); if (res.code !== 0) throw new Error(res.message || '保存失败'); ElMessage.success(editingId.value ? '任务已更新' : '任务已创建'); dialogVisible.value = false; await loadTasks() } catch (e) { if (e !== false) ElMessage.error(e.message || '请检查表单') } finally { saving.value = false } }
async function handleCommand(command, task) { try { await ElMessageBox.confirm(`确定删除“${task.name}”吗？删除后无法恢复。`, '删除任务', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }); const res = await deleteGanttTask(task.id); if (res.code !== 0) throw new Error(res.message || '删除失败'); ElMessage.success('任务已删除'); await loadTasks() } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '删除失败') } }
function shiftRange(daysCount) { const d = new Date(rangeStart.value); d.setDate(d.getDate() + daysCount); rangeStart.value = d }
function resetRange() { const current = new Date(); rangeStart.value = new Date(current.getFullYear(), current.getMonth(), current.getDate() - 3) }
onMounted(() => { loadTasks(); loadUserOptions() })
</script>

<style scoped>
.gantt-page{--ink:#d8deeb;--muted:#929db3;--line:#29385a;color:var(--ink);margin:-20px;width:calc(100% + 40px);padding:24px;min-height:calc(100% + 40px);background:#171b2d;color-scheme:dark}.page-head{display:flex;align-items:center;justify-content:space-between;gap:18px;margin:0 0 14px;padding:14px 30px 14px 18px;border:1px solid #2a3654;border-radius:10px;background:#1c2135}.eyebrow{color:#8793ad;font-size:9px;letter-spacing:1.5px;font-weight:700}h1{font-size:23px;letter-spacing:-.4px;margin:4px 0 2px;font-weight:700;color:#e0e6f2}.page-head p{font-size:12px;color:#9aa6bd;margin:0}.head-actions{display:flex;gap:10px;align-items:center}.head-actions :deep(.el-button--primary){--el-button-bg-color:#3b68aa;--el-button-border-color:#3b68aa;--el-button-hover-bg-color:#4a78bb;--el-button-hover-border-color:#4a78bb;--el-button-active-bg-color:#315893;--el-button-active-border-color:#315893}.filter-select{width:140px}.gantt-page :deep(.el-button:not(.el-button--primary)){--el-button-text-color:#b1bbc8;--el-button-hover-text-color:#e0e5ec;--el-button-hover-bg-color:#2b3450;--el-button-bg-color:#252a40;--el-button-border-color:#34405f}.filter-select :deep(.el-select__wrapper){box-shadow:0 0 0 1px #34405f inset;background:#252a40}.filter-select :deep(.el-select__placeholder){color:#a5aec3}.summary-row{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-bottom:14px}.summary-card{background:#1d2339;border:1px solid #2b3858;border-radius:9px;padding:13px 16px;box-shadow:0 2px 8px #080d1a55;min-height:82px;display:flex;flex-direction:column;align-items:flex-start}.summary-label{font-size:11px;color:#a0abc1}.summary-card strong{font-size:23px;line-height:1.25;margin:4px 0 1px;font-variant-numeric:tabular-nums;color:#e0e5ec}.summary-card strong small{font-size:14px;margin-left:2px}.summary-note{font-size:10px;color:#818c9a}.total-text{color:#c3a5ff!important}.blue-text{color:#8bb8e8!important}.green-text{color:#82d6ae!important}.pending-text{color:#f2bd68!important}.summary-progress{height:5px;width:100%;background:#edf1f7;border-radius:6px;margin-top:7px;overflow:hidden}.summary-progress i{display:block;height:100%;background:#4f8df7;border-radius:6px}.timeline-card{background:#171e34;border:1px solid #2a385b;border-radius:10px;overflow:hidden;box-shadow:0 4px 14px #080d1a66}.timeline-toolbar{height:52px;display:flex;align-items:center;justify-content:space-between;padding:0 16px;border-bottom:1px solid var(--line);background:#1c2135}.range-control,.toolbar-right{display:flex;align-items:center;gap:9px}.range-control strong{font-size:12px;color:#62718a;margin-left:8px;font-weight:600}.toolbar-right{font-size:12px;color:var(--muted)}.legend-dot{width:8px;height:8px;border-radius:50%;background:#71869a}.gantt-scroll{overflow:auto}.gantt-board{min-width:calc(var(--label-width) + var(--day-width) * 11)}.timeline-head{display:flex;height:58px;background:#1e3a63;border-bottom:1px solid #2c4b77}.task-label-head{width:var(--label-width);flex:0 0 var(--label-width);padding:12px 16px;display:flex;align-items:center;color:#9ba7b5;font-size:11px;font-weight:600;border-right:1px solid var(--line)}.days-head{display:grid;grid-template-columns:repeat(11,minmax(var(--day-width),1fr));flex:1}.day-cell{border-right:1px solid #18315a;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;color:#c4ccd6;font-family:ui-monospace,SFMono-Regular,Menlo,monospace}.day-cell b{font-size:12px;font-weight:600}.day-cell small{font-size:10px;color:#7f8b9b}.day-cell.weekend{background:#1b355a}.day-cell.today{background:#244574}.day-cell.today b,.day-cell.today small{color:#a9ceff}.group-row{height:40px;background:#f4f7fb;display:flex;align-items:center;gap:9px;padding:0 15px;border-bottom:1px solid #e9eef5;color:#34435b;font-size:12px;font-weight:700}.group-caret{font-size:14px;color:#8492a7}.group-add{margin-left:auto;font-size:11px}.person-row{display:flex;min-height:var(--person-row-height);border-bottom:1px solid #233a65;background:#17213b}.person-info{width:var(--label-width);flex:0 0 var(--label-width);display:flex;align-items:center;gap:10px;padding:10px 14px 10px 17px;border-right:1px solid #294675;background:#1e3a63;min-width:0}.person-avatar{width:30px;height:30px;border-radius:50%;display:grid;place-items:center;flex:none;background:#31537f;color:#c5dcff;font-size:13px;font-weight:700}.person-meta{min-width:0;display:flex;flex-direction:column;gap:4px}.person-meta strong{font-size:12px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.person-meta small{font-size:10px;color:#929eae}.more-btn{font-weight:700;font-size:17px;letter-spacing:1px;padding:4px;color:#8492a7}.track{position:relative;display:grid;grid-template-columns:repeat(11,minmax(var(--day-width),1fr));flex:1;min-width:0;align-items:stretch}.track-cell{border-right:1px solid #14213e}.track-cell.weekend{background:#182440}.track-cell.today{background:#203a62}.task-bars-layer{position:absolute;inset:0;display:grid;grid-template-columns:repeat(11,minmax(var(--day-width),1fr));grid-template-rows:repeat(var(--lane-count),38px);pointer-events:none}.task-bar{display:flex;align-self:start;align-items:center;justify-content:space-between;gap:6px;min-width:0;height:30px;box-sizing:border-box;margin:4px 4px 0;border:0;border-radius:6px;overflow:hidden;cursor:pointer;text-align:left;color:#fff;box-shadow:0 2px 5px #1d35571a;padding:0 9px;white-space:nowrap;pointer-events:auto}.task-bar:hover{filter:brightness(.96);z-index:2}.bar-progress{position:absolute;inset:0 auto 0 0;background:#ffffff2b}.bar-text{position:relative;font-size:12px;font-weight:600;overflow:hidden;text-overflow:ellipsis;display:block;min-width:0;flex:1}.bar-more{border:0;background:transparent;color:#fff;font-weight:700;letter-spacing:1px;padding:0 1px;cursor:pointer;opacity:.85;flex:none}.bar-more:hover{opacity:1}.timeline-foot{display:flex;justify-content:space-between;padding:12px 18px;color:#98a4b4;font-size:11px}.field-hint{color:#99a5b5;font-size:11px;line-height:1.4;margin-top:5px}.form-grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}.form-grid :deep(.el-form-item){min-width:0}.form-grid :deep(.el-slider){padding:0 8px}.form-grid :deep(.el-slider__input){width:90px}.form-grid :deep(.el-slider__runway){margin-right:108px}@media(max-width:800px){.gantt-page{padding:14px 12px}.page-head{align-items:flex-start;gap:12px;flex-direction:column}.head-actions{width:100%}.filter-select{flex:1}.summary-row{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.summary-card{padding:13px}.timeline-toolbar{padding:0 12px}.gantt-board{--label-width:130px!important}.task-label-head,.person-info{width:130px;flex-basis:130px}.timeline-foot{gap:12px;flex-direction:column}.form-grid{grid-template-columns:1fr;gap:0}}
:global(.gantt-dialog.el-dialog){background:#1c2135;border:1px solid #2b3d65;border-radius:10px;color:#d8dee7}.gantt-dialog :deep(.el-dialog__title),.gantt-dialog :deep(.el-form-item__label){color:#d1d8e1}.gantt-dialog :deep(.el-dialog__headerbtn .el-dialog__close){color:#98a4b3}.gantt-dialog :deep(.el-input__wrapper),.gantt-dialog :deep(.el-select__wrapper),.gantt-dialog :deep(.el-textarea__inner){background:#252a40;box-shadow:0 0 0 1px #39466a inset;color:#d8deeb}.gantt-dialog :deep(.el-input__inner),.gantt-dialog :deep(.el-textarea__inner){color:#d8dee7}.gantt-dialog :deep(.el-input__inner::placeholder),.gantt-dialog :deep(.el-textarea__inner::placeholder){color:#788493}.gantt-dialog :deep(.el-dialog__footer){border-top:1px solid #343b46;padding-top:16px}/* 统一为轻盈的雾白 + 靛蓝主题，降低大面积深色带来的压迫感 */
.gantt-page{--ink:#26354a;--muted:#738198;--line:#e7edf5;color:var(--ink);background:#f4f7fb;color-scheme:light}
.page-head{background:#fff;border-color:#e4eaf2;box-shadow:0 2px 8px #26354a08}
.eyebrow{color:#7185a4}h1{color:#26354a}.page-head p{color:#78869b}
.head-actions :deep(.el-button--primary){--el-button-bg-color:#5579e8;--el-button-border-color:#5579e8;--el-button-hover-bg-color:#466bd8;--el-button-hover-border-color:#466bd8;--el-button-active-bg-color:#3d5fc4;--el-button-active-border-color:#3d5fc4}
.gantt-page :deep(.el-button:not(.el-button--primary)){--el-button-text-color:#61718a;--el-button-hover-text-color:#33445e;--el-button-hover-bg-color:#eef3fb;--el-button-bg-color:#fff;--el-button-border-color:#e1e8f1}
.filter-select :deep(.el-select__wrapper){box-shadow:0 0 0 1px #dce4ef inset;background:#fff}.filter-select :deep(.el-select__placeholder){color:#7b8799}
.summary-card{background:#fff;border-color:#e5ebf3;box-shadow:0 3px 12px #253b5b08}.summary-label{color:#75839a}.summary-card strong{color:#26354a}.summary-note{color:#98a3b3}
.total-text{color:#667fe0!important}.blue-text{color:#4d83d5!important}.green-text{color:#42a786!important}.pending-text{color:#d49a43!important}
.timeline-card{background:#fff;border-color:#e3eaf3;box-shadow:0 4px 16px #253b5b0a}.timeline-toolbar{background:#fff;border-bottom-color:#e8edf4}.range-control strong{color:#60728d}.toolbar-right{color:#7e8ba0}.legend-dot{background:#6484d8}
.timeline-head{background:#f1f5fc;border-bottom-color:#e4eaf3}.task-label-head{color:#53647d;border-right-color:#e3eaf3}.day-cell{border-right-color:#e9eef5;color:#455873}.day-cell small{color:#8d99aa}.day-cell.weekend{background:#f7f9fc}.day-cell.today{background:#e8efff}.day-cell.today b,.day-cell.today small{color:#4969c8}
.person-row{border-bottom-color:#edf1f6;background:#fff}.person-info{border-right-color:#e5ebf3;background:#f8faff}.person-avatar{background:#e5edff;color:#4e6fca}.person-meta strong{color:#35465f}.person-meta small{color:#8a97a9}.track-cell{border-right-color:#edf1f6}.track-cell.weekend{background:#fafbfd}.track-cell.today{background:#f0f4ff}.task-bar{box-shadow:0 2px 6px #29446a20}.task-bar:hover{filter:brightness(.97)}
.timeline-foot{color:#8491a4}.field-hint{color:#8491a4}
:global(.gantt-dialog.el-dialog){background:#fff;border:1px solid #e2e8f1;border-radius:14px;color:#26354a;box-shadow:0 20px 60px #14223b33}
.gantt-dialog :deep(.el-dialog__title),.gantt-dialog :deep(.el-form-item__label){color:#34445d}.gantt-dialog :deep(.el-dialog__headerbtn .el-dialog__close){color:#8491a4}
.gantt-dialog :deep(.el-input__wrapper),.gantt-dialog :deep(.el-select__wrapper),.gantt-dialog :deep(.el-textarea__inner){background:#fff;box-shadow:0 0 0 1px #dce4ef inset;color:#34445d}
.gantt-dialog :deep(.el-input__wrapper.is-focus),.gantt-dialog :deep(.el-select__wrapper.is-focused),.gantt-dialog :deep(.el-textarea__inner:focus){box-shadow:0 0 0 1px #6685e8 inset,0 0 0 3px #6685e81a}
.gantt-dialog :deep(.el-input__inner),.gantt-dialog :deep(.el-textarea__inner){color:#34445d}.gantt-dialog :deep(.el-input__inner::placeholder),.gantt-dialog :deep(.el-textarea__inner::placeholder){color:#a0aabc}.gantt-dialog :deep(.el-dialog__footer){border-top:1px solid #edf1f6;padding-top:16px}
</style>
