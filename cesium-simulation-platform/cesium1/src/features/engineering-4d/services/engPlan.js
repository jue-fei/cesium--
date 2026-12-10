/**
 * 计划偏差（前端展示用，与后端 plan.py 同一公式）
 *
 * 口径：
 *  - 同阶段：偏差 = (T − Dp) / 天，正=滞后，负=超前；Dp 是计划首次达到当前进度的日期
 *  - 量偏差 = (计划进度 − 实际进度) × 阶段计划总量，正=缺口
 *  - 已完成：实际完成日 − 计划完成日
 *  - 未开工：direction = not_started，不计入平均
 */
export const DAY_MS = 86400 * 1000

const STAGE_ORDER = {
  stope: ['planned', 'developed', 'drilled', 'blasted', 'mucking', 'filling', 'cured', 'closed'],
  drift: ['planned', 'excavating', 'in_service', 'rehab', 'closed']
}

export function stageRank(type, stage) {
  const order = STAGE_ORDER[type] || STAGE_ORDER.stope
  const index = order.indexOf(stage)
  return index
}

function clamp01(value) {
  return Math.max(0, Math.min(1, Number(value) || 0))
}

export function plannedAt(stages, tMs) {
  if (!stages || stages.length === 0) return null
  const ordered = [...stages].sort((a, b) => a.plan_from_ms - b.plan_from_ms)
  if (tMs < ordered[0].plan_from_ms) {
    return { stage: ordered[0].stage, progress: 0, index: 0, stageRow: ordered[0] }
  }
  let current = ordered[0]
  let index = 0
  for (let i = 0; i < ordered.length; i += 1) {
    if (ordered[i].plan_from_ms <= tMs) {
      current = ordered[i]
      index = i
    } else break
  }
  const span = current.plan_to_ms - current.plan_from_ms
  const ratio = span <= 0 ? 0 : clamp01((tMs - current.plan_from_ms) / span)
  const progress = current.progress_from + (current.progress_to - current.progress_from) * ratio
  return { stage: current.stage, progress, index, stageRow: current }
}

export function stageStart(stages, stage) {
  const row = (stages || []).find(item => item.stage === stage)
  return row ? row.plan_from_ms : null
}

export function stageEnd(stages, stage) {
  const row = (stages || []).find(item => item.stage === stage)
  return row ? row.plan_to_ms : null
}

export function firstReachMs(stageRow, progress) {
  const start = stageRow.plan_from_ms
  const end = stageRow.plan_to_ms
  const from = Number(stageRow.progress_from) || 0
  const to = Number(stageRow.progress_to ?? 1)
  if (to <= from) return start
  return Math.round(start + (end - start) * clamp01((progress - from) / (to - from)))
}

function direction(days) {
  if (days > 0.5) return 'behind'
  if (days < -0.5) return 'ahead'
  return 'on_plan'
}

export function deviation(actual, stages, tMs, objectType = 'stope') {
  if (!stages || stages.length === 0) return { available: false, reason: 'no_plan' }
  const plan = plannedAt(stages, tMs)
  if (!plan) return { available: false, reason: 'no_plan' }

  const actualStage = actual.stage || 'planned'
  const actualProgress = clamp01(actual.progress)
  const planStage = plan.stage
  const planProgress = clamp01(plan.progress)
  const actualRank = stageRank(objectType, actualStage)
  const planRank = stageRank(objectType, planStage)

  if (actualStage === 'closed') {
    const actualClose = actual.valid_from_ms
    const planClose = stageEnd(stages, 'closed')
    const days = actualClose && planClose ? (actualClose - planClose) / DAY_MS : 0
    return {
      available: true,
      stage: actualStage,
      planStage,
      direction: direction(days),
      deviationDays: days,
      plannedProgress: 1,
      quantityDeviation: 0
    }
  }

  if (actualStage === 'planned') {
    const start = stageStart(stages, 'planned') ?? stageStart(stages, 'developed')
    const days = start == null ? 0 : (start - tMs) / DAY_MS
    return {
      available: true,
      stage: actualStage,
      planStage,
      direction: 'not_started',
      deviationDays: days,
      plannedProgress: 0,
      quantityDeviation: null
    }
  }

  const total = Number(plan.stageRow.planned_total) || 0
  if (actualRank === planRank) {
    const reach = firstReachMs(plan.stageRow, actualProgress)
    const days = (tMs - reach) / DAY_MS
    return {
      available: true,
      stage: actualStage,
      planStage,
      direction: direction(days),
      deviationDays: days,
      plannedProgress: planProgress,
      quantityDeviation: total ? (planProgress - actualProgress) * total : null,
      plannedTotal: total || null,
      unit: plan.stageRow.unit
    }
  }

  if (actualRank > planRank) {
    const start = stageStart(stages, actualStage)
    const days = ((start ?? tMs) - tMs) / DAY_MS
    return {
      available: true,
      stage: actualStage,
      planStage,
      direction: direction(days),
      deviationDays: days,
      plannedProgress: 0,
      quantityDeviation: null
    }
  }

  const start = stageStart(stages, planStage)
  const days = start == null ? 0 : (tMs - start) / DAY_MS
  return {
    available: true,
    stage: actualStage,
    planStage,
    direction: direction(days),
    deviationDays: days,
    plannedProgress: 1,
    quantityDeviation: null
  }
}

export function summarize(items) {
  const active = items.filter(
    i => i.available && i.direction !== 'not_started' && i.stage !== 'closed'
  )
  const completed = items.filter(i => i.available && i.stage === 'closed')
  const notStarted = items.filter(i => i.available && i.direction === 'not_started')
  const behind = active.filter(i => i.direction === 'behind')
  const ahead = active.filter(i => i.direction === 'ahead')
  const onPlan = active.filter(i => i.direction === 'on_plan')
  const days = active.map(i => Math.abs(i.deviationDays || 0))
  return {
    active: active.length,
    behind: behind.length,
    ahead: ahead.length,
    onPlan: onPlan.length,
    completed: completed.length,
    notStarted: notStarted.length,
    avgAbsDays: days.length ? days.reduce((sum, v) => sum + v, 0) / days.length : 0
  }
}
