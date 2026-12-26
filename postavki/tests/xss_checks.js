// Разметка-ловушка во всех текстовых полях: ни на одном экране, в диалоге и печатной форме она не должна стать HTML.
const { chromium } = require('playwright');
const url = process.argv[2];
(async () => {
  const browser = await chromium.launch(), page = await (await browser.newContext({ serviceWorkers: 'block' })).newPage();
  const errors = []; page.on('pageerror', e => errors.push(e.message)); page.on('dialog', d => d.dismiss());
  await page.goto(url);
  await page.waitForSelector('#au_login'); await page.waitForTimeout(300);
  await page.fill('#au_login', 'admin'); await page.fill('#au_pw', 'secret-password-1'); await page.click('#au_btn');
  await page.waitForFunction(() => typeof S !== 'undefined' && S && document.querySelector('#main h1'));
  const found = await page.evaluate(async () => {
    Store.polling = false; Store.gen++; Store.save = async () => true;       // ничего не отправлять на сервер
    if (!S.docs.length) loadDemo();
    const d = today(), c = S.customers[0], sp = S.suppliers[0], it = S.items[0], sv = S.services[0];
    S.quotes.push({ id: 'qx', number: 'КП-9', date: d, customerId: c.id, title: 't', status: 'draft', note: 'n', intro: 'i', terms: 't', eq: [{ name: 'Камера', qty: 1, unit: 'шт', price: 10, desc: 'd', img: '' }], works: [{ name: 'Монтаж', qty: 1, unit: 'усл', price: 5 }], opt: [{ name: 'o', qty: 1, unit: 'шт', price: 1 }], plan: blankPlan(), kpis: [{ v: '1', t: 'a' }, { v: '2', t: 'b' }] });
    smNew(); SE.id = 'ex'; SE.number = 'СМ-9'; SE.customerId = c.id; SE.object = 'o'; SE.spec.items = [{ name: 'Камера IP', qty: 2, unit: 'шт', kind: 'camera', sec: 's' }];
    SE.rows = [{ sec: 'work', name: 'Монтаж камеры', unit: 'шт', qty: 1, price: 2, code: 'c1', note: 'n' }, { sec: 'mat', name: 'Кабель', unit: 'м', qty: 3, price: 4 }];
    SE.acts = [{ n: 1, date: d, period: 'p', q: { 0: 1 }, note: 'n' }]; if (!S.estimates.some(e => e.id === 'ex')) S.estimates.push(SE);
    S.contracts.push({ id: 'kx', number: '1', date: d, supplierId: sp.id, subject: 's', amount: 5, note: 'n', status: 'active', fileName: 'f.pdf', file: 'data:application/pdf;base64,JVBERi0=', fileExt: '.pdf' });
    sp.goods = [{ kind: 'item', itemId: it.id, name: it.name, unit: 'шт', resp: 'r', phone: 'p' }]; sp.contacts = [{ dir: 'd', name: 'n', phone: 'p', post: 'x', email: 'e', tg: 't' }]; sp.bank = 'b'; sp.address = 'a';
    c.lots = [{ exch: 'xarid', proc: 'shop', lot: '1', date: d, contract: 'c' }]; c.contacts = [{ name: 'n', phone: 'p', post: 'x' }]; c.address = 'a';

    // ловушка: вырывается и из текста, и из значения атрибута
    const skip = new Set(['id', 'type', 'status', 'pay', 'vatMode', 'dir', 'kind', 'sec', 'role', 'exch', 'proc', 'side']);
    const trap = p => `z" data-inj="${p}" x="'><img data-p="${p}" src="data:,">`;
    const poison = (o, path, depth) => {
      if (Array.isArray(o)) return o.forEach((v, i) => { if (typeof v === 'string') o[i] = v + trap(path); else poison(v, path, depth + 1); });
      if (!o || typeof o !== 'object' || depth > 8) return;
      for (const k in o) { const v = o[k];
        if (typeof v === 'object') poison(v, path + '.' + k, depth + 1);
        else if (!skip.has(k) && !k.endsWith('Id') && !/^(date|from|to)$|Date$/.test(k)) { if (typeof v === 'string' || ['qty', 'price', 'amount', 'rate', 'vatRate', 'minQty', 'priceCash', 'priceBank', 'salePrice'].includes(k)) o[k] = String(v ?? '') + trap(path + '.' + k); } }
    };
    for (const coll of ['docs', 'customers', 'suppliers', 'items', 'services', 'warehouses', 'employees', 'currencies', 'quotes', 'contracts', 'estimates']) (S[coll] || []).forEach(o => poison(o, coll, 0));
    for (const k of ['company', 'inn', 'address', 'phone', 'bank', 'account', 'mfo', 'oked', 'director', 'accountant', 'currency', 'kpWarranty', 'kpDelivery', 'kpPay', 'kpQr', 'chequeFooter', 'kassaUrl', 'backupDir', 'priceDir', 'logo', 'stamp', 'sign', 'lockMin', 'kpValid', 'vat']) S.settings[k] = String(S.settings[k] ?? '') + trap('settings.' + k);
    S.settings.kpPrices = { ['Камера' + trap('settings.kpPrices.key')]: 5 }; S.settings.resPrices = { ['r' + trap('settings.resPrices.key')]: { price: '1' + trap('settings.resPrices') } };
    scrubAll(S);                                  // так же поступает программа с данными сервера и копий

    const hits = new Set();
    const collect = (where, root) => root.querySelectorAll('[data-p],[data-inj]').forEach(e => hits.add(where + ' <- ' + (e.getAttribute('data-p') || e.getAttribute('data-inj'))));
    const printed = [];
    window.open = () => ({ document: { write: h => printed.push(h), close() {} }, focus() {}, print() {}, close() {}, location: {} });
    window.confirm = () => false; window.prompt = () => null;
    const skipped = new Set();
    const step = async (where, fn) => {
      try { document.querySelector('#main').innerHTML = ''; await fn(); await new Promise(r => setTimeout(r, 30)); }
      catch (e) { skipped.add(where + ': ' + e.message.slice(0, 80)); }
      collect(where, document.body);
      printed.splice(0).forEach(h => collect(where + ' (печать)', new DOMParser().parseFromString(h, 'text/html')));
      if (document.querySelector('#dlg').open) closeDlg();
    };
    window.go = v => { nav(v); if (v !== 'ai' && !v.startsWith('new:') && !document.querySelector('#main h1')) throw new Error('пустой экран'); };
    const views = ['home', 'journal', 'jobs', 'debtors', 'act:cus', 'act:sup', 'act:both', 'act:goods', 'rep:settle', 'rep:stock', 'rep:batches', 'rep:move', 'rep:vat', 'rep:emp', 'rep:sales', 'exch', 'tgsend', 'import', 'settings', 'network', 'kp', 'kp:new', 'smeta', 'normy', 'catalog', 'users', 'account', 'contracts', 'sup:goods', 'sup:contacts', 'chat', 'ref:customers', 'ref:suppliers', 'ref:items', 'ref:services', 'ref:warehouses', 'ref:employees', 'ref:currencies'];
    for (const v of views) await step('экран ' + v, () => go(v));
    rf = { from: '2000-01-01', to: '2999-01-01' };
    for (const v of views) await step('экран ' + v + ' (весь период)', () => go(v));
    for (const x of S.docs) await step('документ ' + x.type, () => editDoc(x.id));
    for (const [coll] of [['customers'], ['suppliers'], ['items'], ['services'], ['warehouses'], ['employees'], ['currencies']]) for (const x of S[coll].slice(0, 3)) await step('карточка ' + coll, () => editRef(coll, x.id));
    for (const x of S.contracts) await step('договор', () => contractEdit(x.id));
    for (const q of S.quotes) { await step('КП', () => kpOpen(q.id)); for (const n of [2, 3, 4, 5]) await step('КП шаг ' + n, () => { kpStep = n; render(); }); await step('КП печать', () => kpPrintQ(q.id)); }
    await step('смета', () => smOpen('ex'));
    await step('смета печать', () => smPrint()); await step('смета ресурсы', () => smPrintRes()); await step('смета ЛРС', () => smPrintLS());
    await step('смета формы', () => smFormDlg()); await step('смета акты', () => smActsDlg()); await step('смета акт', () => smActEdit(1)); await step('смета акт печать', () => smActPrint(1));
    await step('объектная', () => smObjDlg()); await step('объектная печать', () => smObjPrint());
    for (const x of S.docs) { await step('печать ' + x.type, () => printDoc(x.id)); await step('чек', () => printCheque(x.id)); }
    await step('акт покупателя', () => printAct('cus', c.id)); await step('акт поставщика', () => printAct('sup', sp.id));
    await step('этикетки', () => labelDlg([{ itemId: it.id, qty: 1 }])); await step('этикетки печать', () => labelPrint());
    await step('уведомление', () => { const x = { ...S.docs[0], authorId: 'other' }; notifyNew('docs', x); notifyNew('quotes', { ...S.quotes[0], authorId: 'other' }); });
    await step('телеграм', () => { TGG = { groups: [{ chat: '-1', title: 'g' + trap('tg.title'), approved: false, party: { coll: 'customers', id: c.id, name: 'n' + trap('tg.party') } }], sent: [{ ts: 1, user: 'u' + trap('tg.user'), title: 't' + trap('tg.title2'), kind: 'order', text: 'x' + trap('tg.text') }] }; for (const m of ['order', 'debt', 'bulk']) { TGX.mode = m; view = 'tgsend'; document.querySelector('#main').innerHTML = vTgSend(); collect('телеграм ' + m, document.body); } });
    return { hits: [...hits], skipped: [...skipped], count: views.length };
  });
  console.log('не выполнено:', found.skipped.join(' | '));
  if (found.hits.length) { console.log('разметка стала HTML в ' + found.hits.length + ' местах:\n' + found.hits.join('\n')); process.exitCode = 1; }
  await browser.close();
})().catch(e => { console.log(e.stack.slice(0, 900)); process.exit(1); });
