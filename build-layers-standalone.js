// 把 layers.html + layers.dsl + 全部图片 打包成单个可双击打开的 HTML
const fs = require('fs'), path = require('path');
const dir = __dirname;
let html = fs.readFileSync(path.join(dir, 'layers.html'), 'utf8');
const dsl = fs.readFileSync(path.join(dir, 'layers.dsl'), 'utf8');

// 收集 DSL 里引用的所有图片 → data URI
const assets = {};
const refs = new Set();
for (const ln of dsl.split('\n')) {
  ln.trim().split(/\s+/).forEach((w) => /\.(png|jpe?g|webp)$/i.test(w) && refs.add(w));
}
for (const r of refs) {
  const fp = path.join(dir, r);
  if (!fs.existsSync(fp)) { console.warn('缺失', r); continue; }
  const ext = path.extname(r).slice(1).toLowerCase();
  assets[r] = `data:image/${ext === 'jpg' ? 'jpeg' : ext};base64,` + fs.readFileSync(fp).toString('base64');
}

// 内联：__ASSETS + DSL 常量，替换 fetch
html = html.replace('import * as THREE',
  `globalThis.__ASSETS = ${JSON.stringify(assets)};\nimport * as THREE`);
html = html.replace(
  /async function load\(\) \{[\s\S]*?\n\}\nload\(\);/,
  () => `const SCENE = ${JSON.stringify(dsl)};
$('#dsl').value = SCENE; sync();`);
html = html.replace("$('#reload').onclick = load;", "$('#reload').onclick = () => { $('#dsl').value = SCENE; sync(); };");

const out = path.join(dir, 'layers-standalone.html');
fs.writeFileSync(out, html);
console.log('built', out, (fs.statSync(out).size / 1024).toFixed(0) + ' KB', '| 内联图片', Object.keys(assets).length);
