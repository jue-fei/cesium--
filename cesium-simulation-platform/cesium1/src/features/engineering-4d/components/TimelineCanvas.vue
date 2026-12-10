<template>
  <div ref="wrapper" class="tl-wrap" :style="{ height: `${heightPx}px` }" @wheel.prevent="onWheel">
    <canvas
      ref="canvas"
      class="tl-canvas"
      :style="{ height: `${heightPx}px` }"
      @pointerdown="onDown"
      @pointermove="onMove"
      @pointerup="onUp"
      @pointerleave="onUp"
      @dblclick="resetView"
    />
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'

import { stageColor } from '../services/engStyles.js'
import {
  DAY,
  formatTick,
  generateTicks,
  msToX,
  pickTickLevelForView,
  xToMs,
  zoomAt
} from '../services/timeScale.js'

const props = defineProps({
  range: { type: Object, required: true },
  timeMs: { type: Number, default: 0 },
  plan: { type: Array, default: () => [] },
  actual: { type: Array, default: () => [] },
  marks: { type: Array, default: () => [] },
  compact: { type: Boolean, default: false }
})
const emit = defineEmits(['seek'])

const wrapper = ref(null)
const canvas = ref(null)
const view = reactive({ startMs: 0, endMs: 0, width: 600 })
const heightPx = computed(() => (props.compact ? 46 : 118))
const PAD = 10

let ctx = null
let dragging = false
let resizeObserver = null
let raf = 0

function bounds() {
  return { startMs: props.range.startMs, endMs: props.range.endMs }
}

function resetView() {
  const end = Math.min(props.range.endMs, Date.now())
  const start = Math.max(props.range.startMs, end - 365 * DAY)
  view.startMs = start
  view.endMs = end
  view.width = wrapper.value?.clientWidth || 600
  draw()
}

function seekFromEvent(event) {
  const rect = canvas.value.getBoundingClientRect()
  const x = event.clientX - rect.left
  const ms = xToMs(Math.max(0, Math.min(view.width, x)), view)
  emit('seek', Math.max(props.range.startMs, Math.min(props.range.endMs, ms)))
}

function onDown(event) {
  dragging = true
  canvas.value.setPointerCapture?.(event.pointerId)
  seekFromEvent(event)
}

function onMove(event) {
  if (!dragging) return
  seekFromEvent(event)
}

function onUp() {
  dragging = false
}

function onWheel(event) {
  const rect = canvas.value.getBoundingClientRect()
  const anchorX = event.clientX - rect.left
  const factor = event.deltaY > 0 ? 0.85 : 1.18
  const next = zoomAt(view, anchorX, factor, bounds(), 3 * DAY)
  view.startMs = next.startMs
  view.endMs = next.endMs
  draw()
}

