// Программа под каждой ролью: экраны открываются без ошибок, остатки совпадают, сохранение не портит чужие поля.
const { chromium } = require('playwright');
const url = process.argv[2], PW = 'worker-password-1', ADMIN = 'secret-password-1';
const fail = m => { console.log(m); process.exitCode = 1; };
const VIEWS = ['home','journal','jobs','debtors','act:cus','act:sup','act:both','act:goods','rep:settle','rep:stock','rep:batches','rep:move','rep:vat','rep:emp','rep:sales',
  'exch','tgsend','import','settings','network','kp','kp:new','smeta','normy','catalog','users','account','contracts','sup:goods','sup:contacts','chat',
  'ref:customers','ref:suppliers','ref:items','ref:services','ref:warehouses','ref:employees','ref:currencies'];

async function open(browser, login, pw, errors) {
  const page = await (await browser.newContext({ serviceWorkers: 'block' })).newPage();
  page.on('pageerror', e => errors.push(login + ': ' + e.message));
  page.on('dialog', d => d.accept());
  await page.goto(url);
  await page.waitForTimeout(300);   // форма сама ставит курсор в поле логина через 30 мс
  await page.fill('#au_login', login); await page.fill('#au_pw', pw); await page.click('#au_btn');
  await page.waitForFunction(() => typeof S !== 'undefined' && S && document.querySelector('#main h1')).catch(async e => { console.log('не открылась программа для ' + login, errors, await page.evaluate(() => [typeof S, S ? 1 : 0, document.querySelector('#main')?.innerHTML.slice(0, 200), document.querySelector('#au_err')?.textContent])); throw e; });
  return page;
}
const balances = page => page.evaluate(() => JSON.stringify(Object.entries(stock()).map(([k, v]) => [k, v.good, v.defect]).sort()));

