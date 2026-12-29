// Готовит защищённую копию программы для установщиков: build/app/
//   — скрипты Vzaimoraschety.html сжимаются и запутываются (terser), комментарии удаляются,
//     кроме строк об авторских правах; исходники в репозитории не меняются.
// Запуск: node protect.js   (terser ставится в build/node — см. build.sh)
const fs = require('fs'), path = require('path');
const { minify } = require(path.join(__dirname, 'build/node/node_modules/terser'));
const SRC = path.join(__dirname, '..'), OUT = path.join(__dirname, 'build/app');
(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  let html = fs.readFileSync(path.join(SRC, 'Vzaimoraschety.html'), 'utf8');
  const parts = []; let last = 0; const re = /<script>([\s\S]*?)<\/script>/g; let m;
  while ((m = re.exec(html))) {
    const r = await minify(m[1], { ecma: 2020, compress: { passes: 2, keep_fargs: true }, mangle: { toplevel: false },
      format: { comments: /^!/, ascii_only: false } });
    parts.push(html.slice(last, m.index), '<script>', r.code, '</script>'); last = m.index + m[0].length;
  }
  parts.push(html.slice(last)); html = parts.join('');
  html = html.replace(/<style>([\s\S]*?)<\/style>/, (_, c) => '<style>' + c.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\n\s*/g, '\n') + '</style>');
  fs.writeFileSync(path.join(OUT, 'Vzaimoraschety.html'), html);
  for (const f of ['server.py', 'netsec.py', 'tg_prices.py', 'pdf_exact.py', 'oldoffice.py', 'kss_prices.py', 'katalog_build.py', 'katalog.js', 'normy.js', 'README.md', 'LICENSE.txt', 'manifest.webmanifest', 'sw.js', 'icon-180.png', 'icon-192.png', 'icon-512.png']) fs.copyFileSync(path.join(SRC, f), path.join(OUT, f));
  const kb = n => Math.round(fs.statSync(n).size / 1024) + ' КБ';
  console.log('Защищённая копия:', kb(path.join(SRC, 'Vzaimoraschety.html')), '→', kb(path.join(OUT, 'Vzaimoraschety.html')));
})().catch(e => { console.error(e); process.exit(1); });
