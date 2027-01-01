import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

/* =========================================================
   图片层级可视化 · three.js 演示
   三种 3D 语义：stack（按层分面）/ tree（平面层级树）/ nest（下钻嵌套）
   外加一个 CSS 3D 对照模式，用来判断是否真的需要 WebGL
   ========================================================= */

const PALETTE = ['#4f7cff', '#22b8a6', '#f2a03d', '#e0567f', '#8b6cf6', '#3fb950', '#d29922'];
const CARD_W = 2.6;
const LS_KEY = 'img-hierarchy-demo-v1';

/* ---------- 画布 ---------- */
const canvas = document.getElementById('gl');
let webglOK = true;
let renderer = null;
try {
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false });
} catch (err) {
  webglOK = false;
  console.warn('WebGL 不可用，降级为 CSS 3D 模式', err);
}
if (renderer) {
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
}
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0d1117);
const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 2000);
camera.position.set(18, 12, 30);
const controls = new OrbitControls(camera, canvas);
controls.enableDamping = true;
controls.dampingFactor = 0.08;

const root = new THREE.Group();
scene.add(root);
const linkGroup = new THREE.Group();
scene.add(linkGroup);
const plateGroup = new THREE.Group();
scene.add(plateGroup);

/* ---------- 状态 ---------- */
let tree = null;
let nodeList = [];
let linkList = [];
let plateList = [];
let mode = 'stack';
let selectedId = null;
let focusId = null;
let uid = 0;

const params = { gap: 5, spread: 1, curve: 0.55, linkAlpha: 0.7 };

/* ---------- 占位图 ---------- */
function makePlaceholder(name, depth, isLeaf, childCount) {
  const c = document.createElement('canvas');
  c.width = 640;
  c.height = 400;
  const g = c.getContext('2d');
  const base = PALETTE[depth % PALETTE.length];
  const grad = g.createLinearGradient(0, 0, 640, 400);
  grad.addColorStop(0, base);
  grad.addColorStop(1, shade(base, -0.45));
  g.fillStyle = grad;
  g.fillRect(0, 0, 640, 400);

  // 装饰网格，模拟"图片内容"
  g.globalAlpha = 0.16;
  g.strokeStyle = '#ffffff';
  g.lineWidth = 2;
  for (let i = 1; i < 8; i++) {
    g.beginPath(); g.moveTo(i * 80, 0); g.lineTo(i * 80, 400); g.stroke();
  }
  for (let i = 1; i < 5; i++) {
    g.beginPath(); g.moveTo(0, i * 80); g.lineTo(640, i * 80); g.stroke();
  }
  g.globalAlpha = 1;

  g.fillStyle = 'rgba(0,0,0,0.28)';
  g.fillRect(0, 300, 640, 100);
  g.fillStyle = '#fff';
  g.font = '600 46px -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif';
  g.textBaseline = 'middle';
  g.fillText(name, 28, 352);

  g.font = '600 26px -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif';
  g.fillStyle = 'rgba(255,255,255,0.9)';
  g.fillText(isLeaf ? `L${depth + 1} · 图片` : `L${depth + 1} · 含 ${childCount} 项`, 28, 44);

  g.strokeStyle = 'rgba(255,255,255,0.55)';
  g.lineWidth = 6;
  g.strokeRect(3, 3, 634, 394);
  return c;
}

function shade(hex, amt) {
  const n = parseInt(hex.slice(1), 16);
  let r = (n >> 16) & 255, gg = (n >> 8) & 255, b = n & 255;
  const f = (v) => Math.max(0, Math.min(255, Math.round(v + 255 * amt)));
  return `rgb(${f(r)},${f(gg)},${f(b)})`;
}

