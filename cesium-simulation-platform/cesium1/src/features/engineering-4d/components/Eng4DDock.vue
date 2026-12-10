<template>
  <button v-if="!visible" class="mini" title="打开 4D 工程时序" @click="openDock">4D</button>

  <Teleport to="body">
    <section v-if="visible" class="dock" :class="{ collapsed }">
      <header class="dock-head">
        <div class="dock-title">
          <span class="dock-mark">4D</span>
          <span>工程时序</span>
          <span class="dock-date">{{ dateText }}</span>
        </div>

        <div class="dock-chips">
          <span
            >活跃 <b>{{ summary.active }}</b></span
          >
          <span class="behind"
            >滞后 <b>{{ summary.behind }}</b></span
          >
          <span class="ahead"
            >超前 <b>{{ summary.ahead }}</b></span
          >
        </div>

        <div class="dock-controls">
          <button class="ctl" title="上一天" @click="step(-1)">⏮</button>
          <button class="ctl ctl-play" :title="playing ? '暂停' : '播放'" @click="toggle">
            {{ playing ? '暂停' : '播放' }}
          </button>
          <button class="ctl" title="下一天" @click="step(1)">⏭</button>
          <select class="ctl ctl-select" :value="speed" @change="onSpeed">
            <option v-for="option in speeds" :key="option.value" :value="option.value">
              {{ option.label }}
            </option>
          </select>
          <button class="ctl" :class="{ on: mode === 'timeline' }" @click="setMode('timeline')">
            时间轴
          </button>
          <button class="ctl" :class="{ on: mode === 'gantt' }" @click="setMode('gantt')">
            甘特
          </button>
          <button class="ctl" title="定位选中对象" @click="focusSelected">定位</button>
          <button class="ctl" :class="{ on: levelFilter != null }" @click="toggleLevel">
            本层
          </button>
          <button class="ctl" :class="{ on: modelVisible }" @click="toggleModel">模型</button>
          <button class="ctl" @click="collapsed = !collapsed">
            {{ collapsed ? '展开' : '收起' }}
          </button>
          <button class="ctl ctl-close" title="关闭" @click="closeDock">×</button>
        </div>
      </header>

      <div v-if="collapsed" class="dock-compact">
        <TimelineCanvas
          compact
          :range="range"
          :time-ms="timeMs"
          :plan="[]"
          :actual="[]"
          :marks="eventMarks"
          @seek="seekTo"
        />
      </div>

      <div v-if="!collapsed" class="dock-body">
        <EngObjectTree
          class="dock-tree"
          :objects="objects"
          :states="states"
          :selected-id="selectedId"
          @select="select"
          @focus="focusObject"
        />

        <div class="dock-center">
          <div v-if="error" class="dock-error">{{ error }}</div>
          <div v-else-if="loading" class="dock-loading">正在载入工程台账…</div>
          <TimelineCanvas
            v-else-if="mode === 'timeline'"
            :range="range"
            :time-ms="timeMs"
            :plan="selectedPlan"
            :actual="selectedActual"
            :marks="eventMarks"
            @seek="seekTo"
          />
          <EngGantt
            v-else
            :items="ganttItems"
            :range="range"
            :time-ms="timeMs"
            :selected-id="selectedId"
            @select="select"
            @seek="seekTo"
          />
          <div class="dock-foot">
            <span v-for="item in legend" :key="item.stage" class="legend">
              <i :style="{ background: item.color }" />{{ item.label }}
            </span>
            <span class="dock-hint">拖动时间轴定位；滚轮缩放；双击事件回到年度视图</span>
          </div>
        </div>

        <EngStateCard class="dock-card" :state="selectedState" />
      </div>
    </section>
  </Teleport>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import EngGantt from './EngGantt.vue'
import EngObjectTree from './EngObjectTree.vue'
import EngStateCard from './EngStateCard.vue'
import TimelineCanvas from './TimelineCanvas.vue'
import { STAGE_COLORS, STAGE_LABELS } from '../services/engStyles.js'
import { DAY, useEngineering4D } from '../services/useEngineering4D.js'
import { formatDateTime } from '../services/timeScale.js'

const {
  visible,
  loading,
  error,
  objects,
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
  setTime,
  pause,
  toggle,
  step,
  setSpeed,
  select,
  setMode,
  setLevelFilter,
  setModelVisible,
  layer
} = useEngineering4D()

const collapsed = ref(true)

const speeds = [
  { value: 3600, label: '1 小时/秒' },
  { value: 21600, label: '6 小时/秒' },
  { value: 86400, label: '1 天/秒' },
  { value: 259200, label: '3 天/秒' },
  { value: 604800, label: '7 天/秒' }
]

const legendStages = ['developed', 'drilled', 'blasted', 'mucking', 'filling', 'cured', 'closed']
const legend = legendStages.map(stage => ({
  stage,
  label: STAGE_LABELS[stage],
  color: STAGE_COLORS[stage]
}))

const dateText = computed(() => formatDateTime(timeMs.value, false))
const selectedPlan = computed(() => plans.value.get(selectedId.value) || [])
const selectedActual = computed(() => grouped.value.get(selectedId.value) || [])

async function openDock() {
  await open()
}

function closeDock() {
  close()
}

function seekTo(ms) {
  setTime(ms)
}

function onSpeed(event) {
  setSpeed(Number(event.target.value))
}

function focusObject(id) {
  select(id, true)
}

