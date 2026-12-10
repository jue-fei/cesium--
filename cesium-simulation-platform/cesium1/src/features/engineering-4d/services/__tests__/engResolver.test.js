import { describe, expect, it } from 'vitest'

import { groupIntervals, resolveAll, resolveState } from '../engResolver.js'

const DAY = 86400 * 1000

function rows() {
  return [
    { object_id: 'S1', valid_from_ms: 0, stage: 'developed', progress_from: 0 },
    { object_id: 'S1', valid_from_ms: 45 * DAY, stage: 'developed', progress_from: 1 },
    { object_id: 'S1', valid_from_ms: 45 * DAY + 1, stage: 'drilled', progress_from: 0 },
    { object_id: 'S1', valid_from_ms: 75 * DAY, stage: 'drilled', progress_from: 1 },
    { object_id: 'S1', valid_from_ms: 75 * DAY + 1, stage: 'blasted', progress_from: 1 },
    { object_id: 'S1', valid_from_ms: 76 * DAY, stage: 'mucking', progress_from: 0 },
    { object_id: 'S1', valid_from_ms: 100 * DAY, stage: 'mucking', progress_from: 0.5 }
  ]
}

describe('resolveState', () => {
  it('同一阶段内线性插值', () => {
    const state = resolveState(rows(), 60 * DAY)
    expect(state.stage).toBe('drilled')
    expect(state.progress).toBeCloseTo(0.5, 6)
  })

  it('跨阶段不插值', () => {
    const state = resolveState(rows(), 75.5 * DAY)
    expect(state.stage).toBe('blasted')
    expect(state.progress).toBe(1)
  })

  it('末段是开区间', () => {
    const state = resolveState(rows(), 999 * DAY)
    expect(state.stage).toBe('mucking')
    expect(state.progress).toBe(0.5)
  })

  it('首条区间之前返回 null', () => {
    expect(resolveState(rows(), -1)).toBeNull()
    expect(resolveState([], 0)).toBeNull()
  })

  it('与后端固定向量一致', () => {
    const state = resolveState(rows(), 90 * DAY)
    expect(state.stage).toBe('mucking')
    expect(state.progress).toBeCloseTo((0.5 * 14) / 24, 6)
  })
})

describe('groupIntervals / resolveAll', () => {
  it('按对象分组并排序', () => {
    const shuffled = [...rows()].reverse()
    const grouped = groupIntervals(shuffled)
    const list = grouped.get('S1')
    expect(list[0].valid_from_ms).toBe(0)
    expect(list[list.length - 1].valid_from_ms).toBe(100 * DAY)
  })

  it('一次解析全部对象', () => {
    const grouped = groupIntervals(rows())
    const all = resolveAll(grouped, 60 * DAY)
    expect(Object.keys(all)).toEqual(['S1'])
    expect(all.S1.stage).toBe('drilled')
  })
})
