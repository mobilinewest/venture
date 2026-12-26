// Цены из прайса: свой курс, надбавка за безнал, наценка.
const { chromium } = require('playwright');
(async () => {
  const browser = await chromium.launch(), page = await (await browser.newContext({ serviceWorkers: 'block' })).newPage();
  const errors = []; page.on('pageerror', e => errors.push(e.message)); page.on('dialog', d => d.accept());
  await page.goto(process.argv[2]); await page.waitForSelector('#au_login'); await page.waitForTimeout(300);
  await page.fill('#au_login', 'admin'); await page.fill('#au_pw', 'secret-password-1'); await page.click('#au_btn');
  await page.waitForFunction(() => typeof S !== 'undefined' && S && document.querySelector('#main h1'));
  const bad = await page.evaluate(async () => {
    Store.polling = false; Store.gen++; Store.save = async () => true;
    const bad = [], eq = (what, got, want) => { if (JSON.stringify(got) !== JSON.stringify(want)) bad.push(what + ': ' + JSON.stringify(got) + ' вместо ' + JSON.stringify(want)); };
    window.KATALOG = { date: '01.12.2026', rate: 12500, src: { KSS: { n: 'KSS', cnt: 1 }, AGE: { n: 'AGE', cnt: 3 }, DARIAN: { n: 'DARIAN', cnt: 1 } }, cats: ['c'], imgs: [], items: [
      ['KSS', 0, 'Камера K', 10, 125000, '', '', null], ['DARIAN', 0, 'Камера D', 10, null, '', '', null],
      ['AGE', 0, 'Ноутбук A', 10, 160000, '', '', null], ['AGE', 0, 'Кабель U', null, 5000, '', '', null] ] };
    const R = KATALOG.items; Object.assign(S.settings, { catRate: 12000, catRateOwn: 13000, catBankPct: 10, catMarkup: 20 });
    eq('KSS', [catCash(R[0]), catCost(R[0]), catPrice(R[0])], [130000, 143000, 171600]);
    eq('только доллары', [catCash(R[1]), catCost(R[1])], [130000, 143000]);
    eq('своя цена в сумах', [catCash(R[2]), catCost(R[2]), catPrice(R[2])], [0, 160000, 192000]);
    eq('только сумы', [catCash(R[3]), catCost(R[3])], [0, 5000]);
    S.settings.catRateOwn = ''; eq('пустой курс — ЦБ', catRate(), 12000); S.settings.catRateOwn = 13000;
    const [it] = catItem(1); eq('номенклатура', [it.priceCash, it.priceBank, it.salePrice], [130000, 143000, 171600]);
    S.suppliers.push({ id: 's1', name: 'D', priceSrc: 'DARIAN' });
    for (const [pay, want] of [['cash', 130000], ['bank', 143000]]) { D = { type: 'receipt', pay, supplierId: 's1', lines: [] }; window.renderDoc = () => {}; catToDoc(1, 2); eq('приход ' + pay, D.lines[0].price, want); }
    D = null; S.settings.catBankPct = 0; const diff = priceDiff().find(x => x.it === it); eq('обновление цен', [diff.cash, diff.cost], [130000, 130000]);
    nav('catalog'); const i = document.querySelector('#ptBank'); i.value = '15'; i.onchange(); eq('поле на экране', S.settings.catBankPct, 15);
    eq('колонки', document.querySelector('#catRes').textContent.includes('149 500'.replace(' ', '\u00a0')) || /149.500/.test(document.querySelector('#catRes').textContent), true);
    // смета: свой курс и процент, строки пересчитываются, справочник не меняется
    Object.assign(S.settings, { catRateOwn: 13000, catBankPct: 10, catMarkup: 0 });
    smNew(); nav('smedit', SE.id); eq('поля в смете', [!!document.querySelector('#smRate'), !!document.querySelector('#smBank')], [true, true]);
    SE.rows = [{ sec: 'eq', key: 'eq', src: 'auto', name: 'Камера D', unit: 'шт', qty: 3, price: 171600 }, { sec: 'eq', key: 'eq', src: 'manual', name: 'Камера D', unit: 'шт', qty: 1, price: 5 },
      { sec: 'eq', key: 'eq', src: 'auto', name: 'Камера D', unit: 'шт', qty: 1, price: 7, note: 'из проекта' }];
    const type = (id, v) => { const e = document.querySelector(id); e.value = v; e.onchange(); };
    type('#smRate', '14000'); type('#smBank', '20');
    eq('цены сметы', SE.rows.map(r => r.price), [168000, 5, 7]); eq('подбор по курсу сметы', smPriceFor('Камера D').p, 168000);
    eq('общий курс и справочник не тронуты', [catRate(), catBank(), it.priceBank], [13000, 10, 143000]);
    type('#smBank', '0'); eq('нулевой процент', SE.rows[0].price, 140000);
    // формула: $ × курс ÷ коэффициент; общая наценка сверху не добавляется
    type('#smRate', '13000'); S.settings.catMarkup = 20; [...document.querySelectorAll('.smdiv')].find(b => b.textContent === '0,80').click();
    KATALOG.items.push(['DARIAN', 0, 'Точка F', 50, null, '', '', null]); catIdx = catNames = null;
    eq('50 $ × 13000 ÷ 0,80', smPriceFor('Точка F').p, 812500); eq('строка сметы', SE.rows[0].price, 162500);
    eq('процент отключён', document.querySelector('#smBank').disabled, true); eq('пример', /812.500/.test(document.querySelector('#main').textContent), true);
    type('#smDiv', '0,75'); eq('вручную', smPriceFor('Точка F').p, 866700);
    type('#smDiv', '70'); eq('70 = 0,70', SE.params.bankDiv, 0.7);
    type('#smDiv', '0'); eq('ноль не принят', SE.params.bankDiv, 0.7);
    [...document.querySelectorAll('button.sm')].find(b => b.textContent === 'без коэф.').click(); eq('без коэффициента', [SE.params.bankDiv, document.querySelector('#smBank').disabled], ['', false]);
    S.settings.catMarkup = 0;
    type('#smRate', ''); type('#smBank', ''); eq('без своих значений — справочник', smPriceFor('Камера D').p, it.salePrice);
    return bad;
  });
  if (bad.length || errors.length) { console.log([...bad, ...errors].join('\n')); process.exitCode = 1; }
  await browser.close();
})().catch(e => { console.log(e.stack.slice(0, 900)); process.exit(1); });
