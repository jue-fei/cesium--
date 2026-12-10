/**
 * 4D 状态解析（纯函数，前端只插值、不归约）
 *
 * 与后端 app/services/eng/reducer.py::resolve 同一公式：
 *   - 区间左闭右开 [valid_from, valid_to)
 *   - 取最后一个 valid_from <= T 的区间
 *   - 有下一段且阶段相同 → 线性插值；否则取本段起点进度
 *
 * 注意：后端返回的 intervals 已经是「当前有效」集合（tx_to_ms IS NULL），
 * 因此这里不再判断 valid_to——末段天然是开区间。
 */

function findIndex(starts, tMs) {
  let lo = 0
  let hi = starts.length - 1
  let found = -1
  while (lo <= hi) {
    const mid = (lo + hi) >> 1
    if (starts[mid] <= tMs) {
      found = mid
      lo = mid + 1
    } else {
      hi = mid - 1
    }
  }
  return found
}

export function resolveState(intervals, tMs) {
  if (!intervals || intervals.length === 0) return null
  const time = Number(tMs)
  if (!Number.isFinite(time)) return null

  const starts = intervals.map(row => Number(row.valid_from_ms))
  const index = findIndex(starts, time)
  if (index < 0) return null

  const row = intervals[index]
  const next = index + 1 < intervals.length ? intervals[index + 1] : null
  let progress = Number(row.progress_from) || 0

  if (next && next.stage === row.stage) {
    const span = Number(next.valid_from_ms) - Number(row.valid_from_ms)
    if (span > 0) {
      const ratio = Math.max(0, Math.min(1, (time - Number(row.valid_from_ms)) / span))
      progress =
        Number(row.progress_from) + (Number(next.progress_from) - Number(row.progress_from)) * ratio
    }
  }

  return {
    object_id: row.object_id,
    stage: row.stage,
    progress: Math.round(progress * 1e9) / 1e9,
    progress_from: Number(row.progress_from),
    valid_from_ms: Number(row.valid_from_ms),
    valid_to_ms: row.valid_to_ms == null ? null : Number(row.valid_to_ms),
    attrs: row.attrs || {},
    data_quality: row.data_quality || 'reported'
  }
}

/** 把 /intervals 的扁平数组按对象分组并排序，供 resolveState 使用 */
export function groupIntervals(rows) {
  const grouped = new Map()
  for (const row of rows || []) {
    const key = row.object_id
    if (!grouped.has(key)) grouped.set(key, [])
    grouped.get(key).push(row)
  }
  for (const list of grouped.values()) {
    list.sort((a, b) => Number(a.valid_from_ms) - Number(b.valid_from_ms))
  }
  return grouped
}

/** 一次解析全部对象；T 之前尚未出现的对象不出现在结果里 */
export function resolveAll(grouped, tMs) {
  const result = {}
  for (const [objectId, intervals] of grouped.entries()) {
    const state = resolveState(intervals, tMs)
    if (state) result[objectId] = state
  }
  return result
}

/** 对象在显示时间窗内是否"跨过区间边界"——用于决定是否需要重绘 */
export function crossedBoundary(intervals, fromMs, toMs) {
  if (!intervals || intervals.length === 0) return false
  for (const row of intervals) {
    const ts = Number(row.valid_from_ms)
    if (ts > fromMs && ts <= toMs) return true
  }
  return false
}
