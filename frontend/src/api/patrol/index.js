/**
 * 页面 AI 巡检工作台 API（自动带 token，见 common/request.js）
 */
import { requestWithToken } from '../../common/request.js'

const BASE = '/api/patrol'

async function json(res) {
  return res.json()
}

/** 项目列表（环境、账号、数据前缀由项目带出） */
export async function fetchProjects() {
  return json(await requestWithToken(`${BASE}/projects/`))
}

/** 检查项目前置条件（异步任务，结果通过 fetchJob 轮询） */
export async function prepareProject(project) {
  return json(await requestWithToken(`${BASE}/projects/prepare/`, {
    method: 'POST',
    body: JSON.stringify({ project }),
  }))
}

/** 会话列表 */
export async function fetchSessions() {
  return json(await requestWithToken(`${BASE}/sessions/`))
}

/** 按用例名称判断流程：已存在用例 / 临时探索会话 / 全新探索 */
export async function lookupSession(name) {
  return json(await requestWithToken(`${BASE}/sessions/lookup/?name=${encodeURIComponent(name)}`))
}

/** 新建会话 */
export async function createSession(body) {
  return json(await requestWithToken(`${BASE}/sessions/`, {
    method: 'POST',
    body: JSON.stringify(body),
  }))
}

/** 用例名称下拉搜索：正式用例 + 临时用例 */
export async function fetchCaseNames(q = '') {
  return json(await requestWithToken(`${BASE}/cases/search/?q=${encodeURIComponent(q)}`))
}

/** 会话详情 */
export async function fetchSession(id) {
  return json(await requestWithToken(`${BASE}/sessions/${id}/`))
}

/** 提交描述启动探索；带 seq + supplement 时为断点续探 */
export async function exploreSession(id, body) {
  return json(await requestWithToken(`${BASE}/sessions/${id}/explore/`, {
    method: 'POST',
    body: JSON.stringify(body),
  }))
}

/** 在工作台会话中修复指定用例 */
export async function repairSession(id, body) {
  return json(await requestWithToken(`${BASE}/sessions/${id}/repair/`, {
    method: 'POST',
    body: JSON.stringify(body),
  }))
}

/** 清空页面对话，同时清空提交给 AI 的上下文（之后对话不带历史） */
export async function clearChat(id) {
  return json(await requestWithToken(`${BASE}/sessions/${id}/clear-chat/`, {
    method: 'POST',
  }))
}

/** 整流程回放验证 */
export async function verifySession(id) {
  return json(await requestWithToken(`${BASE}/sessions/${id}/verify/`, {
    method: 'POST',
  }))
}

/** 生成用例（回放通过后才允许） */
export async function generateCase(id) {
  return json(await requestWithToken(`${BASE}/sessions/${id}/generate/`, {
    method: 'POST',
  }))
}

/** 写入边界确认 */
export async function confirmWrite(id, body = {}) {
  return json(await requestWithToken(`${BASE}/sessions/${id}/confirm/`, {
    method: 'POST',
    body: JSON.stringify(body),
  }))
}

/** 任务快照（步骤事件） */
export async function fetchJob(jobId) {
  return json(await requestWithToken(`${BASE}/jobs/${jobId}/`))
}

/** 用例库 */
export async function fetchCases(params = {}) {
  const qs = new URLSearchParams(params).toString()
  return json(await requestWithToken(`${BASE}/cases/${qs ? '?' + qs : ''}`))
}

export async function fetchCaseExpectedJson(id) {
  return json(await requestWithToken(`${BASE}/cases/${encodeURIComponent(id)}/expected-json/`))
}

export async function saveCaseExpectedJson(id, dataText) {
  return json(await requestWithToken(`${BASE}/cases/${encodeURIComponent(id)}/expected-json/`, {
    method: 'PUT',
    body: JSON.stringify({ data: dataText }),
  }))
}

export async function runCase(id, headed = false, confirmEffects = false) {
  return json(await requestWithToken(`${BASE}/cases/${encodeURIComponent(id)}/run/`, {
    method: 'POST',
    body: JSON.stringify({ headed, confirm_effects: confirmEffects }),
  }))
}

export async function repairCase(id, body = {}) {
  return json(await requestWithToken(`${BASE}/cases/${id}/repair/`, {
    method: 'POST',
    body: JSON.stringify(body),
  }))
}

export async function rollbackCase(id, version) {
  return json(await requestWithToken(`${BASE}/cases/${id}/rollback/${version}/`, {
    method: 'POST',
  }))
}

export async function fetchCaseRuns(id) {
  return json(await requestWithToken(`${BASE}/cases/${encodeURIComponent(id)}/runs/`))
}

export async function fetchCaseRun(id, runId) {
  return json(await requestWithToken(
    `${BASE}/cases/${encodeURIComponent(id)}/runs/${encodeURIComponent(runId)}/`,
  ))
}

/** 共享缓存（kol_sys.json） */
export async function fetchCache() {
  return json(await requestWithToken(`${BASE}/cache/`))
}

export async function saveCache(content) {
  return json(await requestWithToken(`${BASE}/cache/`, {
    method: 'PUT',
    body: JSON.stringify({ content }),
  }))
}

/** 测试套 */
export async function fetchSuites() {
  return json(await requestWithToken(`${BASE}/suites/`))
}

export async function createSuite(body) {
  return json(await requestWithToken(`${BASE}/suites/`, {
    method: 'POST',
    body: JSON.stringify(body),
  }))
}

export async function fetchSuite(id) {
  return json(await requestWithToken(`${BASE}/suites/${id}/`))
}

export async function updateSuite(id, body) {
  return json(await requestWithToken(`${BASE}/suites/${id}/`, {
    method: 'PUT',
    body: JSON.stringify(body),
  }))
}

export async function deleteSuite(id) {
  return json(await requestWithToken(`${BASE}/suites/${id}/`, { method: 'DELETE' }))
}

export async function runSuite(id, headed = false, confirmEffects = false) {
  return json(await requestWithToken(`${BASE}/suites/${id}/run/`, {
    method: 'POST',
    body: JSON.stringify({ headed, confirm_effects: confirmEffects }),
  }))
}
