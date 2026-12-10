/**
 * extract-model-geometry.mjs —— 从平台真实 3D Tiles 资产提取工程几何
 *
 * 输入（public/3d/ashele/）：
 *   quankuang/tunnel/tiles/tn_*.b3dm    真实巷道中心线（LINES 线要素，测量数据转换）
 *   tunnel_solid/tiles/ts_tn_*.b3dm     巷道实体（分段 feature：tn_xxx#0..n）
 *   quankuang/stope/tiles/cc_*.b3dm     真实采场外边界网格（每采场一个 tile）
 *
 * 输出：
 *   backend-py/app/services/eng/model_assets.json
 *     tunnels[]       实体巷道：段映射（component/中心/链距比例）+ 对齐的中心线折线
 *     centerlines[]   中心线巷道：真实折线 polyline3（mine 系）
 *     stopes[]        真实采场：精确包围盒（mine 系）+ 矿房中心/尺寸
 *   public/3d/ashele/drive/stope/<cc_id>/tileset.json
 *                     每采场独立 tileset（供 clippingPlanes 裁剪生长）
 *
 * 坐标变换（已与 Cesium 渲染逐点核对，见 W2 文档第八节后记）：
 *   tunnel(线):   mine = tile.transform 平移 + 顶点原样（tile 旋转为 Y_UP_TO_Z_UP 补偿，
 *                 与 b3dm 内置 R_yup2zup 相互抵消）
 *   tunnel_solid: ECEF = root.transform × (x, z, -y)（Y_UP_TO_Z_UP 已融入 root 变换）
 *   stope(网格):  mine = tile.transform × (v)（同 tunnel，补偿抵消）
 *
 * 用法：node tools/extract-model-geometry.mjs [--drive]
 *   --drive 同时生成 per-stope mini tilesets（裁剪生长驱动用）
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const ASSET_ROOT = path.resolve(__dirname, '../public/3d/ashele')
const BACKEND_OUT = path.resolve(__dirname, '../../backend-py/app/services/eng/model_assets.json')
const DRIVE_ROOT = path.resolve(ASSET_ROOT, 'drive/stope')

// ── mine → ECEF（与 src/services/cesium/mineFrame.js 同一公式）──────────
const MINE_LON = 86.339444
const MINE_LAT = 48.290278
const MINE_H = 1000.0
const ANCHOR = [-764.027008, 1186.869202, 899.321899]

const rad = d => (d * Math.PI) / 180
const lon = rad(MINE_LON)
const lat = rad(MINE_LAT)
const A = 6378137
const E2 = 0.00669437999014
const N = A / Math.sqrt(1 - E2 * Math.sin(lat) ** 2)
const P0 = [
  (N + MINE_H) * Math.cos(lat) * Math.cos(lon),
  (N + MINE_H) * Math.cos(lat) * Math.sin(lon),
  (N * (1 - E2) + MINE_H) * Math.sin(lat)
]
const EAST = [-Math.sin(lon), Math.cos(lon), 0]
const NORTH = [-Math.sin(lat) * Math.cos(lon), -Math.sin(lat) * Math.sin(lon), Math.cos(lat)]
const UP = [Math.cos(lat) * Math.cos(lon), Math.cos(lat) * Math.sin(lon), Math.sin(lat)]
const T = [0, 1, 2].map(i => P0[i] - (EAST[i] * ANCHOR[0] + NORTH[i] * ANCHOR[1] + UP[i] * ANCHOR[2]))

const mineToEcef = p => [
  EAST[0] * p[0] + NORTH[0] * p[1] + UP[0] * p[2] + T[0],
  EAST[1] * p[0] + NORTH[1] * p[1] + UP[1] * p[2] + T[1],
  EAST[2] * p[0] + NORTH[2] * p[1] + UP[2] * p[2] + T[2]
]
const ecefToMine = e => {
  const d = [e[0] - T[0], e[1] - T[1], e[2] - T[2]]
  return [
    EAST[0] * d[0] + EAST[1] * d[1] + EAST[2] * d[2],
    NORTH[0] * d[0] + NORTH[1] * d[1] + NORTH[2] * d[2],
    UP[0] * d[0] + UP[1] * d[1] + UP[2] * d[2]
  ]
}

// ── b3dm / glTF 解析 ────────────────────────────────────────────────
function parseB3dm(file) {
  const buf = fs.readFileSync(file)
  const ftJ = buf.readUInt32LE(12)
  const ftB = buf.readUInt32LE(16)
  const btJ = buf.readUInt32LE(20)
  const btB = buf.readUInt32LE(24)
  const glbOff = 28 + ftJ + ftB + btJ + btB
  const jsonLen = buf.readUInt32LE(glbOff + 12)
  const json = JSON.parse(buf.toString('utf8', glbOff + 20, glbOff + 20 + jsonLen))
  let binOff = Math.ceil((glbOff + 20 + jsonLen) / 4) * 4 + 8
  return { json, binOff, buf }
}

function readAccessor(g, index) {
  const acc = g.json.accessors[index]
  const bv = g.json.bufferViews[acc.bufferView]
  const ncomp = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4 }[acc.type]
  const ct = {
    5126: ['readFloatLE', 4],
    5123: ['readUInt16LE', 2],
    5125: ['readUInt32LE', 4],
    5121: ['readUInt8', 1]
  }[acc.componentType]
  const out = []
  for (let i = 0; i < acc.count; i++) {
    const base = g.binOff + bv.byteOffset + (acc.byteOffset || 0) + i * ct[1] * ncomp
    const v = []
    for (let c = 0; c < ncomp; c++) v.push(g.buf[ct[0]](base + c * ct[1]))
    out.push(ncomp === 1 ? v[0] : v)
  }
  return out
}

/** tile.transform 完整 4×4（列主序）作用于 mine 系顶点（旋转已抵消内置 R，此处只剩平移生效） */
function tileToLocal(child) {
  const tf = child.transform || [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1]
  return v => [
    tf[0] * v[0] + tf[4] * v[1] + tf[8] * v[2] + tf[12],
    tf[1] * v[0] + tf[5] * v[1] + tf[9] * v[2] + tf[13],
    tf[2] * v[0] + tf[6] * v[1] + tf[10] * v[2] + tf[14]
  ]
}