/* ---------- 文本 sprite ---------- */
function makeLabel(text, color = '#e6edf3') {
  const c = document.createElement('canvas');
  const g = c.getContext('2d');
  const font = '600 40px -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif';
  g.font = font;
  const w = Math.ceil(g.measureText(text).width) + 36;
  c.width = w;
  c.height = 64;
  g.font = font;
  g.fillStyle = 'rgba(13,17,23,0.72)';
  roundRect(g, 0, 0, w, 64, 14);
  g.fill();
  g.fillStyle = color;
  g.textBaseline = 'middle';
  g.fillText(text, 18, 34);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false });
  const sp = new THREE.Sprite(mat);
  sp.scale.set((w / 64) * 0.42, 0.42, 1);
  return sp;
}

function roundRect(g, x, y, w, h, r) {
  g.beginPath();
  g.moveTo(x + r, y);
  g.arcTo(x + w, y, x + w, y + h, r);
  g.arcTo(x + w, y + h, x, y + h, r);
  g.arcTo(x, y + h, x, y, r);
  g.arcTo(x, y, x + w, y, r);
  g.closePath();
}

/* ---------- 数据 ---------- */
function makeNode(name, children = [], image = null) {
  return { id: 'n' + uid++, name, children, image };
}

function sampleTree() {
  return makeNode('全部图片', [
    makeNode('产品主图', [
      makeNode('正面'), makeNode('侧面'), makeNode('细节特写')
    ]),
    makeNode('场景图', [makeNode('室内'), makeNode('户外')]),
    makeNode('素材库', [makeNode('纹理'), makeNode('图标'), makeNode('字体样张')])
  ]);
}

/* ---------- 场景对象构建 ---------- */
function disposeScene() {
  for (const n of nodeList) {
    n.cardMat.map?.dispose();
    n.cardMat.dispose();
    n.edgeMat.dispose();
    n.label.material.map?.dispose();
    n.label.material.dispose();
    n.group.removeFromParent();
  }
  for (const l of linkList) {
    l.geo.dispose();
    l.mat.dispose();
    l.line.removeFromParent();
  }
  for (const p of plateList) {
    p.mat.dispose();
    p.mesh.removeFromParent();
    p.tag.material.map?.dispose();
    p.tag.material.dispose();
    p.tag.removeFromParent();
  }
  nodeList = [];
  linkList = [];
  plateList = [];
}

function buildScene(data) {
  disposeScene();
  uid = 0;
  tree = data;
  // 深度 & 扁平化
  const flat = [];
  const walk = (n, depth, parent) => {
    n.depth = depth;
    n.parent = parent;
    n.id = n.id || 'n' + uid++;
    flat.push(n);
    n.children.forEach((c) => walk(c, depth + 1, n));
  };
  walk(tree, 0, null);
  nodeList = flat;

  let maxAspect = 0;
  for (const n of nodeList) {
    const isLeaf = n.children.length === 0;
    const img = n.image || makePlaceholder(n.name, n.depth, isLeaf, n.children.length);
    n.aspect = img.width / img.height;
    maxAspect = Math.max(maxAspect, n.aspect);
    const w = CARD_W;
    const h = CARD_W / n.aspect;

    const tex = new THREE.CanvasTexture(img);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = 4;
    const cardMat = new THREE.MeshBasicMaterial({
      map: tex, transparent: true, side: THREE.DoubleSide, depthWrite: false
    });
    const card = new THREE.Mesh(new THREE.PlaneGeometry(w, h), cardMat);
    const edgeMat = new THREE.LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.5 });
    const edge = new THREE.LineSegments(new THREE.EdgesGeometry(card.geometry), edgeMat);

    const label = makeLabel(n.name);
    label.position.set(0, -h / 2 - 0.34, 0.01);

    const group = new THREE.Group();
    group.add(card, edge, label);
    group.userData.node = n;
    root.add(group);

    Object.assign(n, {
      group, card, cardMat, edgeMat, label,
      w, h,
      targetPos: new THREE.Vector3(),
      targetScale: 1,
      targetOpacity: 1,
      targetLabel: 1
    });
    if (!n.src) n.src = null;
  }

  // 连线
  for (const n of nodeList) {
    if (!n.parent) continue;
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(21 * 3), 3));
    const mat = new THREE.LineBasicMaterial({ color: 0x8b949e, transparent: true, opacity: 0 });
    const line = new THREE.Line(geo, mat);
    line.frustumCulled = false;
    linkGroup.add(line);
    linkList.push({ from: n.parent, to: n, geo, mat, line, alpha: 0, targetAlpha: 0 });
  }

  // 层板（stack 模式）
  const depths = [...new Set(nodeList.map((n) => n.depth))];
  for (const d of depths) {
    const mat = new THREE.MeshBasicMaterial({
      color: PALETTE[d % PALETTE.length], transparent: true, opacity: 0, side: THREE.DoubleSide, depthWrite: false
    });
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), mat);
    const tag = makeLabel(`第 ${d + 1} 层`, '#ffffff');
    tag.material.opacity = 0;
    plateGroup.add(mesh, tag);
    plateList.push({ depth: d, mesh, mat, tag, alpha: 0, targetAlpha: 0, target: new THREE.Vector3(), w: 1, h: 1, tw: 1, th: 1 });
  }

  focusId = tree.id;
  selectedId = null;
  applyMode();
  fitCamera();
  renderInfo();
  renderBreadcrumb();
}