function focusSelected() {
  if (!selectedId.value) return
  const level = selectedState.value?.object?.level_z
  if (level != null) setLevelFilter(level)
  layer.flyTo(selectedId.value)
}

function toggleLevel() {
  if (levelFilter.value != null) {
    setLevelFilter(null)
    return
  }
  const level = selectedState.value?.object?.level_z
  if (level != null) setLevelFilter(level)
}

function toggleModel() {
  setModelVisible(!modelVisible.value)
}

function onKeydown(event) {
  if (!visible.value) return
  const tag = event.target?.tagName
  if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return
  if (event.code === 'Space') {
    event.preventDefault()
    toggle()
  } else if (event.code === 'ArrowLeft') {
    event.preventDefault()
    pause()
    setTime(timeMs.value - DAY)
  } else if (event.code === 'ArrowRight') {
    event.preventDefault()
    pause()
    setTime(timeMs.value + DAY)
  }
}

function applyLayout() {
  const root = document.documentElement
  root.classList.toggle('eng4d-open', visible.value)
  root.style.setProperty('--eng4d-dock-height', collapsed.value ? '92px' : '286px')
}

onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  applyLayout()
  openDock()
})
watch([collapsed, visible], applyLayout)
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  document.documentElement.classList.remove('eng4d-open')
})
</script>

<style scoped>
.launcher {
  position: fixed;
  right: 18px;
  bottom: 18px;
  z-index: 1200;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 14px 8px 8px;
  border: 1px solid rgba(56, 189, 248, 0.45);
  border-radius: 999px;
  background: rgba(8, 15, 28, 0.9);
  color: #e0f2fe;
  font-size: 12px;
  cursor: pointer;
  box-shadow: 0 6px 24px rgba(0, 0, 0, 0.4);
}
.launcher:hover {
  border-color: rgba(56, 189, 248, 0.9);
}
.launcher-mark {
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  background: linear-gradient(135deg, #0ea5e9, #22d3ee);
  color: #04121f;
  font-weight: 700;
  font-size: 11px;
}
.dock {
  position: fixed;
  left: 0;
  right: 60px;
  bottom: 0;
  z-index: 1150;
  height: 286px;
  display: flex;
  flex-direction: column;
  background: rgba(6, 12, 24, 0.94);
  border-top: 1px solid rgba(56, 189, 248, 0.35);
  box-shadow: 0 -10px 30px rgba(0, 0, 0, 0.45);
  color: #cbd5e1;
  font-size: 12px;
}
.dock.collapsed {
  height: 92px;
}
.dock-compact {
  height: 48px;
  padding: 0 8px 2px;
  background: rgba(2, 6, 23, 0.35);
}
.mini {
  position: fixed;
  right: 16px;
  bottom: 16px;
  z-index: 1200;
  width: 34px;
  height: 26px;
  border: 1px solid rgba(56, 189, 248, 0.45);
  border-radius: 6px;
  background: rgba(8, 15, 28, 0.9);
  color: #7dd3fc;
  font-size: 11px;
  cursor: pointer;
}
.dock-head {
  display: flex;
  align-items: center;
  gap: 14px;
  height: 44px;
  padding: 0 12px;
  border-bottom: 1px solid rgba(148, 163, 184, 0.16);
}
.dock-title {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #e2e8f0;
  font-weight: 600;
}
.dock-mark {
  padding: 1px 6px;
  border-radius: 4px;
  background: rgba(56, 189, 248, 0.18);
  color: #38bdf8;
  font-size: 11px;
}
.dock-date {
  color: #94a3b8;
  font-weight: 400;
  font-family: ui-monospace, monospace;
}
.dock-chips {
  display: flex;
  gap: 12px;
  color: #94a3b8;
  font-size: 11px;
}
.dock-chips b {
  color: #e2e8f0;
}
.dock-chips .behind b {
  color: #f87171;
}
.dock-chips .ahead b {
  color: #4ade80;
}
.dock-controls {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 4px;
}
.ctl {
  height: 24px;
  padding: 0 8px;
  border: 1px solid rgba(148, 163, 184, 0.3);
  border-radius: 4px;
  background: rgba(15, 23, 42, 0.8);
  color: #cbd5e1;
  font-size: 11px;
  cursor: pointer;
}
.ctl:hover {
  border-color: rgba(56, 189, 248, 0.6);
}
.ctl.on {
  background: rgba(56, 189, 248, 0.22);
  color: #7dd3fc;
  border-color: rgba(56, 189, 248, 0.6);
}
.ctl-play {
  min-width: 44px;
  color: #e0f2fe;
}
.ctl-select {
  padding: 0 4px;
}
.ctl-close {
  font-size: 16px;
  line-height: 1;
}
.dock-body {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: 210px minmax(0, 1fr) 250px;
}
.dock-tree,
.dock-card {
  min-height: 0;
}
.dock-center {
  min-width: 0;
  display: flex;
  flex-direction: column;
  justify-content: center;
  padding: 4px 8px 0;
  background: rgba(2, 6, 23, 0.35);
}
.dock-foot {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 26px;
  color: #64748b;
  font-size: 10px;
  overflow: hidden;
}
.legend {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.legend i {
  width: 8px;
  height: 8px;
  border-radius: 2px;
}
.dock-hint {
  margin-left: auto;
  white-space: nowrap;
}
.dock-loading,
.dock-error {
  padding: 20px;
  text-align: center;
  color: #94a3b8;
}
.dock-error {
  color: #f87171;
}
</style>
