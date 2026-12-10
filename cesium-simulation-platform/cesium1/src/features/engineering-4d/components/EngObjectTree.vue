<template>
  <div class="tree">
    <div class="tree-head">
      <span>工程对象</span>
      <span class="tree-count">{{ visibleCount }}</span>
    </div>
    <input v-model="keyword" class="tree-search" placeholder="筛选采场 / 巷道" />
    <div class="tree-body">
      <div v-for="group in groups" :key="group.level" class="tree-group">
        <div class="tree-level" @click="toggle(group.level)">
          <span class="tree-caret">{{ expanded[group.level] !== false ? '▾' : '▸' }}</span>
          <span>{{ group.label }}</span>
          <span class="tree-count">{{ group.stopes.length }} 采场</span>
        </div>
        <template v-if="expanded[group.level] !== false">
          <div
            v-for="item in group.stopes"
            :key="item.id"
            class="tree-row"
            :class="{ active: item.id === selectedId }"
            @click="$emit('select', item.id)"
            @dblclick="$emit('focus', item.id)"
          >
            <span class="dot" :style="{ background: colorOf(item.id) }" />
            <span class="tree-name" :title="item.name">{{ displayName(item) }}</span>
            <span class="tree-stage">{{ stageOf(item.id) }}</span>
          </div>
          <div
            v-for="item in group.drifts"
            :key="item.id"
            class="tree-row tree-row-sub"
            :class="{ active: item.id === selectedId }"
            @click="$emit('select', item.id)"
            @dblclick="$emit('focus', item.id)"
          >
            <span class="dot dot-sub" :style="{ background: colorOf(item.id) }" />
            <span class="tree-name" :title="item.name">{{ displayName(item) }}</span>
            <span class="tree-stage">{{ stageOf(item.id) }}</span>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, reactive, ref } from 'vue'

import { LEVEL_LABELS, stageColor, stageLabel } from '../services/engStyles.js'

const props = defineProps({
  objects: { type: Array, default: () => [] },
  states: { type: Map, default: () => new Map() },
  selectedId: { type: String, default: '' }
})
defineEmits(['select', 'focus'])

const keyword = ref('')
const expanded = reactive({})

function displayName(obj) {
  if (obj.id.startsWith('cc_')) {
    const parts = String(obj.name || '').split('__')
    return parts[parts.length - 1] || obj.id
  }
  return obj.name || obj.id
}

function stageOf(id) {
  const state = props.states.get(id)
  return state ? stageLabel(state.stage) : '—'
}

function colorOf(id) {
  const state = props.states.get(id)
  return state ? stageColor(state.stage) : '#475569'
}

const groups = computed(() => {
  const map = new Map()
  const match = obj =>
    !keyword.value ||
    String(obj.name || obj.id).includes(keyword.value) ||
    obj.id.includes(keyword.value)
  for (const obj of props.objects) {
    if (obj.type !== 'stope' && obj.type !== 'drift') continue
    if (!match(obj)) continue
    const level = String(Math.round(obj.level_z ?? 0))
    if (!map.has(level)) {
      map.set(level, {
        level: Number(level),
        label: LEVEL_LABELS[level] || `${level} m`,
        stopes: [],
        drifts: []
      })
    }
    const group = map.get(level)
    if (obj.type === 'stope') group.stopes.push(obj)
    else group.drifts.push(obj)
  }
  for (const group of map.values()) {
    group.stopes.sort((a, b) => String(a.id).localeCompare(String(b.id)))
    group.drifts.sort((a, b) => String(a.id).localeCompare(String(b.id)))
  }
  return [...map.values()].sort((a, b) => b.level - a.level)
})

const visibleCount = computed(() =>
  groups.value.reduce((sum, group) => sum + group.stopes.length + group.drifts.length, 0)
)

function toggle(level) {
  expanded[level] = !expanded[level]
}
</script>

<style scoped>
.tree {
  display: flex;
  flex-direction: column;
  min-width: 0;
  height: 100%;
  background: rgba(2, 6, 23, 0.45);
  border-right: 1px solid rgba(148, 163, 184, 0.18);
}
.tree-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 10px;
  font-size: 12px;
  color: #cbd5e1;
  border-bottom: 1px solid rgba(148, 163, 184, 0.15);
}
.tree-count {
  color: #64748b;
  font-size: 11px;
}
.tree-search {
  margin: 6px 8px;
  padding: 4px 6px;
  font-size: 11px;
  color: #e2e8f0;
  background: rgba(15, 23, 42, 0.8);
  border: 1px solid rgba(148, 163, 184, 0.25);
  border-radius: 4px;
  outline: none;
}
.tree-body {
  flex: 1;
  overflow: auto;
  padding-bottom: 6px;
}
.tree-group {
  margin-bottom: 2px;
}
.tree-level {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px;
  font-size: 11px;
  color: #94a3b8;
  cursor: pointer;
  background: rgba(30, 41, 59, 0.5);
}
.tree-caret {
  width: 10px;
}
.tree-row {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 3px 8px 3px 18px;
  font-size: 11px;
  color: #cbd5e1;
  cursor: pointer;
}
.tree-row:hover {
  background: rgba(56, 189, 248, 0.1);
}
.tree-row.active {
  background: rgba(56, 189, 248, 0.18);
  color: #e0f2fe;
}
.tree-row-sub {
  padding-left: 26px;
  color: #94a3b8;
}
.dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex: none;
}
.dot-sub {
  border-radius: 1px;
}
.tree-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tree-stage {
  color: #64748b;
  font-size: 10px;
}
</style>
