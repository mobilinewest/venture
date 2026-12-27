// Смета: обрыв связи, цены из прайса по формуле, НДС «в том числе», папки заказчиков.
const { chromium } = require('playwright');
(async () => {
  const browser = await chromium.launch(), ctx = await browser.newContext({ serviceWorkers: 'block' }), page = await ctx.newPage();
  const errors = []; page.on('pageerror', e => errors.push(e.message)); page.on('dialog', d => d.accept());
  const bad = [], eq = (what, got, want) => { if (JSON.stringify(got) !== JSON.stringify(want)) bad.push(what + ': ' + JSON.stringify(got) + ' вместо ' + JSON.stringify(want)); };
  const login = async () => { await page.goto(process.argv[2]); await page.waitForSelector('#au_login, #main h1'); await page.waitForTimeout(300);
    if (await page.$('#au_login')) { await page.fill('#au_login', 'admin'); await page.fill('#au_pw', 'secret-password-1'); await page.click('#au_btn'); }
    await page.waitForFunction(() => typeof S !== 'undefined' && S && document.querySelector('#main h1')); };
  const server = () => page.evaluate(async () => (await (await fetch('api/all', { cache: 'no-store' })).json()).data.estimates || []);
  await login();

  // 1. своё сохранение не перерисовывает страницу; обрыв связи и ошибка сервера не теряют правки
  const id = await page.evaluate(async () => { S.customers.push({ id: 'cu1', name: 'ООО "Ромашка/Юг".' }); smNew(); SE.customerId = 'cu1'; SE.title = 'проверка'; smSave(); await Store.busy; return SE.id; });
  await page.evaluate(() => { window.RENDERS = 0; const r = render; render = (...a) => { RENDERS++; return r(...a); }; });
  await page.evaluate(async () => { SE.object = 'эхо'; smSave(); await Store.busy; });
  await page.waitForTimeout(1500);
  eq('своё изменение не перерисовывает', await page.evaluate(() => RENDERS), 0);
  await page.route('**/api/sync', r => r.abort());
  await page.evaluate(async id => { SE.object = 'без связи'; smSave(); await Store.busy; }, id);
  eq('обрыв: отмечено', await page.evaluate(() => [!!Store.failed, !!localStorage.getItem('vzr_unsaved_' + ME.id), Store.pending().puts.length > 0]), [true, true, true]);
  // чужое изменение, пришедшее во время обрыва, не помечает нашу правку как сохранённую
  await page.evaluate(async () => { await fetch('api/sync', { method: 'GET' }).catch(() => {}); });
  const other = await ctx.request.post(new URL('api/sync', process.argv[2]).href, { data: { puts: [{ coll: 'customers', obj: { id: 'cu2', name: 'Другой' } }], dels: [] } });
  eq('чужая запись', other.status(), 200);
  await page.waitForFunction(() => S.customers.some(c => c.id === 'cu2'), null, { timeout: 40000 });
  eq('правка всё ещё ждёт отправки', await page.evaluate(() => Store.pending().puts.map(p => p.coll)), ['estimates']);
  await page.unroute('**/api/sync');
  await page.waitForFunction(() => !Store.failed && !Store.pending().puts.length, null, { timeout: 60000 });
  eq('дошло после восстановления', (await server()).find(e => e.id === id).object, 'без связи');
  await page.route('**/api/sync', r => r.fulfill({ status: 500, contentType: 'application/json', body: '{"error":"x"}' }));
  await page.evaluate(async () => { SE.object = 'ошибка 500'; smSave(); await Store.busy; });
  eq('ошибка сервера не считается сохранением', await page.evaluate(() => [!!Store.failed, Store.pending().puts.length]), [true, 1]);
  // окно закрыли, не дождавшись: при следующем запуске правка восстанавливается
  await page.unroute('**/api/sync'); await page.route('**/api/sync', r => r.abort());
  page.removeAllListeners('dialog'); page.on('dialog', d => d.accept());
  await page.evaluate(() => clearTimeout(Store.retryT));
  await page.unroute('**/api/sync'); await page.evaluate(() => { Store.failed = ''; Store.busy = null; });
  await login();
  await page.waitForFunction(() => !Store.pending().puts.length && !Store.busy, null, { timeout: 30000 });
  eq('восстановлено из копии', (await server()).find(e => e.id === id).object, 'ошибка 500');

  // 2. цены из прайса по формуле
  const out = await page.evaluate(async id => {
    const bad = [], eq = (what, got, want) => { if (JSON.stringify(got) !== JSON.stringify(want)) bad.push(what + ': ' + JSON.stringify(got) + ' вместо ' + JSON.stringify(want)); };
    window.KATALOG = { date: '01.12.2026', rate: 12500, src: {}, cats: ['c'], imgs: [], items: [
      ['AGE', 0, 'Камера DS-2CD1043G0E', 50, null, '', '', null], ['AGE', 0, 'Кабель UTP 5 кат. 4*2*0,5 305 метр', 35, 437500, '', '', null],
      ['AGE', 0, 'Штекер RJ-45 (в коробке 100шт)', 2.5, 31250, '', '', null], ['AGE', 0, 'Гофрированный шланг 16', 6.2, 77500, '', '', null],
      ['AGE', 0, 'Коммутатор ABC-24P', 23, 360000, '', '', null] ] };
    catNames = null; catIdx = null;
    Object.assign(S.settings, { catRateOwn: 12000, catBankPct: 0, catMarkup: 0, smLinks: {} });
    S.items.push({ id: 'it1', name: 'Коммутатор ABC-24P', salePrice: 999000, unit: 'шт' });
    smOpen(id); eq('упаковки', [smPack(KATALOG.items[1][2], 'м'), smPack(KATALOG.items[2][2], 'шт'), smPack(KATALOG.items[3][2], 'м'), smPack('Кабель 3х2,5 100м', 'м')], [305, 100, null, 100]);
    SE.spec.items = [{ name: 'Камера DS-2CD1043G0E', qty: 2, unit: 'шт', kind: 'camera' }, { name: 'Коммутатор ABC-24P', qty: 1, unit: 'шт', kind: 'switch' }, { name: 'Прибор без цены', qty: 1, unit: 'шт', kind: 'other' }];
    SE.rows = []; smCalc(); smFxSet('usdRate', '13000'); smFxSet('bankDiv', '0,8');
    const row = n => SE.rows.find(r => r.name.includes(n)), at = () => SE.rows.indexOf(row(n));
    eq('камера 50 $', row('DS-2CD').price, 812500); eq('долларовая цена важнее справочника и суммы', row('ABC-24P').price, 373800);
    const rj = () => SE.rows.find(r => r.key === 'm_rj'), utp = () => SE.rows.find(r => r.key === 'm_utp');
    smPickSet(SE.rows.indexOf(utp()), 1); smPickSet(SE.rows.indexOf(rj()), 2);
    eq('кабель за метр', utp().price, Math.ceil(35 * 13000 / 0.8 / 305)); eq('разъём за штуку', rj().price, Math.ceil(2.5 * 13000 / 0.8 / 100));
    smPrice(SE.rows.indexOf(row('без цены')), '10$'); eq('цена в долларах', row('без цены').price, 162500);
    const clip = () => SE.rows.find(r => r.key === 'm_box'); smPrice(SE.rows.indexOf(clip()), '17 000');
    smFxSet('bankDiv', '0,7');
    eq('после смены коэффициента', [row('DS-2CD').price, utp().price, rj().price, row('без цены').price, clip().price], [928600, Math.ceil(35 * 13000 / 0.7 / 305), Math.ceil(2.5 * 13000 / 0.7 / 100), 185800, 17000]);
    smCalc();
    eq('пересчёт сметы не сбрасывает выбранное и введённое', [utp().price, rj().price, row('без цены').price, clip().price], [Math.ceil(35 * 13000 / 0.7 / 305), Math.ceil(2.5 * 13000 / 0.7 / 100), 185800, 17000]);
    eq('привязка материала запомнена', S.settings.smLinks.m_utp.pack, 305);
    await Store.busy;
    scrubAll({ estimates: [SE] }); eq('привязка переживает чтение с сервера', [utp().cat.title, smCatItem(utp().cat)[3]], [KATALOG.items[1][2], 35]);

    // 3. НДС: «в том числе» не начисляется второй раз
    const rows = JSON.parse(JSON.stringify(SE.rows)); SE.rows = [{ sec: 'eq', sys: 'cctv', name: 'Прибор', unit: 'шт', qty: 1, price: 1000000, src: 'manual' }];
    const run = m => { SE.params.vatMode = m; const F = smForm(SE); return [F.T.tot, F.T.vat, F.T.noVat]; };
    const none = run('none'), add = run('add'), inn = run('in');
    eq('в том числе: итог как без начисления', inn[0], none[0]); eq('выделен из итога', inn[1], Math.round(none[0] * 12 / 112)); eq('без НДС + НДС', inn[1] + inn[2], inn[0]);
    eq('сверху', add[0], none[0] + Math.round(none[0] * 0.12));
    eq('на экране', [smTotals(SE).tot, smTotals(SE).vat], [1000000, Math.round(1000000 * 12 / 112)]);
    SMOBJ.sel = [SE.id]; const o = smObjData(); eq('объектная: не больше локальной', [o.tot - inn[0] <= 1 && inn[0] - o.tot <= 1, o.smr + o.eq + o.ins], [true, o.noVat]);
    let sheet = JSON.stringify(smSheetLS(SE, smForm(SE))); eq('в Excel', [sheet.includes('В ТОМ ЧИСЛЕ НДС'), sheet.includes('ВСЕГО С НДС')], [true, false]);
    smToKp(); eq('КП', [Q.vatMode, kpTot(Q).tot], ['incl', 1000000]);
    nav('smedit', SE.id); SE.rows = rows; SE.params.vatMode = 'none'; smSave(); await Store.busy;

    // 4. папка «Сметы» → папка заказчика; прежний файл не затирается
    const root = await navigator.storage.getDirectory(); window.showDirectoryPicker = async () => root; SMDIR = null;
    await smXlsx(1); await smXlsx(1);
    const base = await root.getDirectoryHandle('Сметы'), who = await base.getDirectoryHandle('ООО Ромашка Юг'), names = [];
    for await (const n of who.keys()) names.push(n);
    eq('файлы у заказчика', names.sort(), [`Smeta_${SE.number} (2).xlsx`, `Smeta_${SE.number}.xlsx`].sort());
    const n = S.estimates.length; smCopy(SE.id); eq('копия', [S.estimates.length, SE.number !== S.estimates[n - 1].number], [n + 1, true]);
    nav('smeta'); eq('фильтр по заказчику', !!document.querySelector('#smCusF option[value="cu1"]'), true);
    return bad;
  }, id);
  bad.push(...out);
  if (bad.length || errors.length) { console.log(bad.join('\n'), errors.join('\n')); process.exit(1); }
  console.log('OK'); await browser.close();
})().catch(e => { console.log('FAIL', e.message); process.exit(1); });
