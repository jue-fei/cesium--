import { describe, expect, it } from 'vitest'

import {
  DAY,
  clampView,
  formatTick,
  generateTicks,
  msToX,
  pickTickLevel,
  pickTickLevelForView,
  pxPerDay,
  xToMs,
  zoomAt
} from '../timeScale.js'

const BOUNDS = { startMs: 0, endMs: 3 * 365 * DAY }

describe('坐标换算', () => {
  const view = { startMs: 0, endMs: 100 * DAY, width: 1000 }

  it('毫秒与像素往返一致', () => {
    expect(msToX(50 * DAY, view)).toBeCloseTo(500, 6)
    expect(xToMs(500, view)).toBeCloseTo(50 * DAY, 3)
    expect(xToMs(msToX(37 * DAY, view), view)).toBeCloseTo(37 * DAY, 3)
  })

  it('每天像素随缩放变化', () => {
    expect(pxPerDay(view)).toBeCloseTo(10, 6)
    expect(pxPerDay({ ...view, endMs: 10 * DAY })).toBeCloseTo(100, 6)
  })
})

describe('刻度档位', () => {
  it('按边界切换', () => {
    expect(pickTickLevel(4000).id).toBe('shift')
    expect(pickTickLevel(3999).id).toBe('day')
    expect(pickTickLevel(600).id).toBe('day')
    expect(pickTickLevel(599).id).toBe('week')
    expect(pickTickLevel(120).id).toBe('week')
    expect(pickTickLevel(119).id).toBe('month')
    expect(pickTickLevel(25).id).toBe('month')
    expect(pickTickLevel(24).id).toBe('quarter')
    expect(pickTickLevel(6).id).toBe('quarter')
    expect(pickTickLevel(5).id).toBe('year')
  })

  it('刻度有序、在可视范围内、标签非空', () => {
    const view = { startMs: 0, endMs: 30 * DAY, width: 600 }
    const level = pickTickLevelForView(view)
    const ticks = generateTicks(view, level)
    expect(ticks.length).toBeGreaterThan(2)
    for (let i = 1; i < ticks.length; i += 1) {
      expect(ticks[i].ms).toBeGreaterThan(ticks[i - 1].ms)
    }
    expect(ticks[0].ms).toBeGreaterThanOrEqual(view.startMs)
    expect(ticks[ticks.length - 1].ms).toBeLessThanOrEqual(view.endMs)
    expect(ticks.every(tick => tick.label.length > 0)).toBe(true)
  })

  it('月刻度标签带年份', () => {
    expect(formatTick(Date.UTC(2026, 2, 15) - 8 * 3600 * 1000, { id: 'month' })).toBe('2026-03')
  })
})

describe('缩放与平移', () => {
  const view = { startMs: 0, endMs: 100 * DAY, width: 1000 }

  it('缩放时鼠标下的时间不动', () => {
    const anchorX = 320
    const before = xToMs(anchorX, view)
    const zoomed = zoomAt(view, anchorX, 2.5, BOUNDS)
    expect(xToMs(anchorX, zoomed)).toBeCloseTo(before, 3)
  })

  it('缩放不越界', () => {
    const zoomed = zoomAt({ ...view, startMs: 0, endMs: 10 * DAY }, 0, 0.01, BOUNDS)
    expect(zoomed.startMs).toBeGreaterThanOrEqual(BOUNDS.startMs)
    expect(zoomed.endMs).toBeLessThanOrEqual(BOUNDS.endMs)
  })

  it('clampView 保持跨度并夹在边界内', () => {
    const result = clampView({ startMs: -100, endMs: 20 * DAY, width: 800 }, BOUNDS)
    expect(result.startMs).toBe(BOUNDS.startMs)
    expect(result.endMs - result.startMs).toBeCloseTo(20 * DAY + 100, 3)
  })
})