/* ---------- 布局 ---------- */
function layoutTree(n, x0, spread) {
  // 简易 tidy tree：叶子等距，父节点取子节点中点
  let cursor = 0;
  const assign = (node, depth) => {
    if (!node.children.length) {
      node._tx = cursor++;
    } else {
      node.children.forEach((c) => assign(c, depth + 1));
      node._tx = (node.children[0]._tx + node.children[node.children.length - 1]._tx) / 2;
    }
  };
  assign(n, 0);
  const maxLeaf = Math.max(1, cursor - 1);
  for (const node of nodeList) {
    node._lx = (node._tx - maxLeaf / 2) * (CARD_W + 0.9) * spread;
    node._ly = -node.depth * 4.2 * spread;
  }
}

function applyMode() {
  const spread = params.spread;
  layoutTree(tree, 0, spread);

  if (mode === 'stack') {
    for (const n of nodeList) {
      n.targetPos.set(n._lx, 0, -n.depth * params.gap);
      n.targetScale = 1;
      n.targetOpacity = 1;
      n.targetLabel = 1;
    }
    for (const l of linkList) l.targetAlpha = params.linkAlpha;
    for (const p of plateList) p.targetAlpha = 0.09;
  } else if (mode === 'tree') {
    for (const n of nodeList) {
      n.targetPos.set(n._lx, n._ly, 0);
      n.targetScale = 1;
      n.targetOpacity = 1;
      n.targetLabel = 1;
    }
    for (const l of linkList) l.targetAlpha = params.linkAlpha;
    for (const p of plateList) p.targetAlpha = 0;
  } else if (mode === 'nest') {
    const focus = nodeList.find((n) => n.id === focusId) || tree;
    const kids = focus.children;
    const rowW = Math.max(1, kids.length);
    const scale = Math.min(1, 3.4 / rowW);
    for (const n of nodeList) {
      if (n === focus) {
        n.targetPos.set(0, 0, 0);
        n.targetScale = 2.4;
        n.targetOpacity = 1;
        n.targetLabel = 1;
      } else if (n.parent === focus) {
        const i = kids.indexOf(n);
        n.targetPos.set((i - (kids.length - 1) / 2) * (CARD_W * scale + 0.35), 3.9, 1.6);
        n.targetScale = scale;
        n.targetOpacity = 1;
        n.targetLabel = 1;
      } else {
        n.targetPos.set(n._lx, n._ly, -8);
        n.targetScale = 0.6;
        n.targetOpacity = 0;
        n.targetLabel = 0;
      }
    }
    for (const l of linkList) {
      l.targetAlpha = (l.from === focus || l.to === focus) ? params.linkAlpha : 0;
    }
    for (const p of plateList) p.targetAlpha = 0;
  }

  // 高亮选中
  for (const n of nodeList) {
    const sel = selectedId && n.id === selectedId;
    n.edgeMat.color.set(sel ? 0xffd33d : 0xffffff);
  }
  layoutPlates();
}

