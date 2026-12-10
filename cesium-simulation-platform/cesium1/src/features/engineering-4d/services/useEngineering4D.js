/**
 * 工程时序 4D 组合函数（单例）
 *
 * 职责：
 * - 载入对象/区间/计划，维护显示时间；
 * - 前端只做插值（resolve），不做归约；
 * - 通过 clockService 的 macro 时间域驱动播放；
 * - 把状态映射到 Cesium 叠加层。
 */
import { computed, ref, shallowRef, watch } from 'vue'

import { twinClock } from '@/services/fusion/clockService.js'
import { getViewerWhenReady } from '@/services/cesium/mineFrame.js'
import * as api from './engApi.js'
import { createEngLayer } from './cesium/engCesiumLayer.js'
import { deviation, summarize } from './engPlan.js'
import { groupIntervals, resolveState } from './engResolver.js'

export const DAY = 86400 * 1000

const visible = ref(true)
const loading = ref(false)
const error = ref('')
const meta = ref(null)
const objects = ref([])
const plans = shallowRef(new Map())
const ganttItems = ref([])
const objectsById = shallowRef(new Map())
const grouped = shallowRef(new Map())
const timeMs = ref(0)
const planEndMs = ref(0)
const playing = ref(false)
const speed = ref(86400)
const selectedId = ref('')
const mode = ref('timeline')
const levelFilter = ref(null)
const modelVisible = ref(true)

const layer = createEngLayer()
let viewer = null
let loaded = false
let seekGuard = false
let unsubscribe = null
let layerUpdates = 0
let registered = false

function rangeOf() {
  const data = meta.value
  const now = Date.now()
  if (!data?.event_range?.from_ms) return { startMs: now - 365 * DAY, endMs: now }
  const start = data.event_range.from_ms - 15 * DAY
  const end = Math.max(data.event_range.to_ms, now + 730 * DAY, planEndMs.value || 0) + 15 * DAY
  return { startMs: start, endMs: end }
}

const range = computed(rangeOf)

const eventMarks = computed(() => {
  const marks = []
  for (const rows of grouped.value.values()) {
    let previousStage = null
    for (const row of rows) {
      if (row.stage !== previousStage) {
        marks.push({ ms: row.valid_from_ms, stage: row.stage })
        previousStage = row.stage
      }
    }
  }
  marks.sort((a, b) => a.ms - b.ms)
  return marks
})

const states = computed(() => {
  const t = timeMs.value
  const result = new Map()
  for (const [id, rows] of grouped.value.entries()) {
    const state = resolveState(rows, t)
    if (!state) continue
    const obj = objectsById.value.get(id)
    if (!obj) continue
    const plan = plans.value.get(id)
    const planInfo = plan ? deviation(state, plan, t, obj.type) : null
    result.set(id, { ...state, object: obj, plan: planInfo })
  }
  return result
})

const summary = computed(() =>
  summarize(
    [...states.value.values()]
      .filter(item => item.object?.type === 'stope')
      .map(item => item.plan)
      .filter(Boolean)
  )
)

const selectedState = computed(() => states.value.get(selectedId.value) || null)

watch(
  states,
  value => {
    if (!visible.value || !viewer || viewer.isDestroyed?.()) return
    layer.update(value, objectsById.value, { selectedId: selectedId.value })
  },
  { flush: 'post' }
)

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [metaData, objectList, intervalData, ganttData] = await Promise.all([
      api.fetchMeta(),
      api.fetchObjects(),
      api.fetchIntervals(),
      api.fetchGantt({})
    ])
    meta.value = metaData
    objects.value = objectList || []
    objectsById.value = new Map((objectList || []).map(obj => [obj.id, obj]))
    grouped.value = groupIntervals(intervalData.items || [])

    const planMap = new Map()
    let latestPlan = 0
    for (const item of ganttData.items || []) {
      if (item.plan?.length) {
        planMap.set(item.object_id, item.plan)
        for (const stage of item.plan) {
          latestPlan = Math.max(latestPlan, Number(stage.plan_to_ms) || 0)
        }
      }
    }
    plans.value = planMap
    planEndMs.value = latestPlan
    ganttItems.value = ganttData.items || []

    viewer = await getViewerWhenReady()
    if (viewer) {
      layer.init(viewer, objects.value)
      layer.update(states.value, objectsById.value, { selectedId: selectedId.value })
    }

    const bounds = range.value
    timeMs.value = Math.min(bounds.endMs, Math.max(bounds.startMs, Date.now() - 30 * DAY))

    if (!registered) {
      registered = true
      twinClock.registerProvider('engineering', {
        domain: 'macro',
        unit: 'ms',
        getRange: () => [range.value.startMs, range.value.endMs],
        seek: value => {
          if (seekGuard) return
          timeMs.value = value
        }
      })
      unsubscribe = twinClock.subscribe(snapshot => {
        if (snapshot.domain !== 'macro') return
        timeMs.value = snapshot.t
        playing.value = snapshot.playing
      })
    }
    const initialTime = timeMs.value
    twinClock.setDomain('macro')
    twinClock.setTimeScale(speed.value)
    twinClock.seek(initialTime)
    loaded = true
  } catch (err) {
    error.value = err?.message || String(err)
  } finally {
    loading.value = false
  }
}

