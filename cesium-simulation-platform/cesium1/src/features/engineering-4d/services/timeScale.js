/**
 * 时间轴刻度与坐标换算（纯函数）
 *
 * 约定：时间一律 epoch 毫秒；显示按 UTC+8。
 * 刻度档位与设计 v2 §10.2 一致，按"每天占多少像素"自动切换。
 */
export const HOUR = 3600 * 1000
export const DAY = 24 * HOUR
const TZ_OFFSET = 8 * HOUR

export const TICK_LEVELS = [
  { id: 'shift', minPxPerDay: 4000, stepMs: 8 * HOUR, label: 'shift' },
  { id: 'day', minPxPerDay: 600, stepMs: DAY, label: 'day' },
  { id: 'week', minPxPerDay: 120, stepMs: 7 * DAY, label: 'week' },
  { id: 'month', minPxPerDay: 25, stepMs: 30 * DAY, label: 'month' },
  { id: 'quarter', minPxPerDay: 6, stepMs: 91 * DAY, label: 'quarter' },
  { id: 'year', minPxPerDay: 0, stepMs: 365 * DAY, label: 'year' }
]

export function pickTickLevel(pxPerDay) {
  const value = Number(pxPerDay)
  if (!Number.isFinite(value) || value <= 0) return TICK_LEVELS[TICK_LEVELS.length - 1]
  return (
    TICK_LEVELS.find(level => value >= level.minPxPerDay) || TICK_LEVELS[TICK_LEVELS.length - 1]
  )
}

/** 档位还要受可视跨度约束：跨度不足 2 个刻度时自动降一档，避免只剩一个刻度 */
export function pickTickLevelForView(view) {
  let level = pickTickLevel(pxPerDay(view))
  const span = spanMs(view)
  let index = TICK_LEVELS.indexOf(level)
  while (index > 0 && level.stepMs > span / 2) {
    index -= 1
    level = TICK_LEVELS[index]
  }
  return level
}

export function spanMs(view) {
  return Math.max(1, Number(view.endMs) - Number(view.startMs))
}

export function pxPerDay(view) {
  return (Number(view.width) || 1) / (spanMs(view) / DAY)
}

export function msToX(ms, view) {
  return ((Number(ms) - Number(view.startMs)) / spanMs(view)) * Number(view.width)
}

export function xToMs(x, view) {
  return Number(view.startMs) + (Number(x) / (Number(view.width) || 1)) * spanMs(view)
}

export function clampView(view, bounds, minSpanMs = 8 * HOUR) {
  const lower = Number(bounds.startMs)
  const total = Math.max(minSpanMs, Number(bounds.endMs) - lower)
  const span = Math.min(Math.max(Number(view.endMs) - Number(view.startMs), minSpanMs), total)
  const maxStart = Number(bounds.endMs) - span
  const start = Math.min(Math.max(Number(view.startMs), lower), Math.max(lower, maxStart))
  return { ...view, startMs: start, endMs: start + span }
}

/** 以鼠标位置为锚点缩放：锚点下的时间保持不变 */
export function zoomAt(view, anchorX, factor, bounds, minSpanMs = 8 * HOUR) {
  const anchorMs = xToMs(anchorX, view)
  const ratio = Math.max(0.05, Math.min(20, Number(factor) || 1))
  const nextSpan = spanMs(view) / ratio
  const leftRatio = Number(anchorX) / (Number(view.width) || 1)
  const startMs = anchorMs - nextSpan * leftRatio
  return clampView({ ...view, startMs, endMs: startMs + nextSpan }, bounds, minSpanMs)
}

export function panBy(view, deltaPx, bounds) {
  const deltaMs = (Number(deltaPx) / (Number(view.width) || 1)) * spanMs(view)
  return clampView(
    {
      ...view,
      startMs: Number(view.startMs) + deltaMs,
      endMs: Number(view.endMs) + deltaMs
    },
    bounds
  )
}

function localParts(ms) {
  const date = new Date(Number(ms) + TZ_OFFSET)
  return {
    year: date.getUTCFullYear(),
    month: date.getUTCMonth() + 1,
    day: date.getUTCDate(),
    hour: date.getUTCHours()
  }
}

function pad(value) {
  return value < 10 ? `0${value}` : String(value)
}

/** 对齐到本地时区边界后生成主刻度 */
export function generateTicks(view, level = pickTickLevelForView(view)) {
  const step = level.stepMs
  const offset = step >= DAY ? 0 : TZ_OFFSET
  const first = Math.ceil((Number(view.startMs) - offset) / step) * step + offset
  const ticks = []
  for (let ms = first; ms <= Number(view.endMs); ms += step) {
    ticks.push({ ms, x: msToX(ms, view), label: formatTick(ms, level) })
  }
  return ticks
}

export function formatTick(ms, level) {
  const p = localParts(ms)
  switch (level.id) {
    case 'shift':
      return `${pad(p.month)}-${pad(p.day)} ${pad(p.hour)}时`
    case 'day':
      return `${pad(p.month)}-${pad(p.day)}`
    case 'week':
      return `${pad(p.month)}-${pad(p.day)}`
    case 'month':
      return `${p.year}-${pad(p.month)}`
    case 'quarter':
      return `${p.year} Q${Math.floor((p.month - 1) / 3) + 1}`
    default:
      return String(p.year)
  }
}

export function formatDateTime(ms, withTime = false) {
  const p = localParts(ms)
  const date = `${p.year}-${pad(p.month)}-${pad(p.day)}`
  return withTime ? `${date} ${pad(p.hour)}:00` : date
}