function layoutPlates() {
  for (const p of plateList) {
    const members = nodeList.filter((n) => n.depth === p.depth);
    if (!members.length) continue;
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity, z = 0;
    for (const n of members) {
      minX = Math.min(minX, n.targetPos.x - n.w / 2);
      maxX = Math.max(maxX, n.targetPos.x + n.w / 2);
      minY = Math.min(minY, n.targetPos.y - n.h / 2 - 0.6);
      maxY = Math.max(maxY, n.targetPos.y + n.h / 2);
      z = n.targetPos.z;
    }
    const pad = 0.7;
    p.tw = (maxX - minX) + pad * 2;
    p.th = (maxY - minY) + pad * 2;
    p.target.set((minX + maxX) / 2, (minY + maxY) / 2, z - 0.05);
    p.tag.position.set(p.target.x - p.tw / 2 + 1.1, p.target.y + p.th / 2 - 0.45, z + 0.02);
  }
}

/* ---------- 相机 ---------- */
const camAnim = { active: false, pos: new THREE.Vector3(), tgt: new THREE.Vector3() };

function fitCamera() {
  const box = new THREE.Box3();
  for (const n of nodeList) {
    if (n.targetOpacity < 0.05) continue;
    const p = n.targetPos;
    const s = n.targetScale;
    box.expandByPoint(new THREE.Vector3(p.x - n.w * s / 2, p.y - n.h * s / 2, p.z));
    box.expandByPoint(new THREE.Vector3(p.x + n.w * s / 2, p.y + n.h * s / 2, p.z));
  }
  if (box.isEmpty()) return;
  const sphere = box.getBoundingSphere(new THREE.Sphere());
  const fov = THREE.MathUtils.degToRad(camera.fov);
  const fitH = sphere.radius / Math.sin(fov / 2);
  const fitW = sphere.radius / Math.sin(Math.atan(Math.tan(fov / 2) * camera.aspect));
  const dist = Math.max(fitH, fitW) * 0.92;
  const dir = mode === 'stack'
    ? new THREE.Vector3(0.62, 0.34, 0.71).normalize()
    : new THREE.Vector3(0.05, 0.1, 1).normalize();
  camAnim.tgt.copy(sphere.center);
  camAnim.pos.copy(sphere.center).addScaledVector(dir, dist);
  camAnim.active = true;
}

/* ---------- 交互 ---------- */
const ray = new THREE.Raycaster();
const pointer = new THREE.Vector2();
const tip = document.getElementById('tip');
let downPos = null;

function pick(ev) {
  const r = canvas.getBoundingClientRect();
  pointer.x = ((ev.clientX - r.left) / r.width) * 2 - 1;
  pointer.y = -((ev.clientY - r.top) / r.height) * 2 + 1;
  ray.setFromCamera(pointer, camera);
  const hits = ray.intersectObjects(nodeList.filter((n) => n.group.visible).map((n) => n.card), false);
  if (!hits.length) return null;
  return hits[0].object.parent.userData.node;
}

canvas.addEventListener('pointermove', (ev) => {
  const n = pick(ev);
  if (!n) { tip.style.display = 'none'; canvas.style.cursor = 'grab'; return; }
  canvas.style.cursor = 'pointer';
  tip.style.display = 'block';
  tip.style.left = ev.clientX + 14 + 'px';
  tip.style.top = ev.clientY + 14 + 'px';
  tip.innerHTML = `<b>${escapeHtml(n.name)}</b><br>层级 L${n.depth + 1} · ${n.children.length ? '子项 ' + n.children.length : '叶子图片'}<br>` +
    `<span style="opacity:.7">${n.children.length ? '点击下钻' : '点击选中'}</span>`;
});

