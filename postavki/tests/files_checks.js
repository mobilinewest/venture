// Старые .xls и .doc, повторное чтение без дублей, наценка, цена из интернета, удаление сметы.
const { chromium } = require('playwright');
const path = require('path');
(async () => {
  const browser = await chromium.launch(), page = await (await browser.newContext({ serviceWorkers: 'block' })).newPage();
  const errors = []; page.on('pageerror', e => errors.push(e.message)); page.on('dialog', d => d.accept());
  const bad = [], eq = (what, got, want) => { if (JSON.stringify(got) !== JSON.stringify(want)) bad.push(what + ': ' + JSON.stringify(got) + ' вместо ' + JSON.stringify(want)); };
  await page.goto(process.argv[2]); await page.waitForSelector('#au_login, #main h1'); await page.waitForTimeout(300);
  if (await page.$('#au_login')) { await page.fill('#au_login', 'admin'); await page.fill('#au_pw', 'secret-password-1'); await page.click('#au_btn'); }
  await page.waitForFunction(() => typeof S !== 'undefined' && S && document.querySelector('#main h1'));
  const add = async files => { await page.setInputFiles('input[type=file][multiple]', files.map(f => path.join(__dirname, 'fixtures', f))); await page.waitForTimeout(300); };
  const snap = () => page.evaluate(() => ({ items: SE.spec.items.map(i => [i.name, i.qty]), works: (SE.spec.works || []).map(w => [w.norm, w.qty]),
    cables: SE.spec.cables.length, rows: SE.rows.map(r => [r.name, r.qty, r.price]), tot: smTotals(SE).tot }));
  const read = async () => { await page.evaluate(() => smRead()); await page.waitForTimeout(300); return snap(); };
  const calc = async () => { await page.evaluate(() => smCalc()); await page.waitForTimeout(300); return snap(); };

  await page.evaluate(() => smNew()); await add(['ved.xls']); await add(['ved.xls']);
  eq('тот же файл не добавляется дважды', await page.evaluate(() => SMF.length), 1);
  const one = await read();
  eq('.xls: оборудование (одинаковые строки ведомости остаются)', one.items.length, 4);
  eq('.xls: работы по нормам, строка с номерами граф и подстроки не в счёт', one.works.length, 2);
  const two = await read();
  eq('повторное чтение: позиции', two.items, one.items); eq('повторное чтение: работы', two.works, one.works);
  const c1 = await calc(), c2 = await calc();
  eq('повторный расчёт: строки', c2.rows, c1.rows); eq('повторный расчёт: кабели', c2.cables, c1.cables); eq('повторный расчёт: итог', c2.tot, c1.tot);
  // смета по нормам: один итог на странице, в краткой смете, КП и в форме РУз
  eq('итоги совпадают', await page.evaluate(() => { const bad = []; const was = SE.params.vatMode;
    for (const m of ['in', 'none', 'add']) { SE.params.vatMode = m; const T = smTotals(SE), F = smForm(SE); const sum = T.eq + T.mat + T.work + T.nach.reduce((a, x) => a + x[1], 0);
      if (!smByForm(SE) || !T.nach.length || T.tot !== F.T.tot || Math.abs(sum - T.net) > 0.5 || Math.abs(T.vat - F.T.vat) > 1) bad.push([m, T.tot, F.T.tot, sum, T.net]); }
    SE.params.vatMode = was; return bad; }), []);
  eq('кабель без раздела не растёт', await page.evaluate(() => { SE.spec.items.push({ name: 'Кабель UTP', kind: 'cable', qty: 100, unit: 'м', sys: 'scs' }); SE.params.method = 'price'; smCalc(); const a = SE.rows.length, t = smTotals(SE).tot; smCalc(); smCalc(); return [SE.rows.length === a, smTotals(SE).tot === t, SE.spec.cables.length]; }), [true, true, 0]);

  // строки прежней версии программы (без имени файла) заменяются, добавленная вручную остаётся
  eq('старые дубли убираются при чтении', await page.evaluate(async () => { const keep = { name: 'Ручная позиция', qty: 1, unit: 'шт', kind: 'other', keep: 1, iid: 'man' };
    SE.spec.items = SE.spec.items.filter(i => i.file).flatMap(i => { const o = { ...i }; delete o.file; return [o, { ...o }]; }).concat(keep); SE.spec.works.forEach(w => delete w.file);
    await smRead(); return [SE.spec.items.length, SE.spec.works.length, SE.spec.items.some(i => i.iid === 'man')]; }), [5, 2, true]);

  // та же ведомость из PDF: столько же строк; вместе с .xls не удваивается
  for (const set of [['ved.pdf'], ['ved.xls', 'ved.pdf']]) {
    await page.evaluate(() => { smNew(); SMF = []; render(); }); await add(set);
    const a = await read(); eq(set.join('+') + ': как из .xls', [a.items.length, a.works.length], [one.items.length, one.works.length]);
    eq(set.join('+') + ': повторно', (await read()).items, a.items);
  }
  // правки в таблице и ручные строки переживают повторное чтение
  eq('правки после повторного чтения', await page.evaluate(async () => { smEdit(0, 'qty', 77); smEdit(0, 'name', 'Переименовано'); SE.spec.cables.push({ keep: 1, iid: 'k1', name: 'Ручной кабель', kind: 'utp', meters: 5, sys: 'scs' });
    await smRead(); await smRead(); return [SE.spec.items.length, SE.spec.items.filter(i => i.qty === 77 && i.name === 'Переименовано').length, SE.spec.cables.length]; }), [one.items.length, 1, 1]);

  // .doc
  await page.evaluate(() => { smNew(); SMF = []; }); await add(['spec.doc']);
  const doc = await read();
  eq('.doc: таблица', doc.items, [['Камера DS-2CD1043G2-I', 8], ['Коммутатор DS-3E0518P-E/M', 2]]);
  eq('.doc: повторно', (await read()).items, doc.items);

  // наценка этой сметы вместо общей, с коэффициентом и без
  const mk = await page.evaluate(() => { const r = () => smWithFx(() => smUsdPrice(10)); SE.params.usdRate = 10000; SE.params.bankDiv = 0; SE.params.bankPct = '0'; SE.params.markup = '';
    const a = r(); smFxSet('markup', '10'); const b = r(); SE.params.bankDiv = 0.8; const c = r(); smFxSet('markup', ''); return [a, b, c, r()]; });
  eq('наценка', mk, [100000, 110000, 137500, 125000]);

  // цена из интернета вписывается человеком и переживает пересчёт
  await calc();
  eq('цена из интернета', await page.evaluate(() => { const i = SE.rows.findIndex(r => r.sec === 'eq'); smWeb(i); document.querySelector('#smWp').value = '123000'; document.querySelector('#smWs').value = 'магазин X';
    smWebSet(i); const name = SE.rows[i].name; smCalc(); const r = SE.rows.find(x => x.sec === 'eq' && x.name === name); return [num(r.price), /магазин X/.test(r.note)]; }), [123000, true]);

  // прайс старого формата: добавляется, остальные поставщики в каталоге не пропадают
  const before = await page.evaluate(() => Object.fromEntries(Object.entries(KAT().src).map(([k, v]) => [k, v.cnt])));
  const [chooser] = await Promise.all([page.waitForEvent('filechooser'), page.evaluate(() => priceUpload(true))]);
  await chooser.setFiles(path.join(__dirname, 'fixtures', 'price.xls'));
  await page.waitForFunction(() => KAT().items.some(x => /TESTCAM-1/.test(x[2])), null, { timeout: 90000 });
  const after = await page.evaluate(() => Object.fromEntries(Object.entries(KAT().src).map(([k, v]) => [k, v.cnt])));
  eq('прежние поставщики на месте', Object.fromEntries(Object.keys(before).map(k => [k, after[k]])), before);

  // удаление сметы
  eq('удаление сметы', await page.evaluate(async () => { const id = SE.id, n = S.estimates.length; smDelete(); await Store.busy; const srv = (await (await fetch('api/all', { cache: 'no-store' })).json()).data.estimates; return [S.estimates.length === n - 1, srv.some(e => e.id === id), SE === null]; }), [true, false, true]);

  eq('ошибки на странице', errors, []);
  await browser.close();
  if (bad.length) { console.error(bad.join('\n')); process.exit(1); }
})().catch(e => { console.error(e); process.exit(1); });
