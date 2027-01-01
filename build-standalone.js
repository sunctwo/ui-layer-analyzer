// 把 engine.js + scene.dsl + 图片 打包成单个可双击打开的 HTML
const fs = require('fs'), path = require('path');
const dir = __dirname;
let eng = fs.readFileSync(path.join(dir, 'engine.js'), 'utf8').replace(/^export /gm, '');
let html = fs.readFileSync(path.join(dir, 'engine.html'), 'utf8');
const dsl = fs.readFileSync(path.join(dir, 'scene.dsl'), 'utf8');

// 图片 → data URI
const assets = {};
for (const f of fs.readdirSync(path.join(dir, 'img'))) {
  const ext = path.extname(f).slice(1);
  assets['img/' + f] = `data:image/${ext === 'jpg' ? 'jpeg' : ext};base64,` +
    fs.readFileSync(path.join(dir, 'img', f)).toString('base64');
}

html = html.replace(
  /<script type="module">[\s\S]*?<\/script>/,
  () => `<script type="module">
globalThis.__ASSETS = ${JSON.stringify(assets)};
${eng}
const eng2 = createEngine($('#gl'));
let rows = [];
function sync() {
  try { rows = parse($('#dsl').value); $('#err').textContent=''; $('#dsl').classList.remove('err'); }
  catch (e) { $('#err').textContent = '解析失败：' + e.message; $('#dsl').classList.add('err'); return; }
  if (!rows.length) { $('#err').textContent = '描述为空'; return; }
  eng2.load(rows); buildFlat(rows, $('#strip'));
  const imgs = rows.filter(r => r.img).length, depth = Math.max(...rows.map(r => r.d)) + 1;
  $('#stat').textContent = \`\${rows.length} 节点 · \${imgs} 图 · \${depth} 层\`;
}
const mark = (row) => document.querySelectorAll('#strip figure').forEach(f =>
  f.classList.toggle('on', row && +f.dataset.no === row.no));
eng2.onHover((row) => { mark(row); if (row) $(\`#strip figure[data-no="\${row.no}"]\`)?.scrollIntoView({block:'nearest',inline:'nearest'}); });
$('#strip').addEventListener('pointerover', (e) => {
  const f = e.target.closest('figure'), r = f ? rows.find(x => x.no === +f.dataset.no) : null;
  eng2.highlight(r); mark(r);
});
$('#dsl').addEventListener('input', sync);
$('#fit').onclick = () => eng2.fit(rows);
$('#reload').onclick = () => { $('#dsl').value = SCENE; sync(); };
const SCENE = ${JSON.stringify(dsl)};
$('#dsl').value = SCENE; sync();
</script>`);

const out = path.join(dir, 'engine-standalone.html');
fs.writeFileSync(out, html);
console.log('built', out, (fs.statSync(out).size / 1024).toFixed(0) + ' KB');
