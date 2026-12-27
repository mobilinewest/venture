// Чтение проекта без ИИ и расстановка точек по подписям — в самой программе.
const { chromium } = require('playwright');
(async () => {
  const browser = await chromium.launch(), page = await (await browser.newContext({ serviceWorkers: 'block', viewport: { width: 1280, height: 900 } })).newPage();
  const errors = []; page.on('pageerror', e => errors.push(e.message)); page.on('dialog', d => d.accept());
  const bad = [], eq = (what, got, want) => { if (JSON.stringify(got) !== JSON.stringify(want)) bad.push(what + ': ' + JSON.stringify(got) + ' вместо ' + JSON.stringify(want)); };
  await page.goto(process.argv[2]); await page.waitForSelector('#au_login, #main h1'); await page.waitForTimeout(300);
  if (await page.$('#au_login')) { await page.fill('#au_login', 'admin'); await page.fill('#au_pw', 'secret-password-1'); await page.click('#au_btn'); }
  await page.waitForFunction(() => typeof S !== 'undefined' && S && document.querySelector('#main h1'));
  await page.evaluate(() => smNew());
  await page.setInputFiles('input[type=file][multiple]', process.argv[3]);
  await page.waitForFunction(() => SMF.length === 1);
  await page.evaluate(() => smRead());
  const got = () => page.evaluate(() => Object.fromEntries(SE.spec.items.map(i => [i.name.replace(/ (DS-TEST-1143|ИП 212-64)$/, ''), i.qty])));
  const items = await got(); if (process.env.DBG) console.log(JSON.stringify([items, await page.evaluate(() => (SE.spec.skipped||[]).map(s => [s.o.name, s.why]))]));
  eq('из таблицы', [items['Сетевая видеокамера внутренняя'], items['Извещатель пожарный дымовой адресный']], [5, 2]);
  eq('из схемы — то, чего нет в таблице', [items['Информационная розетка (ЛВС)'], items['Информационная розетка (электронная очередь и инфокиоск)'], items['Телефонная розетка (КТ)']], [4, 2, 1]);
  eq('кабель и гофра в метрах', await page.evaluate(() => [SE.spec.cables.map(c => c.meters), SE.spec.conduits.map(c => c.meters)]), [[120], [40]]);
  eq('расхождение камер стало вопросом', await page.evaluate(() => smQs(SE).filter(q => q.text.includes('Камеры внутренние')).map(q => q.options.map(o => o.qty))), [[5, 3]]);
  eq('сверка видна в смете', await page.locator('summary:has-text("Сверка по самому проекту")').count(), 1);
  await page.evaluate(() => smRead());
  eq('повторное чтение ничего не удваивает', await got(), items);
  await page.click('button:has-text("Чертёж по этажам")');
  await page.setInputFiles('#drwFile', process.argv[3]);
  await page.waitForSelector('.drwpg', { timeout: 60000 }); await page.check('.drwpg[value="2"]'); await page.click('button:has-text("Добавить отмеченные")');
  await page.waitForFunction(() => SE.plan.floors.length === 1 && DR.pdf === null, null, { timeout: 60000 });
  const f = await page.evaluate(() => { const f = SE.plan.floors[0], L = drwLabels(); return { name: f.name, pts: f.pts.map(p => [L.get(p.id).label, Math.round(p.x / f.w * 100), Math.round(p.y / f.h * 100), L.get(p.id).type, p.h ?? null]).sort(), svg: drwSVG(f) }; });
  eq('этаж из названия листа', f.name, '1 этаж');
  eq('точки с подписями проекта', f.pts.map(p => p[0]), ['1BTH1.7', '1BTH1.8', 'BIAD1', 'ВН1', 'КМ1', 'КМ1', 'КМ2', 'КТ1'].filter(t => t !== 'BIAD1'));
  eq('расставлены все, для которых есть позиция (BIAD2 — динамика в смете нет)', f.pts.length, 7);
  const km1 = f.pts.find(p => p[0] === 'КМ1');
  eq('высота из проекта', [km1[4], f.pts.find(p => p[0] === 'КМ2')[4]], [0.8, 2]);
  eq('розетка очереди отличается от сетевой', [km1[3], f.pts.find(p => p[0] === 'КМ2')[3]], ['lan', 'queue']);
  eq('высота из проекта на чертеже', [f.svg.includes('h=0,8'), f.svg.includes('h=2<')], [true, true]);
  eq('точка стоит на значке', [Math.abs(km1[1] - 17) <= 1, Math.abs(km1[2] - 26) <= 1], [true, true]);
  await page.click('button:has-text("Расставить по подписям проекта")');
  eq('повторная расстановка не двоит', await page.evaluate(() => SE.plan.floors[0].pts.length), 7);
  await page.reload(); await page.waitForFunction(() => typeof S !== 'undefined' && S && S.estimates.length);
  eq('после перезагрузки всё на месте', await page.evaluate(() => { const e = S.estimates.at(-1); return [e.plan.floors[0].pts.length, e.checks.length > 0]; }), [7, true]);
  eq('ошибки на странице', errors, []);
  await browser.close();
  if (bad.length) { console.log(bad.join('\n')); process.exit(1); }
})().catch(e => { console.log(e.message); process.exit(1); });
