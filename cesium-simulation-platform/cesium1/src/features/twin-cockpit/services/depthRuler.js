/**
 * DepthRuler —— 深度标尺（T1 深度轴统一）
 *
 * 沿矿区 z 轴（mine 系 z = 矿区标高）渲染六中段刻度线与标签：
 *   - 刻度：每中段一条水平虚线（置于矿体 bbox 西侧外，避免与模型重叠）
 *   - 标签：`中段 · 埋深`（埋深 = 940 − 标高，地表标高 +940 依据地应力报告）
 * 纯 entity 实现，X-ray（disableDepthTest），随图层开关显隐。
 */
import * as Cesium from 'cesium'

import { mineToCartesian } from '@/services/cesium/mineFrame.js'

const SURFACE_ELEV = 940
const LEVELS = [0, -50, -100, -150, -200, -250]
const RULER_X = -1250
const RULER_Y = 3450
const HALF = 120

let entities = []
let shown = false

function levelLabel(z) {
  return `${z === 0 ? '±0' : z} 中段 · 埋深 ${SURFACE_ELEV - z} m`
}

export function initDepthRuler(viewer) {
  destroyDepthRuler(viewer)
  const cyan = Cesium.Color.fromCssColorString('#38bdf8').withAlpha(0.85)
  for (const z of LEVELS) {
    const line = viewer.entities.add({
      polyline: {
        positions: [
          mineToCartesian(RULER_X - HALF, RULER_Y, z),
          mineToCartesian(RULER_X + HALF, RULER_Y, z)
        ],
        width: 2,
        material: new Cesium.PolylineDashMaterialProperty({ color: cyan, dashLength: 10 })
      }
    })
    const label = viewer.entities.add({
      position: mineToCartesian(RULER_X + HALF + 30, RULER_Y, z),
      label: {
        text: levelLabel(z),
        font: '12px system-ui, sans-serif',
        fillColor: Cesium.Color.fromCssColorString('#7dd3fc'),
        outlineColor: Cesium.Color.BLACK,
        outlineWidth: 3,
        style: Cesium.LabelStyle.FILL_AND_OUTLINE,
        verticalOrigin: Cesium.VerticalOrigin.CENTER,
        disableDepthTestDistance: Number.POSITIVE_INFINITY,
        showBackground: true,
        backgroundColor: Cesium.Color.fromCssColorString('#0b1220').withAlpha(0.72)
      }
    })
    // 地表参考短竖线：连接相邻中段刻度的竖轴
    entities.push(line, label)
  }
  // 竖轴：+0 到 -250 的连续竖线（标尺主干）
  const axis = viewer.entities.add({
    polyline: {
      positions: [
        mineToCartesian(RULER_X - HALF, RULER_Y, 0),
        mineToCartesian(RULER_X - HALF, RULER_Y, -250)
      ],
      width: 1.5,
      material: new Cesium.PolylineDashMaterialProperty({
        color: Cesium.Color.fromCssColorString('#38bdf8').withAlpha(0.5),
        dashLength: 16
      })
    }
  })
  entities.push(axis)
  entities.forEach(e => {
    e.show = shown
  })
}

export function setDepthRulerVisible(value) {
  shown = Boolean(value)
  entities.forEach(e => {
    e.show = shown
  })
}

export function isDepthRulerVisible() {
  return shown
}

export function destroyDepthRuler(viewer) {
  if (viewer && !viewer.isDestroyed?.()) {
    entities.forEach(e => viewer.entities.remove(e))
  }
  entities = []
}
