/**
 * 4D 三维叠加层：采场（矿体/空区/充填）、巷道进度、支护点
 *
 * 只消费"状态 → 几何参数"的纯映射，不读数据库、不归约。
 * 状态由 useEngineering4D 传入（已含 stage/progress/fillProgress）。
 *
 * 渲染说明（2026-12-10 修复）：
 * 采场三层原先用 Entity box，几何被不透明的全矿 3D Tiles 模型（ashele）
 * 完全遮挡——播放动画每帧都在更新实体属性，但画面零变化（像素级实测）。
 * 且聚合瓦片不支持 Cesium3DTileStyle 半透明（已知问题），Entity box 也无法
 * 关闭深度测试。故改为 Primitive + PerInstanceColorAppearance（depthTest off）：
 * - 盒子从任意视角透视可见，全矿模型保持可见（符合"默认全域+模型可见"的反馈）；
 * - 生长动画用 modelMatrix 缩放驱动（uniform 级更新，无几何重建）；
 * - 颜色反馈用 getGeometryInstanceAttributes 就地更新（无 batch 重建）。
 */
import * as Cesium from 'cesium'

import { mineToCartesian } from '@/services/cesium/mineFrame.js'

const COLORS = {
  ore: Cesium.Color.fromCssColorString('#b08d57').withAlpha(0.18),
  oreEdge: Cesium.Color.fromCssColorString('#d8b46a').withAlpha(0.7),
  void: Cesium.Color.fromCssColorString('#d9534f').withAlpha(0.3),
  fill: Cesium.Color.fromCssColorString('#4a90a4').withAlpha(0.3),
  driftBuilt: Cesium.Color.fromCssColorString('#38bdf8').withAlpha(0.55),
  driftPlanned: Cesium.Color.fromCssColorString('#94a3b8').withAlpha(0.55),
  face: Cesium.Color.fromCssColorString('#f59e0b'),
  support: Cesium.Color.fromCssColorString('#fbbf24').withAlpha(0.9)
}

const VOID_STAGES = new Set(['mucking', 'filling', 'cured', 'closed'])
const FILL_STAGES = new Set(['filling', 'cured', 'closed'])

// X-ray 盒子：显隐阈值 0.3 m（与旧行为一致）；颜色就地名缓存的 handle 按 primitive 记
const SHOW_MIN_RATIO = 0.006

// 每帧矩阵/颜色写入的复用对象（更新在同一线程内同步完成，无并发问题）
const SCRATCH_TRANSLATION = new Cesium.Matrix4()
const SCRATCH_SCALE = new Cesium.Matrix4()
const SCRATCH_SCALE_VEC = new Cesium.Cartesian3(1, 1, 1)

function stopeGeometry(obj) {
  const params = obj.geom_params || {}
  const center = params.center || [0, 0, 0]
  const size = params.size || [35, 12, 50]
  return {
    center,
    length: Number(size[0]) || 35,
    width: Number(size[1]) || 12,
    height: Number(size[2]) || 50,
    floor: center[2] - (Number(size[2]) || 50) / 2,
    strike: Number(params.strike_deg) || 0
  }
}

/**
 * 透视盒（depthTest off）：隔绝不透明岩体遮挡，任意视角可见。
 * 尺寸建成满高，生长由 modelMatrix 的 z 缩放驱动，避免逐帧重建几何。
 * instanceId 显式命名，供 getGeometryInstanceAttributes 就地改色。
 */
function makeXrayBox(dimensions, color, instanceId) {
  return new Cesium.Primitive({
    geometryInstances: new Cesium.GeometryInstance({
      id: instanceId,
      geometry: Cesium.BoxGeometry.fromDimensions({
        vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT,
        dimensions
      }),
      // 每个实例独享矩阵（构造函数默认值可能是共享的 IDENTITY，不可就地改写）
      modelMatrix: Cesium.Matrix4.clone(Cesium.Matrix4.IDENTITY, new Cesium.Matrix4()),
      attributes: { color: Cesium.ColorGeometryInstanceAttribute.fromColor(color) }
    }),
    appearance: new Cesium.PerInstanceColorAppearance({
      translucent: true,
      closed: true,
      renderState: { depthTest: { enabled: false }, depthMask: false }
    }),
    asynchronous: false,
    show: false
  })
}

