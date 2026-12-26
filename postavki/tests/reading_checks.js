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
    // перепроверка называет тот же кабель по-другому — метры не удваиваются
    const fresh = () => { smNew(); nav('smedit', SE.id); };
    fresh(); queue = [['tool_use', { items: [{ name: 'Камера', qty: 2, kind: 'camera', sys: 'cctv' }], cables: [{ name: 'UTP cat.5e', meters: 700, sys: 'scs' }] }],
      ['tool_use', { items: [], cables: [{ name: 'Кабель UTP 4х2х0,52 cat 5е', meters: 700, sys: 'scs' }, { name: 'UTP cat.6A', meters: 90, sys: 'scs' }] }]]; asked = [];
    await read('a.pdf');
    eq('кабель не удвоен, другой добавлен', [SE.spec.cables.map(c => c.meters), asked[1].includes('UTP cat.5e')], [[700, 90], true]);
    queue = [['tool_use', { items: [], cables: [{ name: 'UTP cat.5e', meters: 650, sys: 'scs' }] }]]; await read('a.pdf');
    eq('изменение метров видно и отменяется', [SE.spec.cables[0].meters, SE.reread.changed.map(c => [c.list, c.was, c.now])], [650, [['cables', 700, 650]]]); smRRBack(0); eq('метры вернулись', SE.spec.cables[0].meters, 700);

    // сведение не удалось — ничего из прочитанного не пропадает
    fresh(); queue = [['tool_use', { items: [{ name: 'Камера', qty: 2, kind: 'camera', sys: 'cctv' }] }], ['tool_use', { items: [] }], ['tool_use', { items: [{ name: 'Кнопка вызова', qty: 3, kind: 'callbtn', sys: 'call' }] }], ['tool_use', { items: [] }], ['max_tokens', { items: [] }]];
    let er = await read('a.pdf', 'b.pdf');
    eq('при сбое сведения строки сохранены и есть предупреждение', [names(), er.some(x => /Свести/.test(x))], [['Камера=2', 'Кнопка вызова=3'], true]);
    // сведение уменьшило количество и выбросило кабель — это показано
    fresh(); queue = [['tool_use', { items: [{ name: 'Камера', qty: 9, kind: 'camera', sys: 'cctv' }], cables: [{ name: 'UTP cat.6A', meters: 500, sys: 'scs' }] }], ['tool_use', { items: [] }],
      ['tool_use', { items: [{ name: 'Камера', qty: 8, kind: 'camera', sys: 'cctv' }], cables: [{ name: 'КПСЭ 2х2х0,5', meters: 100, sys: 'ops' }] }], ['tool_use', { items: [] }],
      ['tool_use', { items: [{ name: 'Камера', qty: 9, kind: 'camera', sys: 'cctv', from: [0, 1] }].map(x => ({ ...x, qty: 4 })), cables: [{ name: 'UTP cat.6A', meters: 500, sys: 'scs' }] }]];
    await read('a.pdf', 'b.pdf');
    eq('уменьшение при сведении показано', [SE.shrunk.map(z => [z.qty, z.was]), SE.unmerged.map(u => u.list)], [[[4, 9]], ['cables']]);
    smShrunk(0, 1); smUnmAdd(0); eq('и исправляется кнопками', [SE.spec.items[0].qty, SE.spec.cables.map(c => c.meters)], [9, [500, 100]]);

    // файл прочитан не полностью — повторное чтение не удваивает и не уменьшает
    fresh(); queue = [['tool_use', { items: [{ name: 'Камера', qty: 20, kind: 'camera', sys: 'cctv' }] }]]; await read('a.pdf');
    queue = [['tool_use', { items: [{ name: 'Камера', qty: 12, kind: 'camera', sys: 'cctv' }] }], ['tool_use', { items: [] }], ['max_tokens', { items: [] }]];
    { const before = smCounts(SE), errs = []; const r = await smReadParts([part('a.pdf'), part('a.pdf')], errs); smApplySpec(r.spec, r.files); }
    eq('часть файла не прочитана: без удвоения и уменьшения', [names(), SE.reread.missing.length], [['Камера=20'], 0]);
    queue = [['tool_use', { items: [{ name: 'Камера', qty: 20, kind: 'camera', sys: 'cctv' }] }]]; await read('plan.pdf');
    eq('то же из другого файла не удвоено молча', [names(), SE.unmerged.length], [['Камера=20'], 1]);

    // выбор модели из вариантов проекта и повторное чтение
    fresh(); const dev = { items: [{ name: 'Прибор СОУЭ Sonar SPM-B20085-AR', qty: 1, kind: 'other', sys: 'soue' }], questions: [{ text: 'Какую модель закладывать?', kind: 'model', item: 0, options: [{ label: 'спецификация', name: 'Sonar SPM-B20085-AR' }, { label: 'схема, лист 3', name: 'Sonar SPM-B10050-DW' }] }] };
    queue = [['tool_use', dev]]; await read('s.pdf'); document.querySelectorAll('.smqm')[1].click();
    eq('вид прибора сохранён, модель заменена', SE.spec.items[0].name, 'Прибор СОУЭ Sonar SPM-B10050-DW');
    queue = [['tool_use', dev]]; await read('s.pdf');
    eq('после перечитывания прибор один и с выбранной моделью', [names(), SE.reread.missing.length, SE.reread.added], [['Прибор СОУЭ Sonar SPM-B10050-DW=1'], 0, 0]);

    // сверка с текстом PDF
    fresh(); SE.spec.items = [{ iid: 'x', name: 'Видеокамера купольная', qty: 10, unit: 'шт', kind: 'camera', sys: 'cctv' }];
    smTextCheck([{ f: 'cc.pdf', rows: [['1', 'Видеокамера купольная', 'шт', '17'], ['2', 'Коммутатор PoE 48 портов', 'шт', '2']] }]);
    eq('пропущенное и заниженное по тексту PDF показано', [SE.unmerged.map(u => [u.name, u.qty]), SE.shrunk.map(z => z.was)], [[['Коммутатор PoE 48 портов', 2]], [17]]);

    // пока шло чтение, открыли другую смету
    fresh(); const mineId = SE.id; SE.questions = []; AI.status = { sdk: true, hasKey: true, enabled: true };
    let other; queue = [['tool_use', () => { smNew(); other = SE.id; return { items: [{ name: 'Камера', qty: 5, kind: 'camera', sys: 'cctv' }] }; }]];
    smOpen(mineId); SMF = [new File(['камера 5'], 'a.txt')]; await smRead();
    eq('результат в той смете, для которой читали', [S.estimates.find(x => x.id === mineId).spec.items.map(i => i.qty), S.estimates.find(x => x.id === other).spec.items.length, SE.id === other], [[5], 0, true]);
    return bad;
  });
  if (bad.length || errors.length) { console.log([...bad, ...errors].join('\n')); process.exitCode = 1; }
  await browser.close();
})().catch(e => { console.log(e.stack.slice(0, 900)); process.exit(1); });