/** tunnel_solid root.transform：ECEF = rt × (x, z, -y) */
function rootSolidToEcef(root) {
  const rt = root.transform || [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1]
  return v => [
    rt[0] * v[0] + rt[4] * v[2] + rt[8] * -v[1] + rt[12],
    rt[1] * v[0] + rt[5] * v[2] + rt[9] * -v[1] + rt[13],
    rt[2] * v[0] + rt[6] * v[2] + rt[10] * -v[1] + rt[14]
  ]
}

const bboxOf = pts => {
  const xs = pts.map(p => p[0]).sort((a, b) => a - b)
  const ys = pts.map(p => p[1]).sort((a, b) => a - b)
  const zs = pts.map(p => p[2]).sort((a, b) => a - b)
  return {
    min: [xs[0], ys[0], zs[0]],
    max: [xs[xs.length - 1], ys[ys.length - 1], zs[zs.length - 1]]
  }
}
const round3 = v => Math.round(v * 1000) / 1000

// ── 1) 中心线巷道（tn_*：LINES 顶点 → 折线）──────────────────────────
function extractCenterlines() {
  const tileset = JSON.parse(fs.readFileSync(path.join(ASSET_ROOT, 'quankuang/tunnel/tileset.json'), 'utf8'))
  const result = []
  for (const child of tileset.root.children || []) {
    const uri = child.content?.uri || ''
    if (!uri.endsWith('.b3dm')) continue
    const id = path.basename(uri, '.b3dm')
    const g = parseB3dm(path.join(ASSET_ROOT, 'quankuang/tunnel', uri))
    const prim = g.json.meshes?.[0]?.primitives?.[0]
    if (!prim) continue
    const pos = readAccessor(g, prim.attributes.POSITION)
    const idx = prim.indices != null ? readAccessor(g, prim.indices) : null
    const toMine = tileToLocal(child)
    const minePts = pos.map(toMine)
    // LINES：索引对（或顺序顶点对）→ 线段端点集
    let edges = []
    if (idx && prim.mode === 1) {
      for (let i = 0; i + 1 < idx.length; i += 2) edges.push([idx[i], idx[i + 1]])
    } else {
      for (let i = 0; i + 1 < pos.length; i += 2) edges.push([i, i + 1])
    }
    // 顶点去重（0.01m 阈值）
    const keyOf = p => `${Math.round(p[0] * 100)},${Math.round(p[1] * 100)},${Math.round(p[2] * 100)}`
    const uniq = new Map()
    for (const p of minePts) {
      const k = keyOf(p)
      if (!uniq.has(k)) uniq.set(k, p)
    }
    const pts = [...uniq.values()]
    const indexOf = new Map(pts.map((p, i) => [keyOf(p), i]))
    const adj = pts.map(() => [])
    for (const [a, b] of edges) {
      const pa = minePts[a], pb = minePts[b]
      const ia = indexOf.get(keyOf(pa)), ib = indexOf.get(keyOf(pb))
      if (ia == null || ib == null || ia === ib) continue
      adj[ia].push(ib)
      adj[ib].push(ia)
    }
    // 最长链（从度数 1 端点出发 BFS 两次取直径路径）
    const walk = start => {
      const prev = pts.map(() => -1)
      const seen = pts.map(() => false)
      const order = [start]
      seen[start] = true
      let far = start
      for (let qi = 0; qi < order.length; qi++) {
        const u = order[qi]
        for (const w of adj[u]) {
          if (seen[w]) continue
          seen[w] = true
          prev[w] = u
          order.push(w)
          far = w
        }
      }
      const chain = []
      for (let u = far; u !== -1; u = prev[u]) chain.push(u)
      chain.reverse()
      return { chain, length: chain.length }
    }
    let endpoints = []
    adj.forEach((list, i) => { if (list.length === 1) endpoints.push(i) })
    if (endpoints.length < 2) endpoints = pts.map((_, i) => i)
    const first = walk(endpoints[0])
    const second = walk(first.chain[first.chain.length - 1])
    const chain = second.chain
    const polyline = chain.map(i => pts[i].map(round3))
    let length = 0
    for (let i = 1; i < polyline.length; i++) {
      length += Math.hypot(
        polyline[i][0] - polyline[i - 1][0],
        polyline[i][1] - polyline[i - 1][1],
        polyline[i][2] - polyline[i - 1][2]
      )
    }
    const bbox = bboxOf(polyline)
    const zMid = (bbox.min[2] + bbox.max[2]) / 2
    result.push({
      id,
      layer: 'tunnel',
      polyline3: polyline,
      length_m: round3(length),
      vertex_count: pos.length,
      chain_count: chain.length,
      level_z: round3(Math.round(zMid / 10) * 10),
      bbox
    })
  }
  return result
}

