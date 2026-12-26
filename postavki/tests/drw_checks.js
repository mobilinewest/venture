// Чертёж по смете: от страницы PDF до печати.
const { chromium } = require('playwright');
(async () => {
  const browser = await chromium.launch(), context = await browser.newContext({ serviceWorkers: 'block', viewport: { width: 1280, height: 900 } }), page = await context.newPage();
  const errors = []; page.on('pageerror', e => errors.push(e.message)); page.on('dialog', d => d.type() === 'prompt' ? d.accept('10') : d.accept());
  const bad = [], eq = (what, got, want) => { if (JSON.stringify(got) !== JSON.stringify(want)) bad.push(what + ': ' + JSON.stringify(got) + ' вместо ' + JSON.stringify(want)); };
  const login = async () => { await page.goto(process.argv[2]); await page.waitForSelector('#au_login, #main h1'); await page.waitForTimeout(300);
    if (await page.$('#au_login')) { await page.fill('#au_login', 'admin'); await page.fill('#au_pw', 'secret-password-1'); await page.click('#au_btn'); }
    await page.waitForFunction(() => typeof S !== 'undefined' && S && document.querySelector('#main h1')); };
  await login();
  const id = await page.evaluate(() => { smNew(); SE.spec.items = [{ name: 'Камера', qty: 2, unit: 'шт', kind: 'camera', sys: 'cctv' }, { name: 'Извещатель', qty: 1, unit: 'шт', kind: 'detector', sys: 'ops' }, { name: 'Кабель', qty: 100, unit: 'м', kind: 'cable' }]; smSave(); nav('smedit', SE.id); return SE.id; });
  await page.click('button:has-text("Чертёж по этажам")');
  await page.setInputFiles('#drwFile', process.argv[3]);
  await page.waitForSelector('.drwpg'); await page.check('.drwpg >> nth=0'); await page.check('.drwpg >> nth=1'); await page.click('button:has-text("Добавить отмеченные")');
  await page.waitForFunction(() => SE.plan.floors.length === 2);
  eq('повёрнутая страница стоит как в файле', await page.evaluate(() => SE.plan.floors.map(f => f.w > f.h)), [true, false]);
  eq('в списке нет кабеля', await page.locator('.drwi').count(), 2);
  await page.evaluate(() => { DR.f = 0; render(); });
  const rect = sel => page.waitForFunction(s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return r.width ? { x: r.x, y: r.y, width: r.width, height: r.height } : null; }, sel).then(h => h.jsonValue());
  const click = async (fx, fy) => { await page.waitForTimeout(120); const b = await rect('#drwSvg'); await page.mouse.click(b.x + b.width * fx, b.y + b.height * fy); };
  const sent = []; page.on('request', r => { if (r.url().includes('/api/sync')) sent.push((r.postData() || '').length); });
  eq('картинки листов не в смете', await page.evaluate(() => [SE.plan.floors.every(f => f.bg && !f.src), JSON.stringify(SE).length < 5000, DRIMG[SE.plan.floors[0].bg].length > 100000]), [true, true, true]);
  await page.click('[data-tool="hub"]'); await click(.15, .5);
  await page.click('[data-tool="trunk"]'); await click(.8, .52);
  await page.click('.drwi >> nth=0'); await click(.4, .25); await click(.6, .7); await click(.7, .3);
  eq('больше сметы не расставить', await page.evaluate(() => SE.plan.floors[0].pts.length), 2);
  const near = await page.evaluate(() => { const f = SE.plan.floors[0]; return [Math.abs(f.pts[0].x / f.w - .4) < .01, Math.abs(f.pts[0].y / f.h - .25) < .01, Math.abs(f.trunk[0][1] - f.hub.y) < 1]; });
  eq('точки там, куда щёлкнули; магистраль прямая', near, [true, true, true]);
  eq('трасса идёт на магистраль и к шкафу', await page.evaluate(() => { const f = SE.plan.floors[0], r = drwRoute(f, f.pts[0]); return [r.length, r[1][0] === f.pts[0].x, r[2][0] === f.hub.x]; }), [3, true, true]);
  eq('без масштаба длин нет', await page.evaluate(() => drwCables().map(c => c.len)), [0, 0]);
  await page.click('[data-tool="cal"]'); await click(.2, .9); await click(.7, .9);
  eq('с масштабом длины есть', await page.evaluate(() => drwCables().every(c => c.len > 3 && c.len < 20)), true);
  await page.click('[data-tool="sel"]'); await page.waitForTimeout(400); const b = await rect('[data-pt]');
  await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2); await page.mouse.down(); await page.mouse.move(b.x + 60, b.y + 40, { steps: 3 }); await page.mouse.up();
  eq('точку можно перетащить', await page.evaluate(() => Math.abs(SE.plan.floors[0].pts[0].x / SE.plan.floors[0].w - .4) > .02), true);
  await page.click('button:has-text("Отменить")'); eq('отмена вернула', await page.evaluate(() => Math.abs(SE.plan.floors[0].pts[0].x / SE.plan.floors[0].w - .4) < .01 && !!SE.plan.floors[0].bg), true);
  await page.click('[data-tool="cov"]'); { await page.waitForTimeout(400); const s = await rect('#drwSvg'); await page.mouse.move(s.x + s.width * .1, s.y + s.height * .1); await page.mouse.down(); await page.mouse.move(s.x + s.width * .25, s.y + s.height * .2, { steps: 3 }); await page.mouse.up(); }
  eq('лишнее закрыто', await page.evaluate(() => SE.plan.floors[0].cov.length), 1);
  if (process.argv[4]) await page.screenshot({ path: process.argv[4] + '_edit.png' });
  eq('расстановка точек пересылает мало', [sent.length > 0, Math.max(...sent) < 20000], [true, true]);
  // помощник: один и тот же прибор в двух соседних фрагментах — одна точка; обрезанный ответ ничего не меняет
  const ai = await page.evaluate(async () => {
    DR.f = 1; AI.status = { enabled: true, hasKey: true, sdk: true }; render(); const real = window.fetch; let stop = 'max_tokens';
    const f0 = SE.plan.floors[1], want = { x: Math.round(f0.w * .35), y: Math.round(f0.h * .1) };
    window.fetch = (u, o) => { if (String(u) !== 'api/ai') return real(u, o);
      const msg = JSON.parse(o.body).messages[0].content.filter(c => c.type === 'text').map(c => c.text).filter(t => t.startsWith('Фрагмент'));
      const size = msg.map(t => t.match(/(\d+)×(\d+)/).slice(1).map(Number)), k = size[0][0] / Math.round(f0.w * .4);
      const at = (tile, ox) => ({ item: 0, tile, x: (want.x - ox) * k, y: want.y * k });
      return Promise.resolve(new Response(JSON.stringify({ stop_reason: stop, content: [{ type: 'tool_use', name: 'layout', input: { points: [at(0, 0), at(1, Math.round(f0.w * .3)), { item: 0, tile: 99, x: 1, y: 1 }] } }] }), { status: 200 })); };
    const btn = document.createElement('button'); await drwAI(btn); const cut = SE.plan.floors[1].pts.length; stop = 'tool_use'; await drwAI(btn); window.fetch = real;
    const p = SE.plan.floors[1].pts; return [cut, p.length, p.length && Math.abs(p[0].x - want.x) <= 2 && Math.abs(p[0].y - want.y) <= 2];
  });
  eq('дубль из перекрытия — одна точка на месте', ai, [0, 1, true]);
  // повторное чтение проекта: точки переезжают на новые строки
  eq('после перечитывания точки на месте', await page.evaluate(() => { const was = SE.spec.items.map(i => i.iid); SE.spec.items.forEach(i => i.ai = 1); const before = smCounts(SE);
    smApplySpec({ items: [{ name: 'Камера', qty: 2, kind: 'camera', sys: 'cctv' }, { name: 'Извещатель', qty: 1, kind: 'detector', sys: 'ops' }] }, before); smSave(); render();
    return [SE.spec.items.every(i => !was.includes(i.iid) || i.kind === 'cable'), drwLost(), drwLabels().size]; }), [true, 0, 3]);
  eq('розетка на 2 порта — две линии, извещатель — шлейф', await page.evaluate(() => { const i = SE.spec.items.find(x => x.kind === 'camera'); i.kind = 'outlet'; i.ports = 2; const f = SE.plan.floors[1]; f.hub = { x: 10, y: 10 }; f.hubKind = 'riser'; f.riser = 4;
    const C = drwCables(); const r = [C.filter(c => c.cable === 'utp').length, C.some(c => c.loop)]; i.kind = 'camera'; delete i.ports; const d = SE.spec.items.find(x => x.kind === 'detector'); f.pts.push({ id: 'dd', iid: d.iid, x: 50, y: 50 }); r.push(drwCables().filter(c => c.loop && !c.len).length); f.pts.pop(); f.hub = null; return r; }), [4, true, 2]);
  const pr = context.waitForEvent('page'); await page.evaluate(() => drwPrint('*')); const doc = await pr; await doc.waitForLoadState();
  eq('листы: по системе на этаж и журнал', await doc.locator('.pg').count(), 3);
  eq('в печати трассы и подпись', [await doc.locator('.drwr').count() > 0, (await doc.content()).includes('Не заменяет проектную документацию')], [true, true]);
  if (process.argv[4]) { await doc.setViewportSize({ width: 1100, height: 780 }); await doc.screenshot({ path: process.argv[4] + '_print.png' }); }
  await doc.close();
  await page.evaluate(() => Store.save && Store.save()); await page.waitForTimeout(1500);
  await login();
  eq('после перезагрузки всё на месте', await page.evaluate(id => { const p = S.estimates.find(e => e.id === id).plan; return [p.floors.length, p.floors[0].pts.length, p.floors[1].pts.length, !!p.floors[0].bg]; }, id), [2, 2, 1, true]);
  eq('лист удаляется вместе с картинкой', await page.evaluate(async id => { smOpen(id); drwOpen(); const bg = SE.plan.floors[1].bg; DR.f = 1; render(); drwDelFloor(); await new Promise(r => setTimeout(r, 800)); return [SE.plan.floors.length, (await fetch('api/planimg/' + bg)).status]; }, id), [1, 404]);
  eq('удалили смету — листы убраны', await page.evaluate(async id => { const bg = SE.plan.floors[0].bg; S.estimates = S.estimates.filter(x => x.id !== id); view = 'smeta'; await save(); await new Promise(r => setTimeout(r, 1500)); return (await fetch('api/planimg/' + bg)).status; }, id), 404);
  if (bad.length || errors.length) { console.log([...bad, ...errors].join('\n')); process.exitCode = 1; }
  await browser.close();
})().catch(e => { console.log(e.stack.slice(0, 900)); process.exit(1); });
