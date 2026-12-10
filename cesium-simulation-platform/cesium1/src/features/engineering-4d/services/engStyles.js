/** 阶段文案与配色（时间轴、甘特、对象树、状态卡共用） */
export const STAGE_LABELS = {
  planned: '待采',
  developed: '采准完成',
  drilled: '凿岩完成',
  blasted: '落矿完成',
  mucking: '出矿中',
  filling: '充填中',
  cured: '养护中',
  closed: '已封闭',
  excavating: '掘进中',
  in_service: '在役',
  rehab: '返修',
  installing: '支护中',
  done: '已完成',
  active: '运行',
  idle: '空闲'
}

export const STAGE_COLORS = {
  planned: '#94a3b8',
  developed: '#60a5fa',
  drilled: '#38bdf8',
  blasted: '#f59e0b',
  mucking: '#f97316',
  filling: '#14b8a6',
  cured: '#22c55e',
  closed: '#64748b',
  excavating: '#38bdf8',
  in_service: '#22c55e',
  rehab: '#f59e0b',
  installing: '#fbbf24',
  done: '#22c55e',
  active: '#22c55e',
  idle: '#94a3b8'
}

export function stageLabel(stage) {
  return STAGE_LABELS[stage] || stage || '—'
}

export function stageColor(stage) {
  return STAGE_COLORS[stage] || '#94a3b8'
}

export const LEVEL_LABELS = {
  100: '+100 中段',
  0: '0 中段',
  '-50': '-50 中段',
  '-100': '-100 中段'
}
