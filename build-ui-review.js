// 把全部截图的分析结果 + 原图打包成单个可双击打开的 HTML
const fs = require('fs'), path = require('path');
const dir = __dirname;
let html = fs.readFileSync(path.join(dir, 'ui-review.html'), 'utf8');

const shots = [];
for (const name of fs.readdirSync(path.join(dir, 'out-ui'))) {
  const d = path.join(dir, 'out-ui', name);
  if (!fs.statSync(d).isDirectory()) continue;
  const jp = path.join(d, 'elements.json'), ip = path.join(d, 'input.png');
  if (!fs.existsSync(jp) || !fs.existsSync(ip)) continue;
  const json = JSON.parse(fs.readFileSync(jp, 'utf8'));
  if (json.elements.length < 3) continue;
  const ext = path.extname(ip).slice(1);
  shots.push({
    name: `${name}  (${json.elements.length} 元素 / ${json.relations.length} 关系)`,
    json,
    img: `data:image/${ext === 'jpg' ? 'jpeg' : ext};base64,` + fs.readFileSync(ip).toString('base64'),
  });
}
shots.sort((a, b) => a.name.localeCompare(b.name));

html = html.replace('window.__SHOTS = window.__SHOTS || [];',
  'window.__SHOTS = ' + JSON.stringify(shots) + ';');

const out = path.join(dir, 'ui-review-standalone.html');
fs.writeFileSync(out, html);
console.log('built', out, (fs.statSync(out).size / 1024 / 1024).toFixed(2) + ' MB', '| 截图', shots.length);
