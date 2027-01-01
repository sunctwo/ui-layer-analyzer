// ─────────────────────────────────────────────────────────────
// 图片层级引擎 · engine.js
// 输入：层级描述文本（DSL）   输出：三维场景 + 原图对照
//
// 描述语法：
//   缩进 2 空格 = 层级
//   带扩展名的词 = 图片路径
//   键=值 = 该图的信息
//   # 开头 = 注释
// ─────────────────────────────────────────────────────────────
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const CFG = { W: 3, GAP: 6, SX: 3.35, LABEL: 0.42 };
const asset = (p) => globalThis.__ASSETS?.[p] ?? p;   // 单文件版把图片内联成 data URI
const $ = (s) => document.querySelector(s);

/* ---------- 1. 解析 ---------- */
export function parse(txt) {
  const rows = [];
  txt.split('\n').forEach((ln, no) => {
    if (!ln.trim() || ln.trim().startsWith('#')) return;
    const d = ln.match(/^ */)[0].length / 2;
    const t = ln.trim().split(/\s+/);
    const n = { no, d, name: t[0], img: null, info: {} };
    for (const w of t.slice(1)) {
      const m = w.match(/^(\S+?)=(.*)$/);
      if (m) n.info[m[1]] = m[2];
      else if (/\.(jpe?g|png|webp|gif|avif)$/i.test(w)) n.img = w;
      else n.name += ' ' + w;
    }
    rows.push(n);
  });
  rows.forEach((r, k) => {                       // 父节点 = 上方最近的更浅一行
    r.parent = rows.slice(0, k).reverse().find((x) => x.d < r.d) || null;
    r.kids = [];
  });
  rows.forEach((r) => r.parent && r.parent.kids.push(r));
  return rows;
}

/* ---------- 2. 文字精灵 ---------- */
function label(text, color = '#e6edf3') {
  const c = document.createElement('canvas'), g = c.getContext('2d');
  g.font = '30px sans-serif';
  c.width = Math.ceil(g.measureText(text).width) + 20;
  c.height = 46;
  g.font = '30px sans-serif'; g.fillStyle = color; g.textBaseline = 'middle';
  g.fillText(text, 10, 24);
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(c), depthWrite: false }));
  s.scale.set((c.width / 46) * CFG.LABEL, CFG.LABEL, 1);
  return s;
}

