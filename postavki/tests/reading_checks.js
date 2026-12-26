// Чтение проекта помощником и решение вопросов в смете (ответы помощника подменяются).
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
    // ответы по очереди: [stop_reason, спецификация] или функция от текста запроса
    let queue = [], asked = []; const real = window.fetch;
    window.fetch = (u, o) => { if (String(u) !== 'api/ai') return real(u, o); const body = JSON.parse(o.body); asked.push(body.messages[0].content.at(-1).text);
      let [stop, input] = queue.shift() || ['tool_use', { items: [] }]; if (typeof input === 'function') input = input(body.messages[0].content[0].text);
      return Promise.resolve(new Response('  ' + JSON.stringify({ stop_reason: stop, content: [{ type: 'tool_use', name: 'spec', input }] }), { status: 200 })); };
    const part = file => ({ file, label: file, blocks: [{ type: 'text', text: file }] });
    const read = async (...files) => { const before = smCounts(SE), errs = []; const r = await smReadParts(files.map(part), errs); if (r) smApplySpec(r.spec, r.files); smProfileFilter(SE, before); smSave(); render(); return errs; };
    const it = n => SE.spec.items.find(i => i.name === n), names = () => SE.spec.items.map(i => i.name + '=' + i.qty).sort();
    smNew(); nav('smedit', SE.id);
    const cc = { items: [{ name: 'Водяной насос', qty: 1, kind: 'other', sys: 'common' }, { name: 'Видеокамера IP', qty: 27, kind: 'camera', sys: 'cctv' }], cables: [{ name: 'UTP', meters: 727, sys: 'scs' }],
      questions: [{ text: 'Камер 27 или 17?', kind: 'qty', item: 1, options: [{ label: 'спецификация', qty: 27 }, { label: 'планы', qty: 17 }] }] };

    queue = [['max_tokens', cc]]; let errs = await read('cc.pdf'); eq('обрезанный ответ не принят', [/не дочитал/.test(errs[0]), SE.spec.items.length], [true, 0]);
    queue = [['tool_use', cc], ['tool_use', { items: [{ name: 'Коммутатор PoE', qty: 2, kind: 'switch', sys: 'scs' }, { name: 'Видеокамера IP', qty: 99, kind: 'camera', sys: 'cctv' }] }]]; asked = [];
    await read('cc.pdf');
    eq('перепроверка добавила пропущенное и не удвоила', [names(), asked.length, asked[1].includes('ТОЛЬКО пропущенное')], [['Видеокамера IP=27', 'Коммутатор PoE=2'], 2, true]);
    eq('чужое отфильтровано', (SE.spec.skipped || []).length, 1);
    const camId = it('Видеокамера IP').iid;

    queue = [['tool_use', { items: [{ name: 'Извещатель дымовой ИП 212-64', qty: 462, kind: 'detector', sys: 'ops' }], cables: [{ name: 'КПСЭ', meters: 6500, sys: 'ops' }] }]];
    await read('ps.pdf');
    eq('второй файл не тронул первый', [names(), SE.spec.cables.length, SE.reread.again], [['Видеокамера IP=27', 'Извещатель дымовой ИП 212-64=462', 'Коммутатор PoE=2'], 2, false]);

    queue = [['tool_use', { items: [{ name: 'Видеокамера IP', qty: 13, kind: 'camera', sys: 'cctv' }] }]];
    await read('cc.pdf');
    eq('меньший повторный результат ничего не стирает', names(), ['Видеокамера IP=13', 'Извещатель дымовой ИП 212-64=462', 'Коммутатор PoE=2']);
    eq('изменения и пропажи показаны', [SE.reread.changed.map(c => [c.was, c.now]), SE.reread.missing.length, it('Видеокамера IP').iid === camId], [[[27, 13]], 1, true]);
    eq('не найденное по разделам названо', document.querySelector('#smRR').textContent.includes('Вызывная сигнализация'), true);
    smRRRestore(); eq('прежний перечень вернулся', [it('Видеокамера IP').qty, SE.spec.items.length], [27, 3]);

    queue = [['max_tokens', { items: [] }], ['tool_use', { items: [{ name: 'Извещатель дымовой ИП 212-64', qty: 462, kind: 'detector', sys: 'ops' }] }]];
    errs = await read('cc.pdf', 'ps.pdf');
    eq('несчитанный файл сохранён', [!!it('Видеокамера IP'), !!it('Коммутатор PoE'), SE.reread.missing.length, errs.length > 0], [true, true, 0, true]);

    // две части: сведение; строка, не вошедшая в сводный перечень, не теряется
    smNew(); nav('smedit', SE.id);
    queue = [['tool_use', { items: [{ name: 'Камера внутренняя', qty: 13, kind: 'camera', sys: 'cctv' }] }], ['tool_use', { items: [] }],
      ['tool_use', { items: [{ name: 'Камера внутренняя', qty: 13, kind: 'camera', sys: 'cctv' }, { name: 'Кнопка вызова', qty: 2, kind: 'callbtn', sys: 'call' }] }], ['tool_use', { items: [] }],
      ['tool_use', { items: [{ name: 'Камера внутренняя', qty: 13, kind: 'camera', sys: 'cctv', from: [0, 1] }] }]];
    await read('a.pdf', 'b.pdf');
    eq('сведено без двойного счёта, выпавшее показано', [names(), SE.unmerged.map(u => u.name)], [['Камера внутренняя=13'], ['Кнопка вызова']]);
    document.querySelector('#smRR button[onclick="smUnmAdd(0)"]').click(); eq('добавлено одной кнопкой', it('Кнопка вызова')?.qty, 2);

    // вопросы
    smNew(); nav('smedit', SE.id);
    SE.spec.items = [{ iid: 'p', name: 'Прибор СОУЭ Sonar SPM-B20085-AR', qty: 1, unit: 'шт', kind: 'other', sys: 'soue', price: 500 }];
    SE.questions = ['Прибор СОУЭ: в спецификации — Sonar SPM-B20085-AR, а на схеме (лист 3) — SPM-B10050-DW. Какую модель закладывать?', 'Кабель UTP 5e к пультам фанкойлов (1293 м) — входит в наш объём?']; render();
    const P = () => SE.spec.items[0];
    eq('в старом вопросе есть выбор моделей', [...document.querySelectorAll('.smqm')].map(b => b.textContent), ['SPM-B20085-AR', 'SPM-B10050-DW']);
    let v = document.querySelector('.smqv'); v.value = '1'; v.onchange(); eq('число в вопросе о модели — не количество', P().qty, 1); smQUndo(0);
    document.querySelectorAll('.smqm')[1].click(); eq('модель заменена, количество то же', [P().name, P().qty, P().price], ['Прибор СОУЭ Sonar SPM-B10050-DW', 1, undefined]);
    smQUndo(0); eq('вернуть модель и цену', [P().name, P().price], ['Прибор СОУЭ Sonar SPM-B20085-AR', 500]);
    smQAdd(1); eq('метры взяты из вопроса', [$('#qaT').value, $('#qaQ').value], ['cable', '1293']); $('#qaN').value = 'Кабель UTP cat.5e'; smQAddDo(1);
    eq('кабель добавлен в смету', SE.spec.cables.map(c => [c.name, c.meters]), [['Кабель UTP cat.5e', 1293]]); smQUndo(1); eq('отмена убрала кабель', SE.spec.cables.length, 0);
    let html = ''; window.open = () => ({ document: { write: h => html += h, close() {} }, focus() {}, print() {}, close() {} }); smCalc(); smPrint();
    eq('в печати только нерешённые', html.includes('фанкойлов'), true); smQDone(0); smQDone(1); html = ''; smPrint(); eq('всё решено — без оговорки', html.includes('требует уточнения'), false);
    return bad;
  });
  if (bad.length || errors.length) { console.log([...bad, ...errors].join('\n')); process.exitCode = 1; }
  await browser.close();
})().catch(e => { console.log(e.stack.slice(0, 900)); process.exit(1); });