// ── 2) 实体巷道（ts_tn_*：feature 分段 → 段中心/链距）──────────────────
function extractSolidTunnels(centerlines) {
  const tileset = JSON.parse(fs.readFileSync(path.join(ASSET_ROOT, 'tunnel_solid/tileset.json'), 'utf8'))
  const toEcef = rootSolidToEcef(tileset.root)
  const result = []
  for (const child of tileset.root.children || []) {
    const uri = child.content?.uri || ''
    const tileId = path.basename(uri, '.b3dm')
    if (!tileId.startsWith('ts_tn_')) continue
    const id = tileId
    const g = parseB3dm(path.join(ASSET_ROOT, 'tunnel_solid', uri))
    const prim = g.json.meshes?.[0]?.primitives?.[0]
    if (!prim) continue
    const pos = readAccessor(g, prim.attributes.POSITION)
    const fidAttr = prim.attributes._FEATURE_ID ?? prim.attributes._FEATURE_ID_0
    if (fidAttr == null) continue
    const fids = readAccessor(g, fidAttr)
    const groups = new Map()
    fids.forEach((f, i) => {
      if (!groups.has(f)) groups.set(f, [])
      groups.get(f).push(pos[i])
    })
    const components = []
    for (const [fid, pts] of [...groups.entries()].sort((a, b) => a[0] - b[0])) {
      const c = [0, 1, 2].map(k => pts.reduce((u, v) => u + v[k], 0) / pts.length)
      const mineC = ecefToMine(toEcef(c))
      const bbox = bboxOf(pts.map(v => ecefToMine(toEcef(v))))
      components.push({
        component: `${id}#${fid}`,
        center: mineC.map(round3),
        bbox: { min: bbox.min.map(round3), max: bbox.max.map(round3) }
      })
    }
    // 链距：按最近 tn_* 中心线的折线投影距离（未匹配时用段序均匀近似）
    let polyline = null
    let lengthM = 0
    let matchId = null
    const center0 = components[0].center
    const centerN = components[components.length - 1].center
    let best = Infinity
    for (const cl of centerlines) {
      if (!cl.polyline3 || cl.polyline3.length < 2) continue
      const d = p =>
        Math.min(...cl.polyline3.map(q => Math.hypot(q[0] - p[0], q[1] - p[1], q[2] - p[2])))
      const score = d(center0) + d(centerN)
      if (score < best) { best = score; polyline = cl.polyline3; lengthM = cl.length_m; matchId = cl.id }
    }
    if (best > 150) { polyline = null; matchId = null } // 对不上则退化为段中心序列
    if (!polyline) {
      // 段中心序列作为拟合中线（真实网格派生）
      polyline = components.map(c => c.center)
      let acc = 0
      for (let i = 1; i < polyline.length; i++) {
        acc += Math.hypot(
          polyline[i][0] - polyline[i - 1][0],
          polyline[i][1] - polyline[i - 1][1],
          polyline[i][2] - polyline[i - 1][2]
        )
      }
      lengthM = acc
    }
    // 每段链距：段中心在折线上的投影累计长度
    let chainTotal = 0
    if (polyline) {
      const proj = p => {
        let bestD = Infinity, bestS = 0, acc = 0
        for (let i = 1; i < polyline.length; i++) {
          const a = polyline[i - 1], b = polyline[i]
          const ab = [b[0]-a[0], b[1]-a[1], b[2]-a[2]]
          const ap = [p[0]-a[0], p[1]-a[1], p[2]-a[2]]
          const len2 = ab[0]*ab[0] + ab[1]*ab[1] + ab[2]*ab[2]
          let t = len2 > 0 ? (ab[0]*ap[0] + ab[1]*ap[1] + ab[2]*ap[2]) / len2 : 0
          t = Math.max(0, Math.min(1, t))
          const foot = [a[0]+ab[0]*t, a[1]+ab[1]*t, a[2]+ab[2]*t]
          const d = Math.hypot(p[0]-foot[0], p[1]-foot[1], p[2]-foot[2])
          const s = acc + Math.hypot(ab[0], ab[1], ab[2]) * t
          if (d < bestD) { bestD = d; bestS = s }
          acc += Math.hypot(ab[0], ab[1], ab[2])
        }
        return bestS
      }
      chainTotal = lengthM
      for (const comp of components) {
        comp.chainage = +proj(comp.center).toFixed(1)
        comp.chainage_ratio = lengthM > 0 ? +(comp.chainage / lengthM).toFixed(4) : 0
      }
    } else {
      const n = components.length
      components.forEach((comp, i) => {
        comp.chainage_ratio = n > 1 ? +(i / (n - 1)).toFixed(4) : 1
        comp.chainage = +((comp.chainage_ratio) * (lengthM || 0)).toFixed(1)
      })
    }
    // 段中心链距重算（polyline 确定后统一投影，保证单调）
    {
      const proj = p => {
        let bestD = Infinity, bestS = 0, acc = 0
        for (let i = 1; i < polyline.length; i++) {
          const a = polyline[i - 1], b = polyline[i]
          const ab = [b[0]-a[0], b[1]-a[1], b[2]-a[2]]
          const ap = [p[0]-a[0], p[1]-a[1], p[2]-a[2]]
          const len2 = ab[0]*ab[0] + ab[1]*ab[1] + ab[2]*ab[2]
          let t = len2 > 0 ? (ab[0]*ap[0] + ab[1]*ap[1] + ab[2]*ap[2]) / len2 : 0
          t = Math.max(0, Math.min(1, t))
          const foot = [a[0]+ab[0]*t, a[1]+ab[1]*t, a[2]+ab[2]*t]
          const d = Math.hypot(p[0]-foot[0], p[1]-foot[1], p[2]-foot[2])
          const s = acc + Math.hypot(ab[0], ab[1], ab[2]) * t
          if (d < bestD) { bestD = d; bestS = s }
          acc += Math.hypot(ab[0], ab[1], ab[2])
        }
        return bestS
      }
      let prev = -1
      for (const comp of components) {
        comp.chainage = +proj(comp.center).toFixed(1)
        // 链距单调化（折线往返段钳制）
        if (comp.chainage < prev) comp.chainage = prev
        prev = comp.chainage
        comp.chainage_ratio = lengthM > 0 ? +(comp.chainage / lengthM).toFixed(4) : 0
      }
    }
    const allPts = components.flatMap(c => c.center)
    const bbox = bboxOf(allPts)
    components.sort((a, b) => a.chainage - b.chainage)
    result.push({
      id,
      layer: 'tunnel_solid',
      match_centerline: matchId,
      segments: components,
      segment_count: components.length,
      length_m: round3(chainTotal || lengthM),
      polyline3: polyline,
      bbox: { min: bbox.min.map(round3), max: bbox.max.map(round3) }
    })
  }
  return result
}