if (import.meta.env.DEV && typeof window !== 'undefined') {
  window.__eng4d = {
    get viewer() {
      return viewer
    },
    layer,
    snapshot: () => ({
      timeMs: timeMs.value,
      selectedId: selectedId.value,
      visible: visible.value,
      loaded,
      hasMeta: Boolean(meta.value),
      range: range.value,
      loading: loading.value,
      error: error.value
    })
  }
}

export function useEngineering4D() {
  async function open() {
    visible.value = true
    if (!loaded) await load()
    else if (viewer && !viewer.isDestroyed?.()) {
      layer.setVisible(true)
      layer.setModelVisible(modelVisible.value)
    }
  }

  function close() {
    visible.value = false
    twinClock.pause()
    playing.value = false
    layer.setVisible(false)
  }

  function destroy() {
    close()
    if (unsubscribe) {
      unsubscribe()
      unsubscribe = null
    }
    if (registered) {
      twinClock.unregisterProvider('engineering')
      registered = false
    }
    twinClock.setDomain(null)
    layer.destroy()
    viewer = null
    loaded = false
  }

  function setTime(value, options = {}) {
    const bounds = range.value
    const next = Math.min(bounds.endMs, Math.max(bounds.startMs, Number(value) || bounds.startMs))
    timeMs.value = next
    if (options.syncClock !== false && registered) {
      seekGuard = true
      twinClock.seek(next)
      seekGuard = false
    }
  }

  function play() {
    if (!registered) return
    const bounds = range.value
    // 播放头已在末尾时，先回到数据起点，避免“按播放没反应”
    if (timeMs.value >= bounds.endMs - 1000) setTime(bounds.startMs)
    twinClock.play()
    playing.value = twinClock.playing
  }

  function pause() {
    twinClock.pause()
    playing.value = false
  }

  function toggle() {
    if (playing.value) pause()
    else play()
  }

  function step(days) {
    pause()
    setTime(timeMs.value + Number(days) * DAY)
  }

  function setSpeed(value) {
    speed.value = Number(value) || DAY
    if (registered) twinClock.setTimeScale(speed.value)
  }

  function setModelVisible(value) {
    modelVisible.value = Boolean(value)
    layer.setModelVisible(modelVisible.value)
    if (!modelVisible.value) layer.flyToAll?.()
  }

  function setLevelFilter(level) {
    levelFilter.value = level == null ? null : Math.round(level)
    layer.setLevelFilter(levelFilter.value)
    layer.update(states.value, objectsById.value, { selectedId: selectedId.value })
  }

  function select(objectId, focus = false) {
    selectedId.value = objectId
    if (focus) layer.flyTo(objectId)
  }

  function setMode(next) {
    mode.value = next === 'gantt' ? 'gantt' : 'timeline'
  }

  if (import.meta.env.DEV && typeof window !== 'undefined') {
    window.__eng4dSetTime = value => setTime(value)
  }

  return {
    visible,
    loading,
    error,
    meta,
    objects,
    objectsById,
    grouped,
    plans,
    ganttItems,
    timeMs,
    playing,
    speed,
    mode,
    levelFilter,
    modelVisible,
    selectedId,
    selectedState,
    states,
    summary,
    range,
    eventMarks,
    open,
    close,
    destroy,
    setTime,
    play,
    pause,
    toggle,
    step,
    setSpeed,
    select,
    setMode,
    setLevelFilter,
    setModelVisible,
    layer
  }
}