canvas.addEventListener('pointerleave', () => { tip.style.display = 'none'; });
canvas.addEventListener('pointerdown', (ev) => { downPos = { x: ev.clientX, y: ev.clientY }; camAnim.active = false; });
canvas.addEventListener('pointerup', (ev) => {
  if (!downPos) return;
  const moved = Math.hypot(ev.clientX - downPos.x, ev.clientY - downPos.y);
  downPos = null;
  if (moved > 5) return;
  const n = pick(ev);
  if (!n) { selectedId = null; applyMode(); renderInfo(); return; }
  selectedId = n.id;
  if (mode === 'nest' && n.children.length) {
    focusId = n.id;
  }
  applyMode();
  renderInfo();
  renderBreadcrumb();
});

function escapeHtml(s) {
  return String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
}

/* ---------- 面板 ---------- */
function renderInfo() {
  const el = document.getElementById('info');
  const n = nodeList.find((x) => x.id === selectedId);
  if (!n) {
    el.innerHTML = `<div class="muted">未选中。共 ${nodeList.length} 个节点，最大深度 ${Math.max(...nodeList.map((x) => x.depth)) + 1} 层。</div>`;
    return;
  }
  const path = [];
  let cur = n;
  while (cur) { path.unshift(cur.name); cur = cur.parent; }
  el.innerHTML = `
    <div class="kv"><span>名称</span><b>${escapeHtml(n.name)}</b></div>
    <div class="kv"><span>层级</span><b>L${n.depth + 1}</b></div>
    <div class="kv"><span>路径</span><b>${escapeHtml(path.join(' / '))}</b></div>
    <div class="kv"><span>子项</span><b>${n.children.length || '—'}</b></div>
    <div class="kv"><span>尺寸</span><b>${n.aspect.toFixed(2)} : 1</b></div>`;
}

function renderBreadcrumb() {
  const el = document.getElementById('crumb');
  if (mode !== 'nest') { el.style.display = 'none'; return; }
  el.style.display = 'flex';
  const chain = [];
  let cur = nodeList.find((n) => n.id === focusId);
  while (cur) { chain.unshift(cur); cur = cur.parent; }
  el.innerHTML = '';
  chain.forEach((n, i) => {
    const b = document.createElement('button');
    b.textContent = n.name;
    b.className = i === chain.length - 1 ? 'cur' : '';
    b.onclick = () => { focusId = n.id; selectedId = n.id; applyMode(); renderInfo(); renderBreadcrumb(); };
    el.appendChild(b);
    if (i < chain.length - 1) {
      const s = document.createElement('span');
      s.textContent = '/';
      el.appendChild(s);
    }
  });
  const back = document.createElement('button');
  back.textContent = '↑ 上一级';
  back.className = 'back';
  back.onclick = () => {
    const cur2 = nodeList.find((n) => n.id === focusId);
    if (cur2 && cur2.parent) { focusId = cur2.parent.id; selectedId = focusId; applyMode(); renderInfo(); renderBreadcrumb(); }
  };
  el.appendChild(back);
}

/* ---------- 本地图片导入 ---------- */
function imageFromFile(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const im = new Image();
    im.onload = () => {
      const max = 1024;
      const s = Math.min(1, max / Math.max(im.width, im.height));
      const c = document.createElement('canvas');
      c.width = Math.round(im.width * s);
      c.height = Math.round(im.height * s);
      c.getContext('2d').drawImage(im, 0, 0, c.width, c.height);
      URL.revokeObjectURL(url);
      resolve({ canvas: c, url: null });
    };
    im.onerror = reject;
    im.src = url;
  });
}

