/**
 * 4D 工程时序接口封装
 *
 * 后端统一返回 { code, data }；这里只做参数拼装与错误归一。
 */
const BASE = '/api/twin/eng'

function toQuery(params = {}) {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue
    search.set(key, String(value))
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

async function request(path, params) {
  const response = await fetch(`${BASE}${path}${toQuery(params)}`)
  if (!response.ok) {
    const detail = await response.text().catch(() => '')
    throw new Error(`请求失败 ${response.status} ${detail}`)
  }
  const payload = await response.json()
  if (payload.code !== 0) throw new Error(payload.message || '接口返回异常')
  return payload.data
}

export function fetchMeta() {
  return request('/meta')
}

export function fetchObjects(params = {}) {
  return request('/objects', params)
}

export function fetchIntervals(params = {}) {
  return request('/intervals', params)
}

export function fetchState(params = {}) {
  return request('/state', { with_deviation: false, ...params })
}

export function fetchGantt(params = {}) {
  return request('/gantt', params)
}

export function fetchTimeline(params = {}) {
  return request('/timeline', params)
}

export function fetchCompare(params = {}) {
  return request('/compare', params)
}