// ── 3) 真实采场（cc_*：网格包围盒）──────────────────────────────────
function extractStopes() {
  const tileset = JSON.parse(fs.readFileSync(path.join(ASSET_ROOT, 'quankuang/stope/tileset.json'), 'utf8'))
  const result = []
  for (const child of tileset.root.children || []) {
    const uri = child.content?.uri || ''
    const tileId = path.basename(uri, '.b3dm')
    if (!tileId.startsWith('cc_')) continue
    const id = tileId
    const g = parseB3dm(path.join(ASSET_ROOT, 'quankuang/stope', uri))
    const prim = g.json.meshes?.[0]?.primitives?.[0]
    const toMine = tileToLocal(child)
    let bbox
    if (prim) {
      const pos = readAccessor(g, prim.attributes.POSITION)
      bbox = bboxOf(pos.map(toMine))
    } else {
      const box = child.boundingVolume?.box || [0,0,0, 1,0,0, 0,1,0, 0,0,1]
      const hx = Math.abs(box[3]) + Math.abs(box[6]) + Math.abs(box[9])
      const hy = Math.abs(box[4]) + Math.abs(box[7]) + Math.abs(box[10])
      const hz = Math.abs(box[5]) + Math.abs(box[8]) + Math.abs(box[11])
      const c = toMine([0, 0, 0])
      bbox = { min: [c[0]-hx, c[1]-hy, c[2]-hz], max: [c[0]+hx, c[1]+hy, c[2]+hz] }
    }
    const center = [(bbox.min[0]+bbox.max[0])/2, (bbox.min[1]+bbox.max[1])/2, (bbox.min[2]+bbox.max[2])/2]
    result.push({
      id,
      layer: 'stope',
      tile: uri,
      center: center.map(round3),
      size: [
        round3(bbox.max[0]-bbox.min[0]),
        round3(bbox.max[1]-bbox.min[1]),
        round3(bbox.max[2]-bbox.min[2])
      ],
      floor_z: round3(bbox.min[2]),
      bbox: { min: bbox.min.map(round3), max: bbox.max.map(round3) }
    })
  }
  return result.sort((a, b) => b.center[2] - a.center[2] || a.id.localeCompare(b.id))
}