function slicePolyline(points, progress) {
  if (!points || points.length < 2) return null
  const ratio = Math.max(0, Math.min(1, Number(progress) || 0))
  if (ratio <= 0.001) return null

  const lengths = [0]
  let total = 0
  for (let i = 1; i < points.length; i += 1) {
    const a = points[i - 1]
    const b = points[i]
    total += Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2])
    lengths.push(total)
  }
  const target = total * ratio
  const result = [points[0]]
  for (let i = 1; i < points.length; i += 1) {
    if (lengths[i] <= target) {
      result.push(points[i])
      continue
    }
    const segment = lengths[i] - lengths[i - 1]
    const local = segment > 0 ? (target - lengths[i - 1]) / segment : 0
    result.push([
      points[i - 1][0] + (points[i][0] - points[i - 1][0]) * local,
      points[i - 1][1] + (points[i][1] - points[i - 1][1]) * local,
      points[i - 1][2] + (points[i][2] - points[i - 1][2]) * local
    ])
    break
  }
  return result.length >= 2 ? result : null
}

function cartesianPath(points) {
  return points.map(point => mineToCartesian(point[0], point[1], point[2]))
}

function driftShape(section) {
  const width = Number(section?.w) || 4.8
  const height = Number(section?.h) || 4.0
  return [
    new Cesium.Cartesian2(-width / 2, 0),
    new Cesium.Cartesian2(width / 2, 0),
    new Cesium.Cartesian2(width / 2, height),
    new Cesium.Cartesian2(-width / 2, height),
    new Cesium.Cartesian2(-width / 2, 0)
  ]
}

function sampleSupport(objectsById) {
  const layout = new Map()
  for (const obj of objectsById.values()) {
    if (obj.type !== 'support') continue
    const hostId = obj.geom_params?.host_id || obj.links?.host
    const host = objectsById.get(hostId)
    if (!host) continue
    const spacing = Number(obj.geom_params?.spacing_m) || 3
    const count =
      Number(obj.attrs?.count) || Math.floor((host.geom_params?.length_m || 100) / spacing)
    const line = host.geom_params?.polyline3 || []
    const points = []
    for (let i = 0; i < count; i += 1) {
      const ratio = count > 1 ? i / (count - 1) : 0
      if (line.length < 2) break
      const total = host.geom_params?.length_m || 100
      const distance = ratio * total
      const segments = Math.max(1, line.length - 1)
      const per = total / segments
      const index = Math.min(segments - 1, Math.floor(distance / per))
      const local = per > 0 ? (distance - index * per) / per : 0
      const a = line[index]
      const b = line[index + 1]
      points.push([
        a[0] + (b[0] - a[0]) * local,
        a[1] + (b[1] - a[1]) * local,
        a[2] + (b[2] - a[2]) * local
      ])
    }
    layout.set(obj.id, { hostId, points, count })
  }
  return layout
}

