<template>
  <div ref="wrapper" class="gantt-wrap">
    <canvas ref="canvas" class="gantt-canvas" @click="onClick" />
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import { stageColor } from '../services/engStyles.js'
import {
  DAY,
  formatTick,
  generateTicks,
  msToX,
  pickTickLevelForView
} from '../services/timeScale.js'

const props = defineProps({
  items: { type: Array, default: () => [] },
  range: { type: Object, required: true },
  timeMs: { type: Number, default: 0 },
  selectedId: { type: String, default: '' }
})
const emit = defineEmits(['select', 'seek'])

const wrapper = ref(null)
const canvas = ref(null)
const LABEL_W = 132
const ROW_H = 17
const AXIS_H = 20
let resizeObserver = null
let raf = 0

const view = computed(() => {
  const end = props.range.endMs
  const start = Math.max(props.range.startMs, end - 540 * DAY)
  return { startMs: start, endMs: end, width: Math.max(200, wrapper.value?.clientWidth || 600) }
})

const ACTIVE_STAGES = new Set([
  'developed',
  'drilled',
  'blasted',
  'mucking',
  'filling',
  'cured',
  'excavating',
  'in_service',
  'rehab'
])

const rows = computed(() =>
  [...props.items]
    .filter(
      item =>
        (item.plan?.length || 0) > 0 ||
        (item.actual || []).some(
          row =>
            ACTIVE_STAGES.has(row.stage) &&
            (row.valid_to_ms || Number.MAX_SAFE_INTEGER) > view.value.startMs
        )
    )
    .sort((a, b) => a.level_z - b.level_z || String(a.object_id).localeCompare(String(b.object_id)))
)

function shortName(item) {
  if (String(item.object_id).startsWith('cc_')) {
    const parts = String(item.name || '').split('__')
    return parts[parts.length - 1] || item.object_id
  }
  return item.name || item.object_id
}

function fitText(ctx, text, maxWidth) {
  if (ctx.measureText(text).width <= maxWidth) return text
  let value = text
  while (value.length > 1 && ctx.measureText(`${value}…`).width > maxWidth) {
    value = value.slice(0, -1)
  }
  return `${value}…`
}

function draw() {
  if (!canvas.value) return
  const width = view.value.width
  const height = Math.max(120, rows.value.length * ROW_H + AXIS_H + 8)
  const dpr = window.devicePixelRatio || 1
  if (
    canvas.value.width !== Math.round(width * dpr) ||
    canvas.value.height !== Math.round(height * dpr)
  ) {
    canvas.value.width = Math.round(width * dpr)
    canvas.value.height = Math.round(height * dpr)
    canvas.value.style.width = `${width}px`
    canvas.value.style.height = `${height}px`
  }
  const ctx = canvas.value.getContext('2d')
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, width, height)

  const plotLeft = LABEL_W
  const plotRight = width - 8
  const xOf = ms =>
    plotLeft +
    Math.max(0, Math.min(1, (ms - view.value.startMs) / (view.value.endMs - view.value.startMs))) *
      (plotRight - plotLeft)

  const level = pickTickLevelForView(view.value)
  const ticks = generateTicks(view.value, level)
  ctx.strokeStyle = 'rgba(148, 163, 184, 0.16)'
  ctx.fillStyle = 'rgba(148, 163, 184, 0.8)'
  ctx.font = '10px system-ui, sans-serif'
  ctx.lineWidth = 1
  for (const tick of ticks) {
    const x = xOf(tick.ms)
    ctx.beginPath()
    ctx.moveTo(x, 0)
    ctx.lineTo(x, height - AXIS_H)
    ctx.stroke()
    ctx.fillText(formatTick(tick.ms, level), Math.min(x + 3, plotRight - 42), height - 6)
  }

  rows.value.forEach((item, index) => {
    const top = index * ROW_H + 2
    if (item.object_id === props.selectedId) {
      ctx.fillStyle = 'rgba(56, 189, 248, 0.12)'
      ctx.fillRect(0, top, width, ROW_H)
    }
    ctx.fillStyle = item.object_id === props.selectedId ? '#e2e8f0' : 'rgba(203, 213, 225, 0.85)'
    ctx.font = '10px system-ui, sans-serif'
    const label = `${item.level_z >= 0 ? '+' : ''}${Math.round(item.level_z)}  ${String(item.name || item.object_id).slice(0, 12)}`
    ctx.fillText(label, 4, top + 11)

    for (const stage of item.plan || []) {
      const x1 = xOf(stage.plan_from_ms)
      const x2 = xOf(stage.plan_to_ms)
      ctx.fillStyle = 'rgba(100, 116, 139, 0.55)'
      ctx.fillRect(x1, top + 2, Math.max(1, x2 - x1), 5)
    }
    for (const row of item.actual || []) {
      if (!ACTIVE_STAGES.has(row.stage)) continue
      const x1 = xOf(row.valid_from_ms)
      const x2 = xOf(row.valid_to_ms || view.value.endMs)
      ctx.fillStyle = stageColor(row.stage)
      ctx.fillRect(x1, top + 8, Math.max(1, x2 - x1), 6)
    }
  })

  if (props.timeMs >= view.value.startMs && props.timeMs <= view.value.endMs) {
    const x = xOf(props.timeMs)
    ctx.strokeStyle = '#ef4444'
    ctx.beginPath()
    ctx.moveTo(x, 0)
    ctx.lineTo(x, height - AXIS_H)
    ctx.stroke()
  }
}

function onClick(event) {
  const rect = canvas.value.getBoundingClientRect()
  const x = event.clientX - rect.left
  const y = event.clientY - rect.top
  const index = Math.floor(y / ROW_H)
  const item = rows.value[index]
  if (!item) return
  emit('select', item.object_id)
  if (x > LABEL_W) {
    const ratio = (x - LABEL_W) / (view.value.width - LABEL_W - 8)
    emit('seek', view.value.startMs + ratio * (view.value.endMs - view.value.startMs))
  }
}

function scheduleDraw() {
  if (raf) return
  raf = requestAnimationFrame(() => {
    raf = 0
    draw()
  })
}

onMounted(() => {
  resizeObserver = new ResizeObserver(scheduleDraw)
  if (wrapper.value) resizeObserver.observe(wrapper.value)
  scheduleDraw()
})

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  if (raf) cancelAnimationFrame(raf)
})

watch(() => [props.items, props.timeMs, props.selectedId], scheduleDraw)
</script>

<style scoped>
.gantt-wrap {
  width: 100%;
  max-height: 190px;
  overflow: auto;
  background: rgba(2, 6, 23, 0.35);
}
.gantt-canvas {
  display: block;
  cursor: pointer;
}
</style>