/* ---------- 3. 引擎 ---------- */
export function createEngine(canvas, host) {
  const S = new THREE.Scene();
  const R = new THREE.WebGLRenderer({ canvas, antialias: true });
  const C = new THREE.PerspectiveCamera(45, 1, 0.1, 999);
  const ctl = new OrbitControls(C, canvas);
  S.background = new THREE.Color(0x0d1117);

  let nodes = [];
  const root = new THREE.Group();
  S.add(root);
  const loader = new THREE.TextureLoader();
  let hover = null;
  let onHover = () => {};

  function build(rows) {
    root.clear();
    nodes = [];
    if (!rows.length) return;

    // 同层计数 → 横向展开
    const cnt = {}, idx = {};
    rows.forEach((r) => (cnt[r.d] = (cnt[r.d] || 0) + 1));

    rows.forEach((r) => {
      const i = (idx[r.d] = (idx[r.d] ?? -1) + 1);
      const w = CFG.W, h = CFG.W;
      const mat = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide, transparent: true });
      const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), mat);
      m.position.set((i - (cnt[r.d] - 1) / 2) * CFG.SX, 0, -r.d * CFG.GAP);   // 层级→Z，同层→X

      // 缺图时给红色占位，避免静默失败
      if (r.img) {
        loader.load(asset(r.img), (t) => { t.colorSpace = THREE.SRGBColorSpace; mat.map = t; mat.needsUpdate = true; },
          undefined, () => { mat.color.set(0x7a1f1f); });
      } else mat.color.set(0x30363d);

      const edge = new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry),
        new THREE.LineBasicMaterial({ color: 0x484f58 }));
      m.add(edge);

      const txt = [r.name, ...Object.entries(r.info).map(([k, v]) => `${k}:${v}`)].join('  ');
      const lab = label(txt);
      lab.position.set(0, -h / 2 - 0.35, 0.01);
      m.add(lab);

      m.userData = { row: r, edge, mat, lab };
      root.add(m);
      nodes.push(m);
    });

    // 父子连线
    rows.forEach((r) => {
      if (!r.parent) return;
      const a = nodes[rows.indexOf(r.parent)].position, b = nodes[rows.indexOf(r)].position;
      root.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints([a, b]),
        new THREE.LineBasicMaterial({ color: 0x6e7681 })));
    });

    // 每层一个标记
    const depths = [...new Set(rows.map((r) => r.d))].sort((a, b) => a - b);
    depths.forEach((d) => {
      const tag = label(`第 ${d + 1} 层`, '#8b949e');
      const half = ((cnt[d] - 1) / 2) * CFG.SX + CFG.W / 2 + 1.4;
      tag.position.set(-half, 0, -d * CFG.GAP);
      root.add(tag);
    });

    fit(rows);
  }

  function fit(rows) {
    const maxD = Math.max(...rows.map((r) => r.d));
    const widest = Math.max(...[...new Set(rows.map((r) => r.d))].map((d) => rows.filter((r) => r.d === d).length));
    const w = widest * CFG.SX + 1, dep = maxD * CFG.GAP;
    const tanH = Math.tan(THREE.MathUtils.degToRad(C.fov / 2));
    const dist = Math.max(w / (2 * tanH * C.aspect), (dep + CFG.W + 2) / (2 * tanH)) * 1.04;
    ctl.target.set(0, -0.3, -dep / 2);
    C.position.set(dist * 0.2, dist * 0.2, -dep / 2 + dist * 0.96);
    ctl.update();
  }

  function setHover(node) {
    if (hover === node) return;
    if (hover) { hover.userData.edge.material.color.set(0x484f58); hover.scale.setScalar(1); }
    hover = node;
    if (node) { node.userData.edge.material.color.set(0xffd33d); node.scale.setScalar(1.08); }
    onHover(node ? node.userData.row : null);
  }

  // 拾取
  const ray = new THREE.Raycaster(), ptr = new THREE.Vector2();
  canvas.addEventListener('pointermove', (e) => {
    const b = canvas.getBoundingClientRect();
    ptr.set(((e.clientX - b.left) / b.width) * 2 - 1, -((e.clientY - b.top) / b.height) * 2 + 1);
    ray.setFromCamera(ptr, C);
    const hit = ray.intersectObjects(nodes, false)[0];
    setHover(hit ? hit.object : null);
    canvas.style.cursor = hit ? 'pointer' : 'grab';
  });
  canvas.addEventListener('pointerleave', () => setHover(null));

  function resize() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    R.setSize(w, h, false);
    C.aspect = w / h;
    C.updateProjectionMatrix();
  }
  new ResizeObserver(resize).observe(canvas);
  resize();
  R.setAnimationLoop(() => R.render(S, C));

  return {
    load: build,
    fit: (rows) => rows && rows.length && fit(rows),
    nodes: () => nodes,
    highlight: (row) => setHover(row ? nodes[rows2nodes(row)] : null),
    onHover: (fn) => (onHover = fn)
  };
  function rows2nodes(row) { return nodes.findIndex((n) => n.userData.row === row); }
}

/* ---------- 4. 原图对照条 ---------- */
export function buildFlat(rows, host) {
  host.innerHTML = '';
  rows.filter((r) => r.img).forEach((r) => {
    const el = document.createElement('figure');
    el.dataset.no = r.no;
    el.innerHTML = `<img src="${asset(r.img)}" loading="lazy"><figcaption>${r.name}</figcaption>`;
    host.appendChild(el);
  });
}
