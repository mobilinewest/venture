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
    SE.questions = [{ id: 'q1', text: 't', ref: 'ii1', options: [{ label: 'l', qty: 2 }] }, { id: 'q2', text: 't2', done: 1, answer: 'a' }]; SE.notes = ['n']; SE.spec.items[0].iid = 'ii1';
    SE.plan = { cat: 'c', lay: 'l', tray: 't', backbone: 'b', sch: [{ name: 'n', cab: 'k', lan: 2, tel: 1 }], floors: [{ id: 'f1', cab: 'k', name: 'n', w: 100, h: 100, src: '', hub: { x: 1, y: 1 }, trunk: [[2, 1]], cov: [{ x: 1, y: 1, w: 9, h: 9 }], scale: 1, pts: [{ id: 'p1', iid: 'ii1', x: 5, y: 5 }] }] };
    SE.reread = { again: true, changed: [{ iid: 'ii1', name: 'n', was: 1, now: 2 }], missing: ['ii1'], added: 1 }; SE.unmerged = [{ name: 'n', qty: 1, unit: 'шт', kind: 'other', sys: 'cctv', source: 's' }]; SE.specPrev = '{}';
    SE.rows = [{ sec: 'work', name: 'Монтаж камеры', unit: 'шт', qty: 1, price: 2, code: 'c1', note: 'n' }, { sec: 'mat', name: 'Кабель', unit: 'м', qty: 3, price: 4 }];
    SE.acts = [{ n: 1, date: d, period: 'p', q: { 0: 1 }, note: 'n' }]; if (!S.estimates.some(e => e.id === 'ex')) S.estimates.push(SE);
    S.contracts.push({ id: 'kx', number: '1', date: d, supplierId: sp.id, subject: 's', amount: 5, note: 'n', status: 'active', fileName: 'f.pdf', file: 'data:application/pdf;base64,JVBERi0=', fileExt: '.pdf' });
    sp.goods = [{ kind: 'item', itemId: it.id, name: it.name, unit: 'шт', resp: 'r', phone: 'p' }]; sp.contacts = [{ dir: 'd', name: 'n', phone: 'p', post: 'x', email: 'e', tg: 't' }]; sp.bank = 'b'; sp.address = 'a';
    c.lots = [{ exch: 'xarid', proc: 'shop', lot: '1', date: d, contract: 'c' }]; c.contacts = [{ name: 'n', phone: 'p', post: 'x' }]; c.address = 'a';

    const plan = S.quotes[0].plan, dt = Object.keys(DEV);
    plan.devs = dt.slice(0, 6).map((t, i) => ({ id: 'd' + i, t, x: 2 + i * 2, y: 3, rot: 10, fov: 90, range: 8, model: 'm', itemId: '' }));
    plan.walls = [{ id: 'w1', x1: 0, y1: 0, x2: 10, y2: 0, mat: 'brick' }]; plan.ops = [{ id: 'o1', kind: 'door', x1: 1, y1: 0, x2: 2, y2: 0 }, { id: 'o2', kind: 'window', x1: 3, y1: 0, x2: 4, y2: 0 }];
    plan.labels = [{ id: 'l1', x: 4, y: 4, text: 'Зал', fs: 0.6 }]; plan.bg = { src: 'data:image/png;base64,AAAA', x: 0, y: 0, w: 20, ar: 0.5, op: 0.5 };
    // ловушка: вырывается из текста, из значения атрибута и из строки внутри onclick
    const trap = p => `z" data-inj="${p}" x="'><img data-p="${p}" src="data:,">');window.__js=1;//`;
    const SPECIAL = ['kind', 'sec', 'role', 'exch', 'proc', 'side', 'type', 'from', 'to'];
    const isDate = k => /^date$|Date$/.test(k), isId = k => k === 'id' || k.endsWith('Id');
    const poison = (o, path, depth, pass) => {
      if (Array.isArray(o)) return o.forEach((v, i) => { if (typeof v === 'string' && pass === 'strings') o[i] = v + trap(path); else if (typeof v === 'number' && pass === 'numbers') o[i] = v + trap(path); else poison(v, path, depth + 1, pass); });
      if (!o || typeof o !== 'object' || depth > 8) return;
      for (const k in o) { const v = o[k];
        if (v && typeof v === 'object') { poison(v, path + '.' + k, depth + 1, pass); continue; }
        if (isId(k) || (depth === 0 && ['type', 'status', 'pay'].includes(k))) continue;          // по ним программа выбирает, что рисовать
        const hit = pass === 'strings' ? typeof v === 'string' && !SPECIAL.includes(k) && !['status', 'pay', 'vatMode', 'dir'].includes(k) && !isDate(k)
          : pass === 'numbers' ? typeof v === 'number' : k === pass;
        if (hit) o[k] = v + trap(path + '.' + k); }
    };
    const COLLS_ALL = ['docs', 'customers', 'suppliers', 'items', 'services', 'warehouses', 'employees', 'currencies', 'quotes', 'contracts', 'estimates'];
    const pristine = JSON.stringify(S);
    const prepare = pass => {
      S = JSON.parse(pristine);
      for (const coll of COLLS_ALL) (S[coll] || []).forEach(o => poison(o, coll, 0, pass));
      if (pass === 'strings') {
        for (const k of ['company', 'inn', 'address', 'phone', 'bank', 'account', 'mfo', 'oked', 'director', 'accountant', 'currency', 'kpWarranty', 'kpDelivery', 'kpPay', 'kpQr', 'chequeFooter', 'kassaUrl', 'backupDir', 'priceDir', 'logo', 'stamp', 'sign', 'lockMin', 'kpValid', 'vat', 'catRate', 'catRateOwn', 'catBankPct', 'catMarkup']) S.settings[k] = String(S.settings[k] ?? '') + trap('settings.' + k);
        S.settings.kpPrices = { ['Камера' + trap('settings.kpPrices.key')]: 5 }; S.settings.resPrices = { ['r' + trap('settings.resPrices.key')]: { price: '1' + trap('settings.resPrices') } };
      }
      if (pass === 'numbers') poison(S.settings, 'settings', 1, pass);
      scrubAll(S);                                // так же поступает программа с данными сервера и копий
    };

    const hits = new Set();
    const collect = (where, root) => {
      root.querySelectorAll('[data-p],[data-inj]').forEach(e => hits.add(where + ' <- ' + (e.getAttribute('data-p') || e.getAttribute('data-inj'))));
      root.querySelectorAll('*').forEach(e => [...e.attributes].filter(a => a.name.startsWith('on')).forEach(a => {
        if (a.value.replace(/"(\\.|[^"\\])*"/g, '""').includes('__js=1')) hits.add(where + ' <- в обработчике ' + a.name + ': ' + a.value.slice(0, 60)); }));
    };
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
    const PASSES = ['strings', 'numbers', ...SPECIAL];
    const views = ['home', 'journal', 'jobs', 'debtors', 'act:cus', 'act:sup', 'act:both', 'act:goods', 'rep:settle', 'rep:stock', 'rep:batches', 'rep:move', 'rep:vat', 'rep:emp', 'rep:sales', 'exch', 'tgsend', 'import', 'settings', 'network', 'kp', 'kp:new', 'smeta', 'normy', 'catalog', 'users', 'account', 'contracts', 'sup:goods', 'sup:contacts', 'chat', 'ref:customers', 'ref:suppliers', 'ref:items', 'ref:services', 'ref:warehouses', 'ref:employees', 'ref:currencies'];
    const baseSkipped = [];
    for (const pass of PASSES) {
      prepare(pass); skipped.clear(); const c = S.customers[0], sp = S.suppliers[0], it = S.items[0];
      const before = hits.size;
    for (const v of views) await step('экран ' + v, () => go(v));
    rf = { from: '2000-01-01', to: '2999-01-01' };
    for (const v of views) await step('экран ' + v + ' (весь период)', () => go(v));
    for (const x of S.docs) await step('документ ' + x.type, () => editDoc(x.id));
    for (const [coll] of [['customers'], ['suppliers'], ['items'], ['services'], ['warehouses'], ['employees'], ['currencies']]) for (const x of S[coll].slice(0, 3)) await step('карточка ' + coll, () => editRef(coll, x.id));
    for (const x of S.contracts) await step('договор', () => contractEdit(x.id));
    for (const q of S.quotes) { await step('КП', () => kpOpen(q.id)); for (const n of [2, 3, 4, 5]) await step('КП шаг ' + n, () => { kpStep = n; render(); }); await step('КП печать', () => kpPrintQ(q.id));
      for (const o of [...(q.plan?.devs || []), ...(q.plan?.walls || []), ...(q.plan?.ops || []), ...(q.plan?.labels || [])]) await step('план: выбранный объект', () => { kpOpen(q.id); kpStep = 3; render(); PE.sel = o.id; peDraw(); peSide(); }); }
    await step('смета', () => smOpen('ex'));
    await step('смета печать', () => smPrint()); await step('смета ресурсы', () => smPrintRes()); await step('смета ЛРС', () => smPrintLS());
    await step('чертёж', () => { view = 'smdrw'; viewArg = SE.id; render(); }); await step('чертёж печать', () => drwPrint('')); await step('схема', () => drwSchDlg()); await step('схема печать', () => drwSchPrint());
    await step('смета формы', () => smFormDlg()); await step('смета акты', () => smActsDlg()); await step('смета акт', () => smActEdit(1)); await step('смета акт печать', () => smActPrint(1));
    await step('объектная', () => smObjDlg()); await step('объектная печать', () => smObjPrint());
    for (const x of S.docs) { await step('печать ' + x.type, () => printDoc(x.id)); await step('чек', () => printCheque(x.id)); }
    await step('акт покупателя', () => printAct('cus', c.id)); await step('акт поставщика', () => printAct('sup', sp.id));
    await step('этикетки', () => labelDlg([{ itemId: it.id, qty: 1 }])); await step('этикетки печать', () => labelPrint());
    await step('уведомление', () => { const x = { ...S.docs[0], authorId: 'other' }; notifyNew('docs', x); notifyNew('quotes', { ...S.quotes[0], authorId: 'other' }); });
    await step('телеграм', () => { TGG = { groups: [{ chat: '-1', title: 'g' + trap('tg.title'), approved: false, party: { coll: 'customers', id: c.id, name: 'n' + trap('tg.party') } }], sent: [{ ts: 1, user: 'u' + trap('tg.user'), title: 't' + trap('tg.title2'), kind: 'order', text: 'x' + trap('tg.text') }] }; for (const m of ['order', 'debt', 'bulk']) { TGX.mode = m; view = 'tgsend'; document.querySelector('#main').innerHTML = vTgSend(); collect('телеграм ' + m, document.body); } });
      if (pass === 'strings') baseSkipped.push(...skipped);
    }
    return { hits: [...hits], skipped: baseSkipped };
  });
  if (found.skipped.length) { console.log('не открылось при проверке:', found.skipped.join(' | ')); process.exitCode = 1; }
  if (found.hits.length) { console.log('разметка стала HTML в ' + found.hits.length + ' местах:\n' + [...new Map(found.hits.map(h => [h.split(' <- ')[1], h])).values()].join('\n')); process.exitCode = 1; }
  await browser.close();
})().catch(e => { console.log(e.stack.slice(0, 900)); process.exit(1); });
