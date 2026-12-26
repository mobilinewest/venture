// Проверки программы в браузере. Запускает test_app.py: node app_checks.js <адрес сервера>
const { chromium } = require('playwright');
const assert = require('assert');
(async () => {
  const browser = await chromium.launch();
  const page = await (await browser.newContext()).newPage();
  const errors = []; page.on('pageerror', e => errors.push(e.message)); page.on('dialog', d => d.accept());
  await page.goto(process.argv[2]);
  await page.waitForSelector('#au_login'); await page.waitForTimeout(300);
  await page.fill('#au_login', 'admin'); await page.fill('#au_pw', 'secret-password-1'); await page.click('#au_btn');
  await page.waitForFunction(() => window.NORMY && typeof S !== 'undefined' && S && $('#auth').style.display !== 'flex');
  const r = await page.evaluate(() => {
    const out = {};
    out.norms = Object.keys(NORMY.n).length;
    out.sys = [smSysDetect('ОПС_КСПВ'), smSysDetect('СКС этаж'), smSysDetect('Видеонаблюдение'), smSysDetect('ВКС зал')];
    /* расчёт пожарной сигнализации по ШНК 2.04.09-21 */
    const aps = o => { const x = apsRoom({ type: 'smoke', ceil: 'flat', h: 3, ...o }); return x.err ? 'отказ' : x.n; };
    out.aps = [aps({ area: 20 }), aps({ area: 20, one: true }), aps({ len: 30, wid: 2 }), aps({ len: 10, wid: 10, type: 'heat' }), aps({ area: 20, h: 13 })];
    /* отбор позиций по профилю фирмы */
    S.settings.smProfile = {};
    const items = names => { smNew(); SE.spec.items = names.map(name => ({ name, qty: 1, unit: 'шт', kind: smKind(name) })); smProfileFilter(SE, {}); return SE; };
    out.lost = (items(['IP-камера', 'Сервер Dell', 'МФУ Canon', 'Роутер TP-Link', 'Извещатель пожарный дымовой', 'Громкоговоритель настенный',
      'ИБП 1500 ВА, 6 розеток евро 220В', 'Видеокамера с ИК-прожектором', 'Коробка монтажная', 'Терминал доступа Face ID']).spec.skipped || []).map(x => x.o.name);
    out.leaked = items(['Приточная камера П1', 'Кран пожарный ПК-1', 'Кабель ВВГнг 3х2,5', 'Радиатор', 'Светильник LED', 'Водонагреватель накопительный',
      'Плита перекрытия ПК 60-12', 'Газовая колонка', 'Труба ПНД водопроводная']).spec.items.map(i => i.name);
    const rows = [['№', 'Наименование', 'Ед.', 'Кол-во'], ['Отопление'], ['1', 'Камера А', 'шт', '1'], ['Слаботочные системы'], ['2', 'Камера Б', 'шт', '1'],
      ['Лифты'], ['3', 'Лебедка', 'шт', '1'], ['СКС'], ['4', 'Модуль В', 'шт', '1']];
    out.sections = [() => smFromTables([{ rows }]), () => pdfSpecItems(rows.slice(1))].map(run => { smNew(); run(); smProfileFilter(SE, {}); return SE.spec.items.map(i => i.name); });
    smNew(); SE.spec.items.push({ name: 'Ручная строка', qty: 1, unit: 'шт', kind: 'other' });
    const before = smCounts(SE); smFromTables([{ rows: [rows[0], ['1', 'Извещатель дымовой', 'шт', '3']] }]); smProfileFilter(SE, before);
    out.toggle = [SE.spec.items.length]; smProfSet('ops', false); out.toggle.push(SE.spec.items.length); smProfSet('ops', true); out.toggle.push(SE.spec.items.length);
    S.settings.smProfile = {};
    /* смета считается целиком */
    smNew(); apsAdd(); apsSet(0, 'len', '30'); apsSet(0, 'wid', '2'); SE.apsMcp = 2; apsApply(); apsApply(); smCalc();
    out.spec = SE.spec.items.map(i => i.qty); out.estimate = SE.rows.some(x => x.sec === 'work') && SE.rows.some(x => x.sec === 'mat');
    for (const v of ['home', 'smeta', 'normy', 'catalog']) nav(v);
    return out;
  });
  assert.ok(r.norms >= 1919, 'нормы: ' + r.norms);
  assert.deepStrictEqual(r.sys, ['ops', 'scs', 'cctv', 'vks']);
  assert.deepStrictEqual(r.aps, [2, 1, 4, 4, 'отказ']);
  assert.deepStrictEqual(r.lost, [], 'наши позиции пропущены');
  assert.deepStrictEqual(r.leaked, [], 'чужие позиции прошли');
  assert.deepStrictEqual(r.sections, [['Камера Б', 'Модуль В'], ['Камера Б', 'Модуль В']]);
  assert.deepStrictEqual(r.toggle, [2, 1, 2]);
  assert.deepStrictEqual(r.spec, [4, 2]);
  assert.ok(r.estimate, 'в смете нет работ или материалов');
  /* кнопка «Внести цены вручную» */
  await page.evaluate(() => nav('catalog'));
  await page.click('button:has-text("Внести цены вручную")');
  await page.fill('#pmSrc', 'UI'); await page.fill('#pmText', 'DS-UI-TEST-1 35$'); await page.click('#dlg button:has-text("Сохранить")');
  await page.waitForFunction(() => smPriceFor('DS-UI-TEST-1').p > 0, null, { timeout: 15000 });
  assert.deepStrictEqual(errors, [], 'ошибки на странице');
  console.log('проверки в браузере пройдены');
  await browser.close();
})().catch(e => { console.error(e.message || e); process.exit(1); });