(async () => {
  const browser = await chromium.launch(), errors = [];
  const admin = await open(browser, 'admin', ADMIN, errors);
  await admin.evaluate(async () => { loadDemo(); S.settings.backupDir = 'KEEP-ME'; S.quotes.push({ id: 'qq1', number: 'КП-1', date: today(), eq: [], works: [], opt: [] }); await save(); });
  for (const role of ['manager', 'storekeeper', 'employee']) {
    const r = await admin.evaluate(async ([login, password]) => (await fetch('api/users', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ login, role: login, password }) })).status, [role, PW]);
    if (r !== 200) fail('не создан пользователь ' + role + ' ' + r);
  }
  const before = await admin.evaluate(() => JSON.stringify([S.docs, S.items, S.customers, S.suppliers, S.settings.backupDir].map(x => x)));
  const want = await balances(admin);
  if (want === '[]') fail('нет остатков в примере');

  for (const login of ['manager', 'storekeeper', 'employee']) {
    const page = await open(browser, login, PW, errors);
    if (await balances(page) !== want) fail(login + ': остатки отличаются от администратора');
    const walk = await page.evaluate(views => { const bad = [], shown = [];
      for (const v of views) { try { document.querySelector('#main').innerHTML = ''; nav(v); if (!document.querySelector('#main h1')) bad.push(v + ': пустой экран'); else if (view === v) shown.push(v); }
        catch (e) { bad.push(v + ': ' + e.message); } }
      return { bad, shown }; }, VIEWS);
    if (walk.bad.length) fail(login + ': ' + walk.bad.join('; '));
    if (walk.shown.length < (login === 'manager' ? 30 : 8)) fail(login + ': открылось слишком мало экранов: ' + walk.shown.length);
    await page.waitForTimeout(400);
    // открыть каждый документ, который видно в журнале
    await page.evaluate(() => S.docs.forEach(d => { try { editDoc(d.id); closeDlg(); } catch (e) { setTimeout(() => { throw new Error('editDoc ' + d.type + ': ' + e.message); }); } }));
    // обычное сохранение после загрузки не должно отклоняться сервером
    const ok = await page.evaluate(async () => await save());
    if (ok === false) fail(login + ': сохранение без изменений отклонено: ' + await page.evaluate(() => document.querySelector('#toast')?.textContent));
  }
  // сотрудник меняет то, что ему можно
  const emp = await open(browser, 'employee', PW, errors);
  const edited = await emp.evaluate(async () => { const c = S.customers[0]; c.phone = '+998 00 000-00-00';
    const d = { id: uid(), created: Date.now(), type: 'service', number: nextNum('service'), date: today(), customerId: c.id, pay: 'bank', status: 'accepted', works: [], materials: [], vatMode: 'incl', vatRate: 12, whId: 'wh_main' };
    S.docs.push(d); return { ok: await save(), id: c.id }; });
  if (edited.ok === false) fail('сотрудник не смог сохранить своё');
  await admin.reload(); await admin.waitForFunction(() => typeof S !== 'undefined' && S && S.docs.length);
  const after = await admin.evaluate(() => JSON.stringify([S.docs, S.items, S.customers, S.suppliers, S.settings.backupDir]));
  const a = JSON.parse(before), b = JSON.parse(after);
  if (b[4] !== 'KEEP-ME') fail('пропала настройка сервера');
  if (b[0].length !== a[0].length + 1) fail('число документов ' + a[0].length + ' -> ' + b[0].length);
  for (const d of a[0]) { const n = b[0].find(x => x.id === d.id); if (JSON.stringify(n) !== JSON.stringify(d)) fail('изменился документ ' + d.number); }
  for (const i of [1, 3]) if (JSON.stringify(a[i]) !== JSON.stringify(b[i])) fail('изменились справочники ' + i);
  if (b[2].find(c => c.id === edited.id).phone !== '+998 00 000-00-00') fail('изменение сотрудника не дошло');

  // блокировка экрана: F5 не открывает программу, повторный вход того же человека не теряет несохранённое
  const page = await open(browser, 'manager', PW, errors);
  const lock = () => page.evaluate(() => { lastAct = 0; S.settings.lockMin = 1; });
  await lock(); await page.waitForSelector('#auth #au_pw', { timeout: 45000 });
  await page.evaluate(() => { S.customers[0].phone = 'после блокировки'; });
  // порядок записей у двух вкладок может различаться — сверяем по id
  const colleague = await admin.evaluate(async () => { S.customers[1].phone = 'коллега изменил'; await save(); return S.customers[1].id; });
  await page.waitForTimeout(1500);
  await page.fill('#au_pw', PW); await page.click('#au_btn');
  await page.waitForFunction(() => document.querySelector('#auth').style.display === 'none');
  await page.waitForTimeout(1500);
  if (await admin.evaluate(async () => (await (await fetch('api/all')).json()).data.customers.every(c => c.phone !== 'после блокировки'))) fail('после разблокировки изменения потерялись');
  if (await page.evaluate(id => S.customers.find(c => c.id === id)?.phone, colleague) !== 'коллега изменил') fail('после разблокировки не пришло изменение коллеги');
  // отказ сервера по содержимому не выбрасывает введённое
  const kept = await page.evaluate(async () => { S.customers[0].lots = [{ date: '<b>', lot: 'x' }]; S.customers[0].note = 'не потерять'; const ok = await save(); return [ok, S.customers[0].note]; });
  if (kept[0] !== false || kept[1] !== 'не потерять') fail('отказ по содержимому потерял изменения: ' + kept);
  await page.evaluate(async () => { S.customers[0].lots = []; await save(); });
  await lock(); await page.waitForSelector('#auth #au_pw', { timeout: 45000 }); await page.reload();
  await page.waitForSelector('#au_login'); if (await page.evaluate(() => typeof S !== 'undefined' && !!S)) fail('после F5 на заблокированном экране программа открылась');

  // старые «заражённые» записи из базы не выполняются
  const clean = await admin.evaluate(() => { window.__x = 0;
    const o = scrubAll({ docs: [{ id: '"><img src=x onerror=window.__x=1>', number: '<img src=x onerror=window.__x=1>', date: '"><b>', type: 'service' }],
      contracts: [{ id: 'k', file: 'javascript:alert(1)' }], settings: {} });
    return /[<>"]/.test(o.docs[0].id + o.docs[0].number + o.docs[0].date) || o.contracts[0].file !== ''; });
  if (clean) fail('очистка старых данных не сработала');

  if (errors.length) fail('ошибки на странице:\n' + [...new Set(errors)].join('\n'));
  await browser.close();
})().catch(e => { console.log(e.stack.slice(0,900), (e.message||'')); process.exit(1); });
