/**
 * 矿山本地坐标入口（mine → ECEF）
 *
 * 从 schedulingCesium.js 抽出，4D 叠加层与调度层共用同一份锚点与变换，
 * 避免第二套常量导致"图纸与实建对不上"。
 */
import * as Cesium from 'cesium'

import { useViewerStore } from '@/stores/viewerStore.js'

export const MINE_ANCHOR = [-764.027008, 1186.869202, 899.321899]
export const MINE_LON = 86.339444
export const MINE_LAT = 48.290278
export const MINE_HEIGHT = 1000.0

let mineMatrix = null

/** mine→ECEF 4×4（列主序），与后端聚合 tileset 同一变换 */
export function getMineMatrix() {
  if (mineMatrix) return mineMatrix
  const lon = Cesium.Math.toRadians(MINE_LON)
  const lat = Cesium.Math.toRadians(MINE_LAT)
  const a = 6378137.0
  const e2 = 0.00669437999014
  const N = a / Math.sqrt(1 - e2 * Math.sin(lat) ** 2)
  const p = new Cesium.Cartesian3(
    (N + MINE_HEIGHT) * Math.cos(lat) * Math.cos(lon),
    (N + MINE_HEIGHT) * Math.cos(lat) * Math.sin(lon),
    (N * (1 - e2) + MINE_HEIGHT) * Math.sin(lat)
  )
  const east = new Cesium.Cartesian3(-Math.sin(lon), Math.cos(lon), 0)
  const north = new Cesium.Cartesian3(
    -Math.sin(lat) * Math.cos(lon),
    -Math.sin(lat) * Math.sin(lon),
    Math.cos(lat)
  )
  const up = new Cesium.Cartesian3(
    Math.cos(lat) * Math.cos(lon),
    Math.cos(lat) * Math.sin(lon),
    Math.sin(lat)
  )
  const t = new Cesium.Cartesian3(
    p.x - (east.x * MINE_ANCHOR[0] + north.x * MINE_ANCHOR[1] + up.x * MINE_ANCHOR[2]),
    p.y - (east.y * MINE_ANCHOR[0] + north.y * MINE_ANCHOR[1] + up.y * MINE_ANCHOR[2]),
    p.z - (east.z * MINE_ANCHOR[0] + north.z * MINE_ANCHOR[1] + up.z * MINE_ANCHOR[2])
  )
  mineMatrix = new Cesium.Matrix4(
    east.x,
    north.x,
    up.x,
    t.x,
    east.y,
    north.y,
    up.y,
    t.y,
    east.z,
    north.z,
    up.z,
    t.z,
    0,
    0,
    0,
    1
  )
  return mineMatrix
}

/** mine 系 → ECEF */
export function mineToCartesian(x, y, z) {
  return Cesium.Matrix4.multiplyByPoint(
    getMineMatrix(),
    new Cesium.Cartesian3(x, y, z),
    new Cesium.Cartesian3()
  )
}

/** 主 viewer（可能尚未就绪，轮询至存在为止） */
export function getViewerWhenReady(timeoutMs = 15000) {
  return new Promise(resolve => {
    const t0 = Date.now()
    const tryGet = () => {
      let viewer = null
      try {
        const store = useViewerStore()
        const raw = store.viewer
        viewer = raw && !raw.isDestroyed?.() ? raw : null
      } catch (error) {
        viewer = null
      }
      if (viewer) return resolve(viewer)
      if (Date.now() - t0 > timeoutMs) return resolve(null)
      setTimeout(tryGet, 500)
    }
    tryGet()
  })
}
