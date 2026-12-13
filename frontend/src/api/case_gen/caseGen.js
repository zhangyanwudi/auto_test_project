import { requestWithToken } from '../../common/request.js'

const BASE = '/api/case_gen'

/** 需求文本生成草稿用例 */
export async function generateDraft(body) {
  const res = await requestWithToken(`${BASE}/generate/`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  return res.json()
}

/** 草稿用例列表 */
export async function fetchDraftList() {
  const res = await requestWithToken(`${BASE}/drafts/`)
  return res.json()
}

/** 草稿转为正式用例（同名正式用例会被覆盖） */
export async function promoteDraft(id) {
  const res = await requestWithToken(`${BASE}/drafts/${id}/promote/`, {
    method: 'POST',
  })
  return res.json()
}

/** 记录一条人工修正，之后生成时作为约束注入 */
export async function addCorrection(body) {
  const res = await requestWithToken(`${BASE}/corrections/`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  return res.json()
}

/** 最近的人工修正记录 */
export async function fetchCorrections() {
  const res = await requestWithToken(`${BASE}/corrections/list/`)
  return res.json()
}

/** 草稿下的全部用例 */
export async function fetchDraftCases(draftId) {
  const res = await requestWithToken(`${BASE}/drafts/${draftId}/cases/`)
  return res.json()
}

/** 保存单条用例（整体替换字段） */
export async function saveDraftCase(draftId, nodeId, body) {
  const res = await requestWithToken(`${BASE}/drafts/${draftId}/cases/${nodeId}/`, {
    method: 'PUT',
    body: JSON.stringify(body),
  })
  return res.json()
}

/** AI 局部重写：返回建议，不落库 */
export async function rewriteDraftCase(draftId, nodeId, instruction) {
  const res = await requestWithToken(`${BASE}/drafts/${draftId}/cases/${nodeId}/rewrite/`, {
    method: 'POST',
    body: JSON.stringify({ instruction }),
  })
  return res.json()
}

/** 查询生成任务进度 */
export async function fetchJobStatus(jobId) {
  const res = await requestWithToken(`${BASE}/jobs/${jobId}/`)
  return res.json()
}

/** 提交需求分析（模块拆分 + 需求质检） */
export async function analyzeRequirement(body) {
  const res = await requestWithToken(`${BASE}/analyze/`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  return res.json()
}

/** 需求分析结果 */
export async function fetchAnalysis(analysisId) {
  const res = await requestWithToken(`${BASE}/analyses/${analysisId}/`)
  return res.json()
}

/** 保存质检问题的处理方式，decisions: { Q1: '已修正' } */
export async function saveAnalysisDecisions(analysisId, decisions) {
  const res = await requestWithToken(`${BASE}/analyses/${analysisId}/decisions/`, {
    method: 'PUT',
    body: JSON.stringify({ decisions }),
  })
  return res.json()
}

/** 确认分析，开始生成测试点和用例 */
export async function confirmAnalysis(analysisId) {
  const res = await requestWithToken(`${BASE}/analyses/${analysisId}/confirm/`, {
    method: 'POST',
  })
  return res.json()
}

/** 问题模式库：每个模式的级别、确认次数、文档数、撤销次数 */
export async function fetchPatterns() {
  const res = await requestWithToken(`${BASE}/patterns/`)
  return res.json()
}

/** 人工修改一条需求的标题、原文或规则。受影响的质检问题会被标记为需复核 */
export async function updateAnalysisRequirement(analysisId, reqId, body) {
  const res = await requestWithToken(`${BASE}/analyses/${analysisId}/requirements/${reqId}/`, {
    method: 'PUT',
    body: JSON.stringify(body),
  })
  return res.json()
}
