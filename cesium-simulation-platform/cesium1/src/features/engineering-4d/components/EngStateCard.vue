<template>
  <div class="card">
    <template v-if="state">
      <div class="card-head">
        <div class="card-title" :title="state.object.name">{{ shortName }}</div>
        <div class="card-id">{{ state.object.id }}</div>
      </div>

      <div class="card-stage">
        <span class="badge" :style="{ background: color, color: '#0b1220' }">{{ label }}</span>
        <span class="quality" :class="`q-${quality}`">{{ qualityLabel }}</span>
      </div>

      <div class="progress">
        <div class="progress-bar">
          <span :style="{ width: percent, background: color }" />
        </div>
        <div class="progress-text">
          <strong>{{ percent }}</strong>
          <span v-if="absolute">{{ absolute }}</span>
        </div>
      </div>

      <div v-if="plan" class="plan">
        <div class="plan-row">
          <span>计划</span>
          <span>{{ Math.round((plan.plannedProgress || 0) * 100) }}%</span>
        </div>
        <div class="plan-row" :class="plan.direction">
          <span>{{ directionLabel }}</span>
          <span>{{ deviationText }}</span>
        </div>
        <div v-if="quantityText" class="plan-row" :class="plan.direction">
          <span>量差</span>
          <span>{{ quantityText }}</span>
        </div>
      </div>

      <dl class="facts">
        <div v-if="state.object.level_z != null">
          <dt>中段</dt>
          <dd>
            {{ state.object.level_z >= 0 ? '+' : '' }}{{ Math.round(state.object.level_z) }} m
          </dd>
        </div>
        <div v-if="attrs.grade_pct != null">
          <dt>品位</dt>
          <dd>{{ Number(attrs.grade_pct).toFixed(2) }}%</dd>
        </div>
        <div v-if="attrs.step != null">
          <dt>步骤</dt>
          <dd>{{ attrs.step === 2 ? '二步骤（矿柱）' : '一步骤（矿房）' }}</dd>
        </div>
        <div v-if="state.object.geom_source">
          <dt>几何</dt>
          <dd>{{ geomLabel }}</dd>
        </div>
      </dl>

      <div class="note">双时态：当前按最新认知展示；更正前的旧值可在时间轴虚线区间查看。</div>
    </template>
    <div v-else class="card-empty">
      <p>未选择工程对象</p>
      <p class="hint">在左侧对象树或甘特图中点选一个采场 / 巷道。</p>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'

import { stageColor, stageLabel } from '../services/engStyles.js'

const props = defineProps({
  state: { type: Object, default: null }
})

const attrs = computed(() => props.state?.object?.attrs || props.state?.attrs || {})
const label = computed(() => stageLabel(props.state?.stage))
const color = computed(() => stageColor(props.state?.stage))
const percent = computed(() => `${Math.round((props.state?.progress || 0) * 100)}%`)

const shortName = computed(() => {
  const obj = props.state?.object
  if (!obj) return ''
  if (obj.id.startsWith('cc_')) {
    const parts = String(obj.name || '').split('__')
    return parts[parts.length - 1] || obj.id
  }
  return obj.name || obj.id
})

const absolute = computed(() => {
  const state = props.state
  if (!state) return ''
  if (state.progress_abs != null && state.unit) {
    return `${Number(state.progress_abs).toLocaleString()} ${state.unit}`
  }
  const total = attrs.value.design_t || attrs.value.volume_m3
  if (total && state.unit)
    return `${Math.round(total * state.progress).toLocaleString()} / ${Number(total).toLocaleString()} ${state.unit}`
  return ''
})

const quality = computed(() => props.state?.data_quality || 'reported')
const qualityLabel = computed(
  () => ({ measured: '实测', reported: '填报', demo: '演示' })[quality.value] || '填报'
)
const geomLabel = computed(
  () =>
    ({
      model: '模型包围盒',
      outline: '真实轮廓',
      design: '设计几何',
      placeholder: '占位'
    })[props.state?.object?.geom_source] ||
    props.state?.object?.geom_source ||
    '—'
)

const plan = computed(() => props.state?.plan || null)
const directionLabel = computed(
  () =>
    ({
      behind: '滞后',
      ahead: '超前',
      on_plan: '按计划',
      not_started: '未开工'
    })[plan.value?.direction] || '—'
)

const deviationText = computed(() => {
  if (!plan.value || plan.value.direction === 'not_started') return '—'
  const days = Math.abs(plan.value.deviationDays || 0)
  if (days < 0.5) return '0 天'
  return `${days.toFixed(days < 10 ? 1 : 0)} 天`
})

const quantityText = computed(() => {
  const value = plan.value?.quantityDeviation
  if (value == null || Math.abs(value) < 0.5) return ''
  const unit = plan.value?.unit || ''
  if (value > 0) return `缺口 ${Math.round(value).toLocaleString()} ${unit}`
  return `超出 ${Math.round(-value).toLocaleString()} ${unit}`
})
</script>

<style scoped>
.card {
  height: 100%;
  padding: 10px;
  background: rgba(2, 6, 23, 0.5);
  border-left: 1px solid rgba(148, 163, 184, 0.18);
  overflow: auto;
  color: #cbd5e1;
  font-size: 11px;
}
.card-head {
  margin-bottom: 6px;
}
.card-title {
  font-size: 13px;
  color: #f1f5f9;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.card-id {
  color: #64748b;
  font-family: ui-monospace, monospace;
  font-size: 10px;
}
.card-stage {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 8px;
}
.badge {
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
}
.quality {
  padding: 1px 6px;
  border-radius: 4px;
  font-size: 10px;
  border: 1px solid rgba(148, 163, 184, 0.35);
  color: #94a3b8;
}
.q-demo {
  border-color: rgba(245, 158, 11, 0.5);
  color: #fbbf24;
}
.q-measured {
  border-color: rgba(34, 197, 94, 0.5);
  color: #4ade80;
}
.progress-bar {
  height: 7px;
  background: rgba(148, 163, 184, 0.2);
  border-radius: 4px;
  overflow: hidden;
}
.progress-bar span {
  display: block;
  height: 100%;
  transition: width 0.12s linear;
}
.progress-text {
  display: flex;
  justify-content: space-between;
  margin-top: 3px;
  color: #94a3b8;
}
.progress-text strong {
  color: #e2e8f0;
  font-size: 13px;
}
.plan {
  margin: 8px 0;
  padding: 6px 8px;
  background: rgba(30, 41, 59, 0.45);
  border-radius: 6px;
}
.plan-row {
  display: flex;
  justify-content: space-between;
  line-height: 1.8;
}
.plan-row.behind {
  color: #f87171;
}
.plan-row.ahead {
  color: #4ade80;
}
.facts {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px 8px;
  margin: 8px 0;
}
.facts div {
  display: flex;
  justify-content: space-between;
  border-bottom: 1px dashed rgba(148, 163, 184, 0.16);
  padding-bottom: 2px;
}
.facts dt {
  color: #64748b;
}
.facts dd {
  color: #cbd5e1;
}
.note {
  margin-top: 8px;
  color: #475569;
  font-size: 10px;
  line-height: 1.5;
}
.card-empty {
  padding-top: 40px;
  text-align: center;
  color: #94a3b8;
}
.hint {
  color: #64748b;
  font-size: 10px;
}
</style>