// ── 4) mini tilesets（裁剪生长 / 分段掘进驱动）──────────────────────
function buildDriveTilesets(stopes, tunnels) {
  const agg = JSON.parse(fs.readFileSync(path.join(ASSET_ROOT, 'tileset.json'), 'utf8'))
  const rootTf = agg.root.transform || [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1]
  const stopeTs = JSON.parse(fs.readFileSync(path.join(ASSET_ROOT, 'quankuang/stope/tileset.json'), 'utf8'))
  try { fs.rmSync(DRIVE_ROOT, { recursive: true, force: true }) } catch { /* 已存在则覆盖 */ }
  for (const s of stopes) {
    const child = (stopeTs.root.children || []).find(c => (c.content?.uri || '').includes(`${s.id}.b3dm`))
    if (!child) continue
    const dir = path.join(DRIVE_ROOT, s.id)
    fs.mkdirSync(dir, { recursive: true })
    const mini = {
      asset: { version: '1.0' },
      root: {
        transform: rootTf, // mine → ECEF（与聚合一致）
        children: [
          {
            transform: child.transform || undefined,
            boundingVolume: child.boundingVolume,
            geometricError: 0,
            content: { uri: `../../../quankuang/stope/tiles/${s.id}.b3dm` }
          }
        ],
        boundingVolume: child.boundingVolume,
        geometricError: 500
      }
    }
    fs.writeFileSync(path.join(dir, 'tileset.json'), JSON.stringify(mini))
  }
  // 巷道实体：每条一个 mini tileset（style 分段显隐驱动掘进）
  const solidTs = JSON.parse(fs.readFileSync(path.join(ASSET_ROOT, 'tunnel_solid/tileset.json'), 'utf8'))
  const driftRoot = path.resolve(ASSET_ROOT, 'drive/drift')
  for (const t of tunnels) {
    const child = (solidTs.root.children || []).find(c => (c.content?.uri || '').includes(`${t.id}.b3dm`))
    if (!child) continue
    const dir = path.join(driftRoot, t.id)
    fs.mkdirSync(dir, { recursive: true })
    const mini = {
      asset: { version: '1.0' },
      root: {
        transform: solidTs.root.transform || rootTf,
        children: [
          {
            boundingVolume: child.boundingVolume,
            geometricError: 0,
            content: { uri: `../../../tunnel_solid/tiles/${t.id}.b3dm` }
          }
        ],
        boundingVolume: child.boundingVolume,
        geometricError: 800
      }
    }
    fs.writeFileSync(path.join(dir, 'tileset.json'), JSON.stringify(mini))
  }
  return stopes.length + tunnels.length
}

// ── main ───────────────────────────────────────────────────────────
const centerlines = extractCenterlines()
const tunnels = extractSolidTunnels(centerlines)
const stopes = extractStopes()
const driveCount = process.argv.includes('--drive') ? buildDriveTilesets(stopes, tunnels) : 0

const out = {
  _note: '由 tools/extract-model-geometry.mjs 从真实 3D Tiles 资产提取；坐标为 mine 系（与 mineFrame/mineToCartesian 同基准）',
  anchor: ANCHOR,
  tunnels,
  centerlines,
  stopes
}
fs.writeFileSync(BACKEND_OUT, JSON.stringify(out, null, 1))

console.log('centerlines:', centerlines.length, '（tn_* 中心线）')
console.log('tunnels:', tunnels.length, '（ts_tn_* 实体，段总数', tunnels.reduce((u, t) => u + t.segment_count, 0), '）')
console.log('stopes:', stopes.length, '（cc_* 采场网格）')
console.log('drive tilesets:', driveCount)
console.log('→', BACKEND_OUT)
// 质量抽样
const sample = centerlines[0]
if (sample) console.log('样例 centerline:', sample.id, 'len', sample.length_m, 'z', sample.level_z, 'chain', sample.chain_count, '/', sample.vertex_count)
