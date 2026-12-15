import { requestWithToken } from '../../common/request.js'

const BASE = '/api/gantt/tasks'

async function parseResponse(res) {
  const type = res.headers.get('content-type') || ''
  if (!type.includes('application/json')) {
    if (res.status >= 500) {
      throw new Error(`甘特图后端发生服务器错误（HTTP ${res.status}）。已检查并修复任务表缺失问题；如仍出现，请查看 backend/logs/django_runserver.log。`)
    }
    throw new Error(`甘特图接口返回了非 JSON 响应（HTTP ${res.status}），请确认接口地址：${BASE}/`)
  }
  return res.json()
}

export async function fetchGanttTasks() {
  const res = await requestWithToken(`${BASE}/`)
  return parseResponse(res)
}

export async function createGanttTask(body) {
  const res = await requestWithToken(`${BASE}/`, { method: 'POST', body: JSON.stringify(body) })
  return parseResponse(res)
}

export async function updateGanttTask(id, body) {
  const res = await requestWithToken(`${BASE}/${id}/`, { method: 'PUT', body: JSON.stringify(body) })
  return parseResponse(res)
}

export async function deleteGanttTask(id) {
  const res = await requestWithToken(`${BASE}/${id}/`, { method: 'DELETE' })
  return parseResponse(res)
}