async function importFiles(fileList) {
  const files = [...fileList].filter((f) => /^image\//.test(f.type));
  if (!files.length) { setStatus('未发现图片文件'); return; }

  // 目录结构 → 层级
  const hasDir = files.some((f) => f.webkitRelativePath && f.webkitRelativePath.includes('/'));
  if (hasDir) {
    const dirRoot = { name: '导入的文件夹', children: [], _map: new Map() };
    const ensure = (parts) => {
      let cur = dirRoot;
      let key = '';
      for (const p of parts) {
        key = key ? key + '/' + p : p;
        let next = cur._map.get(p);
        if (!next) {
          next = { name: p, children: [], _map: new Map() };
          cur._map.set(p, next);
          cur.children.push(next);
        }
        cur = next;
      }
      return cur;
    };
    const jobs = [];
    for (const f of files) {
      const parts = f.webkitRelativePath.split('/').filter(Boolean);
      const dirs = parts.slice(0, -1);
      const parent = ensure(dirs.length ? dirs : ['根']);
      jobs.push(imageFromFile(f).then(({ canvas }) => {
        parent.children.push({ name: f.name.replace(/\.[^.]+$/, ''), children: [], image: canvas, src: null });
      }));
    }
    await Promise.all(jobs);
    const strip = (n) => { n._map = null; n.children.forEach(strip); if (!n.children.length && !n.image) n.children = []; return n; };
    // 把"根"这层多余目录去掉
    let data = dirRoot;
    if (data.children.length === 1 && !data.children[0].image) data = data.children[0];
    data.name = data.name === '导入的文件夹' ? '全部图片' : data.name;
    buildScene(strip(data));
    setStatus(`已导入目录树：${files.length} 张图片`);
    return;
  }

  // 平铺图片 → 挂到根节点下
  const kids = [];
  for (const f of files) {
    const { canvas } = await imageFromFile(f);
    kids.push(makeNode(f.name.replace(/\.[^.]+$/, ''), [], canvas));
  }
  const data = makeNode('导入的图片', kids);
  buildScene(data);
  setStatus(`已导入 ${files.length} 张图片（平铺为同一层）`);
}

function setStatus(t) {
  const el = document.getElementById('status');
  el.textContent = t;
  el.style.opacity = 1;
  clearTimeout(setStatus._t);
  setStatus._t = setTimeout(() => { el.style.opacity = 0.35; }, 4000);
}

/* ---------- CSS 3D 对照 ---------- */
function buildCssStage() {
  const world = document.getElementById('cssWorld');
  world.innerHTML = '';
  const K = 32; // px / 场景单位
  for (const n of nodeList) {
    const img = document.createElement('img');
    if (!n._dataUrl) {
      const c = n.image || makePlaceholder(n.name, n.depth, !n.children.length, n.children.length);
      n._dataUrl = c.toDataURL('image/jpeg', 0.85);
    }
    img.src = n._dataUrl;
    img.className = 'css-card';
    img.style.width = Math.round(n.w * K) + 'px';
    img.style.borderColor = PALETTE[n.depth % PALETTE.length];
    // 与"按层分面"同构：y 归零，层级只由 Z 深度表达
    img.style.transform =
      `translate(-50%,-50%) translate3d(${(n._lx * K).toFixed(1)}px, 0px, ${(-n.depth * params.gap * K).toFixed(1)}px)`;
    world.appendChild(img);
  }
}

let cssRot = { x: -20, y: 32 };
function applyCssRot() {
  const world = document.getElementById('cssWorld');
  world.style.transform = `rotateX(${cssRot.x}deg) rotateY(${cssRot.y}deg)`;
}

(function cssDrag() {
  const stage = document.getElementById('cssStage');
  let drag = null;
  stage.addEventListener('pointerdown', (e) => { drag = { x: e.clientX, y: e.clientY, rx: cssRot.x, ry: cssRot.y }; stage.setPointerCapture(e.pointerId); });
  stage.addEventListener('pointermove', (e) => {
    if (!drag) return;
    cssRot.y = drag.ry + (e.clientX - drag.x) * 0.3;
    cssRot.x = drag.rx - (e.clientY - drag.y) * 0.3;
    applyCssRot();
  });
  stage.addEventListener('pointerup', () => { drag = null; });
})();

/* ---------- 循环 ---------- */
function lerp(a, b, k) { return a + (b - a) * k; }

function updateLinks() {
  const seg = 20;
  const curve = params.curve;
  const p0 = new THREE.Vector3(), p3 = new THREE.Vector3();
  const c1 = new THREE.Vector3(), c2 = new THREE.Vector3(), mid = new THREE.Vector3();
  for (const l of linkList) {
    const a = l.from.group.position;
    const b = l.to.group.position;
    const ha = (l.from.h * l.from.group.scale.x) / 2;
    const hb = (l.to.h * l.to.group.scale.x) / 2;
    const dy = b.y - a.y;
    const vertical = Math.abs(dy) > ha;
    if (vertical) {
      const sgn = dy > 0 ? 1 : -1;
      p0.set(a.x, a.y + sgn * (ha + 0.5), a.z);
      p3.set(b.x, b.y - sgn * hb, b.z);
      mid.addVectors(p0, p3).multiplyScalar(0.5);
      c1.set(p0.x, mid.y, p0.z);
      c2.set(p3.x, mid.y, p3.z);
    } else {
      p0.set(a.x, a.y, a.z);
      p3.set(b.x, b.y, b.z);
      mid.addVectors(p0, p3).multiplyScalar(0.5);
      c1.set(mid.x, mid.y, p0.z);
      c2.set(mid.x, mid.y, p3.z);
    }
    // curve=1 完全走中点折线，curve=0 直线
    c1.lerpVectors(p0, c1, curve);
    c2.lerpVectors(p3, c2, curve);
    const arr = l.geo.attributes.position.array;
    for (let i = 0; i <= seg; i++) {
      const t = i / seg;
      const u = 1 - t;
      arr[i * 3] = u * u * u * p0.x + 3 * u * u * t * c1.x + 3 * u * t * t * c2.x + t * t * t * p3.x;
      arr[i * 3 + 1] = u * u * u * p0.y + 3 * u * u * t * c1.y + 3 * u * t * t * c2.y + t * t * t * p3.y;
      arr[i * 3 + 2] = u * u * u * p0.z + 3 * u * u * t * c1.z + 3 * u * t * t * c2.z + t * t * t * p3.z;
    }
    l.geo.attributes.position.needsUpdate = true;
    l.alpha = lerp(l.alpha, l.targetAlpha, 0.12);
    l.mat.opacity = l.alpha;
    l.line.visible = l.alpha > 0.01;
  }
}

function tick() {
  requestAnimationFrame(tick);
  if (mode !== 'css') {
    const k = 0.12;
    for (const n of nodeList) {
      n.group.position.lerp(n.targetPos, k);
      n.group.scale.setScalar(lerp(n.group.scale.x, n.targetScale, k));
      n.cardMat.opacity = lerp(n.cardMat.opacity, n.targetOpacity, k);
      n.edgeMat.opacity = lerp(n.edgeMat.opacity, n.targetOpacity * 0.5, k);
      n.label.material.opacity = lerp(n.label.material.opacity, n.targetLabel, k);
      n.group.visible = n.cardMat.opacity > 0.02;
    }
    for (const p of plateList) {
      p.alpha = lerp(p.alpha, p.targetAlpha, k);
      p.mat.opacity = p.alpha;
      p.tag.material.opacity = Math.min(1, p.alpha * 6);
      p.mesh.position.lerp(p.target, k);
      p.mesh.scale.set(lerp(p.mesh.scale.x, p.tw, k), lerp(p.mesh.scale.y, p.th, k), 1);
      p.mesh.visible = p.alpha > 0.005;
      p.tag.visible = p.mesh.visible;
    }
    updateLinks();
    if (camAnim.active) {
      camera.position.lerp(camAnim.pos, 0.08);
      controls.target.lerp(camAnim.tgt, 0.1);
      if (camera.position.distanceTo(camAnim.pos) < 0.05) camAnim.active = false;
    }
    controls.update();
    if (renderer) renderer.render(scene, camera);
  }
}

function resize() {
  const w = canvas.clientWidth || window.innerWidth;
  const h = canvas.clientHeight || window.innerHeight;
  if (renderer) renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
window.addEventListener('resize', resize);

/* ---------- UI 绑定 ---------- */
function setMode(m) {
  if (!webglOK && m !== 'css') m = 'css';
  mode = m;
  document.querySelectorAll('[data-mode]').forEach((b) => b.classList.toggle('on', b.dataset.mode === m));
  document.getElementById('gl').style.display = m === 'css' ? 'none' : 'block';
  document.getElementById('cssStage').style.display = m === 'css' ? 'block' : 'none';
  document.getElementById('hint').textContent = {
    stack: '按层分面：每一层是一块"层板"，沿 Z 轴拉开，遮挡/上下级关系一目了然。',
    tree: '平面层级树：经典组织结构图视角，3D 只提供轻微纵深。',
    nest: '下钻嵌套：只显示当前节点与其子项，点击子项逐级进入。',
    css: 'CSS 3D 对照：同一份层级用 transform: translateZ 实现，零 WebGL 依赖。'
  }[m] + (webglOK ? '' : '（当前环境 WebGL 不可用，已自动降级）');
  if (m === 'css') { applyMode(); buildCssStage(); applyCssRot(); }
  else { applyMode(); fitCamera(); }
  renderBreadcrumb();
}

document.querySelectorAll('[data-mode]').forEach((b) => b.addEventListener('click', () => setMode(b.dataset.mode)));

const bind = (id, key, fmt) => {
  const el = document.getElementById(id);
  const out = document.getElementById(id + 'v');
  el.addEventListener('input', () => {
    params[key] = parseFloat(el.value);
    out.textContent = fmt(params[key]);
    if (mode === 'css') { applyMode(); buildCssStage(); }
    else { applyMode(); if (key === 'gap' || key === 'spread') fitCamera(); }
  });
};
bind('gap', 'gap', (v) => v.toFixed(1));
bind('spread', 'spread', (v) => v.toFixed(2));
bind('curve', 'curve', (v) => v.toFixed(2));
bind('linkAlpha', 'linkAlpha', (v) => v.toFixed(2));

document.getElementById('fit').onclick = () => { if (mode === 'css') { cssRot = { x: -20, y: 32 }; applyCssRot(); } else fitCamera(); };
document.getElementById('sample').onclick = () => { buildScene(sampleTree()); setStatus('已载入示例层级'); };
document.getElementById('pickDir').onclick = () => document.getElementById('dirInput').click();
document.getElementById('pickFiles').onclick = () => document.getElementById('fileInput').click();
document.getElementById('dirInput').onchange = (e) => { importFiles(e.target.files); e.target.value = ''; };
document.getElementById('fileInput').onchange = (e) => { importFiles(e.target.files); e.target.value = ''; };

window.addEventListener('dragover', (e) => { e.preventDefault(); });
window.addEventListener('drop', (e) => { e.preventDefault(); if (e.dataTransfer?.files?.length) importFiles(e.dataTransfer.files); });

/* ---------- 启动 ---------- */
resize();
buildScene(sampleTree());
setMode('stack');
tick();
if (!webglOK) {
  document.querySelectorAll('[data-mode]').forEach((b) => { if (b.dataset.mode !== 'css') b.disabled = true; });
}

// 暴露给控制台，便于调试
window.__demo = { get nodes() { return nodeList; }, setMode, buildScene, sampleTree, makeNode };