function draw() {
  if (!canvas.value || view.endMs <= view.startMs) return
  const dpr = window.devicePixelRatio || 1
  const width = wrapper.value?.clientWidth || 600
  const height = heightPx.value
  if (
    canvas.value.width !== Math.round(width * dpr) ||
    canvas.value.height !== Math.round(height * dpr)
  ) {
    canvas.value.width = Math.round(width * dpr)
    canvas.value.height = Math.round(height * dpr)
    canvas.value.style.width = `${width}px`
    canvas.value.style.height = `${height}px`
  }
  view.width = width
  ctx = canvas.value.getContext('2d')
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, width, height)

  const axisH = props.compact ? 14 : 20
  const plotLeft = props.compact ? PAD : 46
  const plot = { left: plotLeft, right: width - PAD, top: 6, bottom: height - axisH }
  const xOf = ms => Math.max(plot.left, Math.min(plot.right, msToX(ms, view)))

  const level = pickTickLevelForView(view)
  const ticks = generateTicks(view, level)
  ctx.strokeStyle = 'rgba(148, 163, 184, 0.16)'
  ctx.fillStyle = 'rgba(148, 163, 184, 0.8)'
  ctx.font = '10px system-ui, sans-serif'
  ctx.lineWidth = 1
  for (const tick of ticks) {
    const x = xOf(tick.ms)
    ctx.beginPath()
    ctx.moveTo(x, plot.top)
    ctx.lineTo(x, plot.bottom)
    ctx.stroke()
    if (!props.compact) {
      ctx.fillText(formatTick(tick.ms, level), Math.min(x + 4, plot.right - 48), height - 6)
    }
  }

  if (props.compact) {
    for (const mark of props.marks) {
      if (mark.ms < view.startMs || mark.ms > view.endMs) continue
      const x = xOf(mark.ms)
      ctx.strokeStyle = stageColor(mark.stage)
      ctx.globalAlpha = 0.55
      ctx.beginPath()
      ctx.moveTo(x, plot.top + 2)
      ctx.lineTo(x, plot.bottom - 2)
      ctx.stroke()
      ctx.globalAlpha = 1
    }
    drawPlayhead(xOf, plot)
    return
  }

  const planLane = { top: 14, bottom: 28 }
  const actualLane = { top: 38, bottom: 56 }
  const markLane = { top: 64, bottom: 76 }

  ctx.fillStyle = 'rgba(148, 163, 184, 0.55)'
  ctx.font = '10px system-ui, sans-serif'
  ctx.fillText('计划', 6, planLane.top + 10)
  ctx.fillText('实际', 6, actualLane.top + 12)
  ctx.fillText('事件', 6, markLane.top + 9)

  if (props.plan.length === 0 && props.actual.length === 0) {
    ctx.fillStyle = 'rgba(148, 163, 184, 0.8)'
    ctx.font = '12px system-ui, sans-serif'
    ctx.fillText('展开后选择工程对象，查看计划与实际', plot.left + 8, actualLane.top + 12)
    drawPlayhead(xOf, plot)
    return
  }

  for (const stage of props.plan) {
    const x1 = xOf(stage.plan_from_ms)
    const x2 = xOf(stage.plan_to_ms)
    ctx.fillStyle = 'rgba(100, 116, 139, 0.55)'
    ctx.fillRect(x1, planLane.top, Math.max(1, x2 - x1), planLane.bottom - planLane.top)
  }

  for (const row of props.actual) {
    if (row.stage === 'closed' || row.stage === 'planned') continue
    const x1 = xOf(row.valid_from_ms)
    const end = row.valid_to_ms || view.endMs
    const x2 = xOf(Math.min(end, view.endMs))
    ctx.fillStyle = stageColor(row.stage)
    ctx.globalAlpha = 0.85
    ctx.fillRect(x1, actualLane.top, Math.max(1.5, x2 - x1), actualLane.bottom - actualLane.top)
    ctx.globalAlpha = 1
  }

  for (const mark of props.marks) {
    if (mark.ms < view.startMs || mark.ms > view.endMs) continue
    const x = xOf(mark.ms)
    ctx.strokeStyle = stageColor(mark.stage)
    ctx.globalAlpha = 0.7
    ctx.beginPath()
    ctx.moveTo(x, markLane.top)
    ctx.lineTo(x, markLane.bottom)
    ctx.stroke()
    ctx.globalAlpha = 1
  }

  drawPlayhead(xOf, plot)
}

function drawPlayhead(xOf, plot) {
  if (props.timeMs < view.startMs || props.timeMs > view.endMs) return
  const x = xOf(props.timeMs)
  ctx.strokeStyle = '#ef4444'
  ctx.lineWidth = 1.5
  ctx.beginPath()
  ctx.moveTo(x, plot.top)
  ctx.lineTo(x, plot.bottom)
  ctx.stroke()
  ctx.fillStyle = '#ef4444'
  ctx.beginPath()
  ctx.moveTo(x - 5, plot.top)
  ctx.lineTo(x + 5, plot.top)
  ctx.lineTo(x, plot.top + 7)
  ctx.closePath()
  ctx.fill()
  ctx.lineWidth = 1
}

function scheduleDraw() {
  if (raf) return
  raf = requestAnimationFrame(() => {
    raf = 0
    draw()
  })
}

onMounted(() => {
  resetView()
  resizeObserver = new ResizeObserver(() => scheduleDraw())
  if (wrapper.value) resizeObserver.observe(wrapper.value)
})

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  if (raf) cancelAnimationFrame(raf)
})

watch(() => props.timeMs, scheduleDraw)
watch(() => [props.plan, props.actual, props.marks, props.compact], scheduleDraw)
watch(() => props.range, resetView, { deep: true })
</script>

<style scoped>
.tl-wrap {
  position: relative;
  width: 100%;
  user-select: none;
}
.tl-canvas {
  display: block;
  width: 100%;
  cursor: crosshair;
}
</style>
