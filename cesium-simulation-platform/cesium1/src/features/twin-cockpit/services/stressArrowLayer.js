/**
 * StressArrowLayer —— 地应力实测 σ1 箭头图层（T2）
 *
 * 三中段实测 σ1：方向 = 方位角（从北顺时针）水平投影 + 倾角下潜；
 * 长度 ∝ 量值；标签含数值/方法/报告溯源；X-ray（disableDepthTest）。
 * 平面位置为示意点（沿矿体走向布设，实测报告未提供平面坐标）。
 */
import * as Cesium from 'cesium'

import { mineToCartesian } from '@/services/cesium/mineFrame.js'

// 实测点（z=矿区标高；xy 为沿矿体走向的示意平面位置）
const MEASURED = [
  { z: -50, x: -860, y: 3140 },
  { z: -100, x: -880, y: 3190 },
  { z: -150, x: -900, y: 3240 }
]
const M_PER_MPA = 2 // 箭头长度比例（m/MPa）
const SURFACE_ELEV = 940

let entities = []
let shown = false

function toDeg(v) {
  return (v * Math.PI) / 180
}

export function initStressArrows(viewer, rows) {
  destroyStressArrows(viewer)
  const color = Cesium.Color.fromCssColorString('#f59e0b')
  for (const r of rows) {
    const x = r.x ?? r.x_m ?? 0
    const y = r.y ?? r.y_m ?? 0
    const z = r.z ?? r.z_m ?? 0
    const az = toDeg(r.s1_azimuth_deg)
    const dip = toDeg(r.s1_dip_deg)
    const len = r.s1_mpa * M_PER_MPA
    // 方位角（北起顺时针）水平分量 + 倾角下潜
    const dx = Math.sin(az) * len
    const dy = Math.cos(az) * len
    const dz = -Math.sin(dip) * len
    const start = mineToCartesian(x, y, z)
    const end = mineToCartesian(x + dx, y + dy, z + dz)
    const shaft = viewer.entities.add({
      polyline: {
        positions: [start, end],
        width: 3,
        material: new Cesium.PolylineArrowMaterialProperty(color)
      }
    })
    const depth = SURFACE_ELEV - r.depth_m || z
    const label = viewer.entities.add({
      position: end,
      label: {
        text: `${r.level_name} 中段 σ1=${r.s1_mpa} MPa\n方位 ${r.s1_azimuth_deg}° 倾角 ${r.s1_dip_deg}°\n(${r.method || '实测'}, ${r.source_ref || ''})`,
        font: '12px system-ui, sans-serif',
        fillColor: Cesium.Color.fromCssColorString('#fbbf24'),
        outlineColor: Cesium.Color.BLACK,
        outlineWidth: 3,
        style: Cesium.LabelStyle.FILL_AND_OUTLINE,
        verticalOrigin: Cesium.VerticalOrigin.BOTTOM,
        disableDepthTestDistance: Number.POSITIVE_INFINITY,
        showBackground: true,
        backgroundColor: Cesium.Color.fromCssColorString('#0b1220').withAlpha(0.78)
      }
    })
    void depth
    shaft.show = shown
    label.show = shown
    entities.push(shaft, label)
  }
}

export function setStressArrowsVisible(value) {
  shown = Boolean(value)
  entities.forEach(e => {
    e.show = shown
  })
}

export function isStressArrowsVisible() {
  return shown
}

export function destroyStressArrows(viewer) {
  if (viewer && !viewer.isDestroyed?.()) {
    entities.forEach(e => viewer.entities.remove(e))
  }
  entities = []
}