export function createEngLayer() {
  let viewer = null
  let visible = true
  const stopeEntities = new Map()
  const driftEntities = new Map()
  const supportPoints = new Map()
  const colorAttrs = new Map()
  let supportCollection = null
  let levelFilter = null
  let updateCount = 0
  let selectedObjectId = null
  let stopeUpdates = 0
  let baseTileset = null
  const lastApplied = new Map()

  // ── 真实模型驱动层（geom_params.model 绑定）───────────────────────
  // stope：mini tileset + clippingPlanes 裁剪生长（真网格）
  // drift：mini tileset + style 段白名单显隐（tunnel_solid 分段实体）
  const modelStopes = new Map() // id -> { cfg, tileset, plane, ready }
  const modelDrifts = new Map() // id -> { cfg, tileset, shownCount, ready }
  let aggStyleApplied = false
  const AGG_HIDE_COMPONENTS = new Set() // 聚合模型中需隐藏的真实采场组件
  const MODEL_ASSET_BASE = '/3d/ashele/'
  // 最近一次 update 参数：驱动 tileset 异步加载完成后重放，避免静止状态下永不显形
  let lastUpdateArgs = null

  const MODEL_STOPE_IDS = [
    'cc_001',
    'cc_002',
    'cc_003',
    'cc_004',
    'cc_005',
    'cc_007',
    'cc_008',
    'cc_009',
    'cc_010',
    'cc_011',
    'cc_012',
    'cc_013',
    'ck_001',
    'ck_002',
    'ck_003',
    'ck_004',
    'ck_005',
    'ck_006',
    'ck_007',
    'ck_008',
    'ck_009',
    'ck_010',
    'ck_011',
    'ck_012'
  ]

  function modelStyle(level) {
    if (level == null) return undefined
    const keep =
      level >= 50
        ? ['cc_010', 'cc_011', 'cc_012', 'cc_013']
        : level === 0
          ? ['cc_001', 'cc_002', 'cc_003', 'cc_004', 'cc_005', 'cc_007', 'cc_008', 'cc_009']
          : []
    const keepExpr = keep.length
      ? keep.map(id => `\${component} === '${id}'`).join(' || ')
      : 'false'
    const hideExpr = MODEL_STOPE_IDS.map(id => `\${component} !== '${id}'`).join(' && ')
    const expression = `!\${component} || ${keepExpr} || (${hideExpr})`
    return new Cesium.Cesium3DTileStyle({ show: expression })
  }

  function applyModelStyle(level) {
    if (!baseTileset) return
    baseTileset.style = modelStyle(level)
  }

  function init(instance, objects) {
    destroy()
    viewer = instance
    baseTileset =
      viewer.scene.primitives._primitives.find(
        primitive =>
          primitive instanceof Cesium.Cesium3DTileset &&
          String(primitive._url || '').includes('/3d/ashele/tileset.json') &&
          !String(primitive._url || '').includes('tunnel_solid')
      ) || null
    const objectsById = new Map(objects.map(obj => [obj.id, obj]))
    supportCollection = new Cesium.PointPrimitiveCollection()
    viewer.scene.primitives.add(supportCollection)

    for (const obj of objects) {
      if (obj.type === 'stope') {
        const geom = stopeGeometry(obj)
        const fullDims = new Cesium.Cartesian3(geom.length, geom.width, geom.height)
        const ore = makeXrayBox(fullDims, COLORS.ore, `${obj.id}:ore`)
        const voidPrim = makeXrayBox(
          new Cesium.Cartesian3(geom.length, geom.width, geom.height),
          COLORS.void,
          `${obj.id}:void`
        )
        const fill = makeXrayBox(
          new Cesium.Cartesian3(geom.length, geom.width, geom.height),
          COLORS.fill,
          `${obj.id}:fill`
        )
        viewer.scene.primitives.add(ore)
        viewer.scene.primitives.add(voidPrim)
        viewer.scene.primitives.add(fill)
        const label = viewer.entities.add({
          position: mineToCartesian(geom.center[0], geom.center[1], geom.center[2]),
          label: {
            text: '',
            font: '12px system-ui, sans-serif',
            fillColor: Cesium.Color.WHITE,
            outlineColor: Cesium.Color.BLACK,
            outlineWidth: 3,
            style: Cesium.LabelStyle.FILL_AND_OUTLINE,
            pixelOffset: new Cesium.Cartesian2(0, -18),
            disableDepthTestDistance: Number.POSITIVE_INFINITY
          }
        })
        label.show = false
        stopeEntities.set(obj.id, {
          geom,
          ids: { ore: `${obj.id}:ore`, void: `${obj.id}:void`, fill: `${obj.id}:fill` },
          ore,
          void: voidPrim,
          fill,
          label,
          // 供 debugObject / 测试读取的最近一次应用状态
          state: {
            ore: { show: false, z: 0, pos: null },
            void: { show: false, z: 0, pos: null },
            fill: { show: false, z: 0, pos: null }
          }
        })
      } else if (obj.type === 'drift') {
        const line = obj.geom_params?.polyline3 || []
        if (line.length < 2) continue
        const dashes = viewer.entities.add({
          polyline: {
            positions: cartesianPath(line),
            width: 1,
            material: new Cesium.PolylineDashMaterialProperty({
              color: COLORS.driftPlanned,
              dashLength: 12
            })
          }
        })
        const tube = viewer.entities.add({
          polylineVolume: {
            positions: cartesianPath(line),
            shape: driftShape(obj.geom_params?.section),
            material: COLORS.driftBuilt
          }
        })
        const face = viewer.entities.add({
          position: mineToCartesian(line[0][0], line[0][1], line[0][2]),
          point: {
            pixelSize: 9,
            color: COLORS.face,
            outlineColor: Cesium.Color.BLACK,
            outlineWidth: 1,
            disableDepthTestDistance: Number.POSITIVE_INFINITY
          }
        })
        tube.show = false
        face.show = false
        driftEntities.set(obj.id, {
          dashes,
          tube,
          face,
          line,
          length: Number(obj.geom_params?.length_m) || 150
        })
      }
    }

    // 收集真实模型绑定（tileset 相对路径 / 分段映射），实体就绪后启动懒加载
    AGG_HIDE_COMPONENTS.clear()
    for (const obj of objects) {
      const model = obj.geom_params?.model
      if (!model || !model.tileset) continue
      if (obj.type === 'stope' && model.component) {
        AGG_HIDE_COMPONENTS.add(model.component)
        const entry3d = stopeEntities.get(obj.id)
        if (entry3d) {
          entry3d.isModel = true
          void ensureModelStope(obj.id, model)
        }
      } else if (obj.type === 'drift') {
        const entry3d = driftEntities.get(obj.id)
        if (entry3d) {
          entry3d.isModel = true
          void ensureModelDrift(obj.id, model)
        }
      }
    }
    // 4D 层接管：隐藏聚合模型中的真实采场网格（驱动实例负责渲染）
    setAggComponentsHidden(true)

    for (const [supportId, layout] of sampleSupport(objectsById)) {
      const points = layout.points.map(point =>
        supportCollection.add({
          position: mineToCartesian(point[0], point[1], point[2]),
          pixelSize: 4,
          color: COLORS.support,
          show: false,
          disableDepthTestDistance: Number.POSITIVE_INFINITY
        })
      )
      supportPoints.set(supportId, { hostId: layout.hostId, points, count: layout.count })
    }

    return {
      stopeCount: stopeEntities.size,
      driftCount: driftEntities.size,
      supportCount: supportPoints.size
    }
  }

  /**
   * 更新一块 X-ray 盒：ratio 为当前高度/满高比例。
   * 矩阵与颜色就地写入 primitive，不重建几何。
   */
  function applyBoxPart(entry, part, ratio, color) {
    const prim = entry[part]
    const record = entry.state[part]
    if (!visible || ratio <= SHOW_MIN_RATIO) {
      prim.show = false
      record.show = false
      return
    }
    const { geom } = entry
    const height = geom.height * Math.min(1, ratio)
    const center = mineToCartesian(geom.center[0], geom.center[1], geom.floor + height / 2)
    Cesium.Matrix4.fromTranslation(center, SCRATCH_TRANSLATION)
    SCRATCH_SCALE_VEC.z = geom.height > 0 ? height / geom.height : 1
    Cesium.Matrix4.fromScale(SCRATCH_SCALE_VEC, SCRATCH_SCALE)
    Cesium.Matrix4.multiply(SCRATCH_TRANSLATION, SCRATCH_SCALE, prim.modelMatrix)
    prim.show = true
    record.show = true
    record.z = height
    record.pos = center

    if (color && prim.ready) {
      let attr = colorAttrs.get(prim)
      if (!attr) {
        // 参数是实例 id（init 时显式命名），不是属性名
        attr = prim.getGeometryInstanceAttributes(entry.ids[part])
        colorAttrs.set(prim, attr)
      }
      attr.value = Cesium.ColorGeometryInstanceAttribute.toValue(color, attr.value)
    }
  }

  function applyStope(id, state, fillState) {
    const entry = stopeEntities.get(id)
    if (!entry || !state) return
    const { geom } = entry
    const stage = state.stage
    const progress = Number(state.progress) || 0
    const mined = VOID_STAGES.has(stage)
      ? stage === 'mucking'
        ? progress * geom.height
        : geom.height
      : 0
    const fillP = FILL_STAGES.has(stage) ? Number(fillState?.progress) || 0 : 0
    const fillHeight = fillP * geom.height
    const voidHeight = Math.max(0, mined - fillHeight)

    // key 含 selectedObjectId：选中切换时标签也需重应用
    const key = `${visible}|${selectedObjectId}|${stage}|${progress.toFixed(4)}|${fillP.toFixed(4)}`
    if (lastApplied.get(id) === key) return
    lastApplied.set(id, key)
    stopeUpdates += 1

    const active = ['developed', 'drilled', 'blasted', 'mucking', 'filling'].includes(stage)
    if (entry.label) entry.label.show = visible && active && state.object_id === selectedObjectId
    if (entry.label?.show) {
      const names = {
        developed: '采准',
        drilled: '凿岩',
        blasted: '落矿',
        mucking: '出矿',
        filling: '充填'
      }
      entry.label.position = mineToCartesian(
        geom.center[0],
        geom.center[1],
        geom.floor + geom.height + 4
      )
      entry.label.label.text = `${names[stage] || stage} ${Math.round(progress * 100)}%`
    }

    // 矿体：planned 弱显示；采准/凿岩透明度随进度渐变；落矿完成后由空区/充填接管
    if (entry.isModel) {
      // 真实网格接管矿体形态：仅 planned 用弱矿体盒示意设计位置
      if (stage === 'planned' && visible) {
        applyBoxPart(entry, 'ore', 1, Cesium.Color.fromCssColorString('#b08d57').withAlpha(0.1))
      } else {
        applyBoxPart(entry, 'ore', 0)
      }
      applyModelStope(id, state, entry)
    } else {
      const oreVisible = !VOID_STAGES.has(stage)
      if (oreVisible) {
        let alpha
        if (stage === 'planned') alpha = 0.14
        else if (stage === 'blasted') alpha = 0.42
        else alpha = 0.14 + 0.2 * Math.min(1, Math.max(0, progress))
        applyBoxPart(entry, 'ore', 1, Cesium.Color.fromCssColorString('#b08d57').withAlpha(alpha))
      } else {
        applyBoxPart(entry, 'ore', 0)
      }
    }

    applyBoxPart(entry, 'void', voidHeight / geom.height, COLORS.void)
    applyBoxPart(entry, 'fill', fillHeight / geom.height, COLORS.fill)
  }

  function applyDrift(id, state) {
    const entry = driftEntities.get(id)
    if (!entry || !state) return
    const progress = Math.max(0, Math.min(1, Number(state.progress) || 0))
    const key = `${visible}|${progress.toFixed(4)}`
    if (lastApplied.get(id) === key) return
    lastApplied.set(id, key)
    stopeUpdates += 1

    if (entry.isModel) {
      // 真实实体分段接管掘进形态：拟合管体隐藏，保留设计虚线与掌子面
      entry.tube.show = false
      applyModelDrift(id, state)
      const sliced = slicePolyline(entry.line, progress)
      if (sliced) {
        const tip = sliced[sliced.length - 1]
        entry.face.position = mineToCartesian(tip[0], tip[1], tip[2])
        entry.face.show = visible && progress > 0.001 && progress < 0.999
      } else {
        entry.face.show = false
      }
      entry.dashes.show = visible
      return
    }

    const sliced = slicePolyline(entry.line, progress)
    entry.tube.show = visible && Boolean(sliced)
    if (sliced) {
      entry.tube.polylineVolume.positions = cartesianPath(sliced)
      const tip = sliced[sliced.length - 1]
      entry.face.position = mineToCartesian(tip[0], tip[1], tip[2])
      entry.face.show = visible
    } else {
      entry.face.show = false
    }
    entry.dashes.show = visible
  }

  function applySupport(id, state, driftStates) {
    const entry = supportPoints.get(id)
    if (!entry) return
    const progress = Number(state?.progress) || 0
    const host = driftStates.get(entry.hostId)
    const show = visible && Boolean(host) && Number(host?.progress) > 0.01
    const installed = Math.round(progress * entry.count)
    for (let i = 0; i < entry.points.length; i += 1) {
      entry.points[i].show = show && i < installed
    }
  }

  // ── 真实模型驱动（mini tileset 懒加载 + 裁剪生长 / 分段显隐）──────────
  async function ensureModelStope(id, cfg) {
    let entry = modelStopes.get(id)
    if (entry) return entry
    entry = { cfg, tileset: null, plane: null, ready: false }
    modelStopes.set(id, entry)
    try {
      const tileset = await Cesium.Cesium3DTileset.fromUrl(
        `${MODEL_ASSET_BASE}${cfg.tileset}/tileset.json`,
        { maximumScreenSpaceError: 16, show: false }
      )
      if (!viewer || viewer.isDestroyed?.()) {
        viewer.scene.primitives.remove(tileset)
        return entry
      }
      // 裁剪面坐标系 = Cesium 自动生成的 ENU(boundingSphere 中心)：
      // 平面 distance 是相对采场中心海拔的偏移（见 applyModelStope）
      const plane = new Cesium.ClippingPlane(new Cesium.Cartesian3(0, 0, -1), 0)
      tileset.clippingPlanes = new Cesium.ClippingPlaneCollection({
        planes: [plane],
        enabled: true
      })
      tileset.show = false
      viewer.scene.primitives.add(tileset)
      entry.tileset = tileset
      entry.plane = plane
      entry.ready = true
      // 清除该对象的应用去重，使重放的 update 重新走一遍显隐逻辑
      lastApplied.delete(id)
      if (lastUpdateArgs)
        update(lastUpdateArgs.states, lastUpdateArgs.objectsById, lastUpdateArgs.options)
    } catch (error) {
      console.warn('[eng4d] 采场驱动模型加载失败，回退拟合层', id, error)
      modelStopes.delete(id)
    }
    return entry
  }

  async function ensureModelDrift(id, cfg) {
    let entry = modelDrifts.get(id)
    if (entry) return entry
    entry = { cfg, tileset: null, shownCount: -1, ready: false }
    modelDrifts.set(id, entry)
    try {
      const tileset = await Cesium.Cesium3DTileset.fromUrl(
        `${MODEL_ASSET_BASE}${cfg.tileset}/tileset.json`,
        { maximumScreenSpaceError: 16, show: false }
      )
      if (!viewer || viewer.isDestroyed?.()) return entry
      tileset.show = false
      viewer.scene.primitives.add(tileset)
      entry.tileset = tileset
      entry.ready = true
      // 清除该对象的应用去重，使重放的 update 重新走一遍显隐逻辑
      lastApplied.delete(id)
      if (lastUpdateArgs)
        update(lastUpdateArgs.states, lastUpdateArgs.objectsById, lastUpdateArgs.options)
    } catch (error) {
      console.warn('[eng4d] 巷道驱动模型加载失败，回退拟合层', id, error)
      modelDrifts.delete(id)
    }
    return entry
  }

  /** 真实采场网格：施工阶段裁剪显形，出矿阶段自下而上退掉 */
  function applyModelStope(id, state, entry3d) {
    const entry = modelStopes.get(id)
    if (!entry || !entry.tileset || !state) return
    const stage = state.stage
    const progress = Math.max(0, Math.min(1, Number(state.progress) || 0))
    const tileset = entry.tileset
    const { geom } = entry3d
    const floor = geom.floor
    const top = floor + geom.height

    if (stage === 'planned' || stage === 'cured' || stage === 'closed') {
      tileset.show = false
      return
    }
    tileset.show = visible

    if (stage === 'mucking') {
      // 出矿：矿石自下而上被采出（保留 plane 正法向侧 = 上部）
      // planes 在 ENU(采场中心) 系：z_up = mine_z - cz
      const cz = geom.floor + geom.height / 2
      entry.plane.normal = new Cesium.Cartesian3(0, 0, 1)
      entry.plane.distance = floor + progress * geom.height - cz
    } else {
      // 采准/凿岩/落矿：网格自下而上显形（保留 z_mine < h）
      const h = stage === 'blasted' ? top : floor + progress * geom.height
      const cz = geom.floor + geom.height / 2
      entry.plane.normal = new Cesium.Cartesian3(0, 0, -1)
      entry.plane.distance = cz - h
    }
    // 落矿完成色调加深（阶段切换时才更新 style，非逐帧）
    const styleAlpha = stage === 'blasted' ? 0.95 : 0.4
    if (entry.lastStyleAlpha !== styleAlpha) {
      entry.lastStyleAlpha = styleAlpha
      tileset.style = new Cesium.Cesium3DTileStyle({
        color: `color('#c98d4a', ${styleAlpha})`
      })
    }
  }

  /** 真实巷道实体：掘进段白名单显隐（跨段才更新 style） */
  function applyModelDrift(id, state) {
    const entry = modelDrifts.get(id)
    if (!entry || !entry.tileset || !state) return
    const stage = state.stage
    // in_service/breakthrough：建成运营 = 全通
    const done = stage === 'in_service' || stage === 'breakthrough'
    const progress = done ? 1 : Math.max(0, Math.min(1, Number(state.progress) || 0))
    const ratios = Object.entries(entry.cfg.segments || {})
    const sorted = ratios
      .map(([component, ratio]) => ({ component, ratio: Number(ratio) || 0 }))
      .sort((a, b) => a.ratio - b.ratio)
    if (sorted.length === 0) return
    const shown = progress > 0.001 ? sorted.filter(s => s.ratio <= progress + 1e-6) : []
    if (entry.shownCount === shown.length) return
    entry.shownCount = shown.length
    if (shown.length === 0) {
      entry.tileset.show = false
      return
    }
    const expr = shown.map(s => `\${component} === '${s.component}'`).join(' || ')
    entry.tileset.style = new Cesium.Cesium3DTileStyle({ show: expr })
    entry.tileset.show = visible
  }

  /** 聚合模型隐藏真实采场网格（避免与驱动实例重复渲染） */
  function setAggComponentsHidden(hidden) {
    if (!baseTileset) return
    if (hidden && AGG_HIDE_COMPONENTS.size > 0) {
      // 注意：Cesium 表达式的 ! 不接受字符串操作数，只能用 !== 比较链
      const hideExpr = [...AGG_HIDE_COMPONENTS].map(id => `\${component} !== '${id}'`).join(' && ')
      baseTileset.style = new Cesium.Cesium3DTileStyle({ show: hideExpr })
      aggStyleApplied = true
    } else if (aggStyleApplied) {
      baseTileset.style = undefined
      aggStyleApplied = false
    }
  }

  function disposeModelLayers() {
    if (viewer && !viewer.isDestroyed?.()) {
      for (const entry of modelStopes.values()) {
        if (entry.tileset) viewer.scene.primitives.remove(entry.tileset)
      }
      for (const entry of modelDrifts.values()) {
        if (entry.tileset) viewer.scene.primitives.remove(entry.tileset)
      }
    }
    modelStopes.clear()
    modelDrifts.clear()
    setAggComponentsHidden(false)
  }

  function update(statesByObject, objectsById, options = {}) {
    updateCount += 1
    lastUpdateArgs = { states: statesByObject, objectsById, options }
    selectedObjectId = options.selectedId || null
    if (import.meta.env.DEV) {
      // 诊断：驱动对象的 state 覆盖情况（首帧后不再累计）
      if (updateCount <= 3) {
        let noState = 0
        for (const id of modelDrifts.keys()) {
          if (!statesByObject.get(id)) noState += 1
        }
        for (const id of modelStopes.keys()) {
          if (!statesByObject.get(id)) noState += 1
        }
        window.__eng4dDiag = { updateCount, noState, total: modelDrifts.size + modelStopes.size }
      }
    }
    if (!viewer || viewer.isDestroyed?.()) return
    // 只有显式传入才改写内部可见标志，避免覆盖 setVisible(false) 的关闭态
    if (options.visible !== undefined) visible = options.visible !== false
    const fillStates = s =>
      s?.object?.type === 'stope' ? statesByObject.get(`FL-${s.object_id}`) : null

    for (const [id, entry] of stopeEntities) {
      const state = statesByObject.get(id)
      const hidden =
        !state || (levelFilter != null && Math.round(state.object?.level_z ?? 0) !== levelFilter)
      if (hidden) {
        entry.ore.show = false
        entry.void.show = false
        entry.fill.show = false
        entry.state.ore.show = false
        entry.state.void.show = false
        entry.state.fill.show = false
        const m = modelStopes.get(id)
        if (m && m.tileset) m.tileset.show = false
        continue
      }
      applyStope(id, state, fillStates(state))
    }

    for (const [id, entry] of driftEntities) {
      const state = statesByObject.get(id)
      if (state && levelFilter != null && Math.round(state.object?.level_z ?? 0) !== levelFilter) {
        entry.tube.show = false
        entry.face.show = false
        entry.dashes.show = false
        const m = modelDrifts.get(id)
        if (m && m.ready) m.tileset.show = false
        continue
      }
      if (state) applyDrift(id, state)
      else {
        entry.tube.show = false
        entry.face.show = false
        entry.dashes.show = visible
        const m = modelDrifts.get(id)
        if (m && m.ready) m.tileset.show = false
      }
    }

    for (const [id] of supportPoints) {
      const state = statesByObject.get(id)
      if (state) applySupport(id, state, statesByObject)
    }
    viewer.scene.requestRender()
  }

  function setModelVisible(value) {
    if (baseTileset) baseTileset.show = Boolean(value)
  }

  function setLevelFilter(value) {
    levelFilter = value == null ? null : Number(value)
    lastApplied.clear()
  }

  function setModelTranslucent(value) {
    if (!baseTileset) return
    baseTileset.style = value
      ? new Cesium.Cesium3DTileStyle({ color: "color('#ffffff', 0.38)" })
      : undefined
  }

  function setVisible(value) {
    visible = Boolean(value)
    // 4D 打开时隐藏聚合模型中的真实采场网格（驱动实例接管）；关闭时恢复
    setAggComponentsHidden(visible)
    if (visible && lastUpdateArgs) {
      // 重开时恢复驱动实例显隐（时间静止时不会有新的 states 变化触发 update）
      update(lastUpdateArgs.states, lastUpdateArgs.objectsById, lastUpdateArgs.options)
    }
    if (!visible && viewer && !viewer.isDestroyed?.()) {
      for (const entry of stopeEntities.values()) {
        entry.ore.show = false
        entry.void.show = false
        entry.fill.show = false
        entry.label.show = false
      }
      for (const entry of driftEntities.values()) {
        entry.dashes.show = false
        entry.tube.show = false
        entry.face.show = false
      }
      for (const entry of supportPoints.values()) {
        for (const point of entry.points) point.show = false
      }
      for (const entry of modelStopes.values()) {
        if (entry.tileset) entry.tileset.show = false
      }
      for (const entry of modelDrifts.values()) {
        if (entry.tileset) entry.tileset.show = false
        // 重置分段缓存，保证重开后 style 白名单重新应用
        entry.shownCount = -1
      }
      // 清除应用去重：重开时（时间静止）重放的 update 需要重新走显隐逻辑
      lastApplied.clear()
    }
  }

  function flyToAll() {
    if (!viewer || viewer.isDestroyed?.() || stopeEntities.size === 0) return
    let minX = Infinity,
      maxX = -Infinity
    let minY = Infinity,
      maxY = -Infinity
    let minZ = Infinity,
      maxZ = -Infinity
    for (const entry of stopeEntities.values()) {
      const { center, length, width, height } = entry.geom
      minX = Math.min(minX, center[0] - length / 2)
      maxX = Math.max(maxX, center[0] + length / 2)
      minY = Math.min(minY, center[1] - width / 2)
      maxY = Math.max(maxY, center[1] + width / 2)
      minZ = Math.min(minZ, center[2] - height / 2)
      maxZ = Math.max(maxZ, center[2] + height / 2)
    }
    const center = [(minX + maxX) / 2, (minY + maxY) / 2, (minZ + maxZ) / 2]
    const radius = Math.max(80, Math.hypot(maxX - minX, maxY - minY, maxZ - minZ) / 2)
    viewer.camera.flyToBoundingSphere(
      new Cesium.BoundingSphere(mineToCartesian(center[0], center[1], center[2]), radius),
      {
        duration: 1.2,
        offset: new Cesium.HeadingPitchRange(
          Cesium.Math.toRadians(45),
          Cesium.Math.toRadians(-50),
          radius * 3.0
        )
      }
    )
  }

  function flyTo(objectId) {
    if (!viewer || viewer.isDestroyed?.()) return
    const stope = stopeEntities.get(objectId)
    if (stope) {
      const geom = stope.geom
      const radius = Math.hypot(geom.length / 2, geom.width / 2, geom.height / 2)
      viewer.camera.flyToBoundingSphere(
        new Cesium.BoundingSphere(
          mineToCartesian(geom.center[0], geom.center[1], geom.center[2]),
          radius
        ),
        {
          duration: 1.2,
          offset: new Cesium.HeadingPitchRange(
            0,
            Cesium.Math.toRadians(-50),
            Math.max(420, radius * 6)
          )
        }
      )
      return
    }
    const drift = driftEntities.get(objectId)
    if (drift) {
      const mid = drift.line[Math.floor(drift.line.length / 2)]
      viewer.camera.flyToBoundingSphere(
        new Cesium.BoundingSphere(mineToCartesian(mid[0], mid[1], mid[2]), 40),
        { duration: 1.0, offset: new Cesium.HeadingPitchRange(0, Cesium.Math.toRadians(-40), 220) }
      )
    }
  }

  function destroy() {
    if (viewer && !viewer.isDestroyed?.()) {
      for (const entry of stopeEntities.values()) {
        viewer.scene.primitives.remove(entry.ore)
        viewer.scene.primitives.remove(entry.void)
        viewer.scene.primitives.remove(entry.fill)
        viewer.entities.remove(entry.label)
      }
      for (const entry of driftEntities.values()) {
        viewer.entities.remove(entry.dashes)
        viewer.entities.remove(entry.tube)
        viewer.entities.remove(entry.face)
      }
      if (supportCollection) viewer.scene.primitives.remove(supportCollection)
    }
    disposeModelLayers()
    stopeEntities.clear()
    driftEntities.clear()
    supportPoints.clear()
    colorAttrs.clear()
    lastApplied.clear()
    if (baseTileset) {
      baseTileset.style = undefined
      baseTileset.show = true
    }
    baseTileset = null
    supportCollection = null
    viewer = null
  }

  return {
    init,
    update,
    setVisible,
    setModelVisible,
    setModelTranslucent,
    setLevelFilter,
    flyTo,
    flyToAll,
    stats: () => ({
      updateCount,
      stopeUpdates,
      visible,
      levelFilter,
      model: {
        stopesCreated: modelStopes.size,
        stopesLoaded: [...modelStopes.values()].filter(e => e.tileset).length,
        stopesShown: [...modelStopes.values()].filter(e => e.tileset && e.tileset.show).length,
        driftsCreated: modelDrifts.size,
        driftsLoaded: [...modelDrifts.values()].filter(e => e.tileset).length,
        driftsShown: [...modelDrifts.values()].filter(e => e.tileset && e.tileset.show).length,
        aggHidden: aggStyleApplied,
        driftSamples: [...modelDrifts.values()]
          .filter(e => e.tileset)
          .slice(0, 4)
          .map(e => ({
            id: e.cfg.tileset,
            show: e.tileset.show,
            shownCount: e.shownCount,
            hasStyle: Boolean(e.tileset.style),
            segs: Object.keys(e.cfg.segments || {}).length
          }))
      }
    }),
    debugObject: id => {
      const entry = stopeEntities.get(id)
      if (!entry) return null
      return {
        ore: { ...entry.state.ore },
        void: { ...entry.state.void },
        fill: { ...entry.state.fill }
      }
    },
    destroy
  }
}
