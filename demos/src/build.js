const { build } = require('esbuild');
const fs = require('fs');
const path = require('path');

(async () => {
  const dir = __dirname;
  const res = await build({
    entryPoints: [path.join(dir, 'src/main.js')],
    bundle: true,
    minify: true,
    format: 'iife',
    target: 'es2020',
    write: false,
    legalComments: 'none'
  });
  const js = res.outputFiles[0].text.replace(/<\/script/gi, '<\\/script');
  const tpl = fs.readFileSync(path.join(dir, 'src/index.html'), 'utf8');
  const html = tpl.replace('/*__BUNDLE__*/', () => js);
  const out = process.argv[2] || path.join(dir, 'dist/image-hierarchy.html');
  fs.mkdirSync(path.dirname(out), { recursive: true });
  fs.writeFileSync(out, html);
  console.log('built', out, (html.length / 1024).toFixed(0) + ' KB');
})();
