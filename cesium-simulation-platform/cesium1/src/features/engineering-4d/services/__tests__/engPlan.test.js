import { describe, expect, it } from 'vitest'

import { DAY_MS as DAY, deviation, plannedAt, summarize } from '../engPlan.js'

function stages() {
  return [
    {
      stage: 'developed',
      plan_from_ms: 0,
      plan_to_ms: 45 * DAY,
      progress_from: 0,
      progress_to: 1,
      planned_total: 1,
      unit: 'm'
    },
    {
      stage: 'drilled',
      plan_from_ms: 45 * DAY,
      plan_to_ms: 75 * DAY,
      progress_from: 0,
      progress_to: 1,
      planned_total: 1,
      unit: 'm'
    },
    {
      stage: 'blasted',
      plan_from_ms: 75 * DAY,
      plan_to_ms: 76 * DAY,
      progress_from: 0,
      progress_to: 1,
      planned_total: 1,
      unit: 'm3'
    },
    {
      stage: 'mucking',
      plan_from_ms: 76 * DAY,
      plan_to_ms: 121 * DAY,
      progress_from: 0,
      progress_to: 1,
      planned_total: 30000,
      unit: 't'
    },
    {
      stage: 'filling',
      plan_from_ms: 121 * DAY,
      plan_to_ms: 136 * DAY,
      progress_from: 0,
      progress_to: 1,
      planned_total: 500,
      unit: 'm3'
    },
    {
      stage: 'cured',
      plan_from_ms: 136 * DAY,
      plan_to_ms: 156 * DAY,
      progress_from: 0,
      progress_to: 1,
      planned_total: 1,
      unit: 'm3'
    },
    {
      stage: 'closed',
      plan_from_ms: 156 * DAY,
      plan_to_ms: 156 * DAY,
      progress_from: 0,
      progress_to: 1,
      planned_total: 1,
      unit: 'm'
    }
  ]
}

describe('plannedAt', () => {
  it('阶段内线性', () => {
    const plan = plannedAt(stages(), 100 * DAY)
    expect(plan.stage).toBe('mucking')
    expect(plan.progress).toBeCloseTo(24 / 45, 6)
  })
})

describe('deviation', () => {
  it('与计划一致时 on_plan', () => {
    const result = deviation({ stage: 'mucking', progress: 24 / 45 }, stages(), 100 * DAY)
    expect(result.direction).toBe('on_plan')
    expect(Math.abs(result.deviationDays)).toBeLessThan(0.5)
  })

  it('进度更高为超前，量差为负', () => {
    const result = deviation({ stage: 'mucking', progress: 0.62 }, stages(), 100 * DAY)
    expect(result.direction).toBe('ahead')
    expect(result.deviationDays).toBeLessThan(-1)
    expect(result.quantityDeviation).toBeLessThan(0)
  })

  it('进度更低为滞后，量差为缺口', () => {
    const result = deviation({ stage: 'mucking', progress: 0.4 }, stages(), 100 * DAY)
    expect(result.direction).toBe('behind')
    expect(result.deviationDays).toBeGreaterThan(5)
    expect(result.quantityDeviation).toBeGreaterThan(0)
  })

  it('已完成按完成日期比较', () => {
    const result = deviation(
      { stage: 'closed', progress: 1, valid_from_ms: 160 * DAY },
      stages(),
      200 * DAY
    )
    expect(result.direction).toBe('behind')
    expect(result.deviationDays).toBe(4)
  })

  it('未开工不计入偏差', () => {
    const result = deviation({ stage: 'planned', progress: 0 }, stages(), -10 * DAY)
    expect(result.direction).toBe('not_started')
    expect(result.deviationDays).toBeGreaterThan(0)
  })
})

describe('summarize', () => {
  it('只统计在采对象', () => {
    const summary = summarize([
      { available: true, stage: 'mucking', direction: 'behind', deviationDays: 10 },
      { available: true, stage: 'mucking', direction: 'ahead', deviationDays: -4 },
      { available: true, stage: 'closed', direction: 'behind', deviationDays: 30 },
      { available: true, stage: 'planned', direction: 'not_started', deviationDays: 5 }
    ])
    expect(summary.active).toBe(2)
    expect(summary.behind).toBe(1)
    expect(summary.ahead).toBe(1)
    expect(summary.completed).toBe(1)
    expect(summary.notStarted).toBe(1)
    expect(summary.avgAbsDays).toBeCloseTo(7, 6)
  })
})
