// Чтение проекта помощником и решение вопросов в смете (ответ помощника подменяется).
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
    let reply; const real = window.fetch;
    window.fetch = (u, o) => String(u) === 'api/ai' ? Promise.resolve(new Response(reply, { status: 200 })) : real(u, o);
    const spec = { items: [{ name: 'Водяной насос', qty: 1, kind: 'other', sys: 'common' }, { name: 'Видеокамера IP', qty: 27, unit: 'шт', kind: 'camera', sys: 'cctv', how: 'spec' }],
      cables: [{ name: 'UTP', meters: 727, sys: 'scs' }], questions: [{ text: 'Камер 27 или 17?', item: 1, options: [{ label: 'спецификация', qty: 27 }, { label: 'планы', qty: 17 }] }, { text: 'Нужны ли часы?' }] };
    const answer = (stop, x = spec) => '  ' + JSON.stringify({ stop_reason: stop, content: [{ type: 'tool_use', name: 'spec', input: x }] });
    const readProject = async () => { const before = smCounts(SE); smApplySpec(await smAI([{ type: 'text', text: 'x' }]), before); smProfileFilter(SE, before); smSave(); render(); };
    const cam = () => SE.spec.items.find(i => i.name === 'Видеокамера IP');
    smNew(); nav('smedit', SE.id);
    reply = answer('max_tokens'); let err = ''; try { await readProject(); } catch (e) { err = e.message; }
    eq('обрезанный ответ не принят', [/не дочитал/.test(err), SE.spec.items.length], [true, 0]);
    reply = JSON.stringify({ error: 'нет связи' }); err = ''; try { await readProject(); } catch (e) { err = e.message; } eq('ошибка после начала ответа', err, 'нет связи');
    reply = answer('tool_use'); await readProject(); await readProject();
    eq('повторное чтение не удваивает', [SE.spec.items.filter(i => i.ai).length + (SE.spec.skipped || []).length, SE.spec.cables.length, SE.questions.length], [2, 1, 2]);
    eq('чужое отфильтровано', !!cam() && !SE.spec.items.some(i => i.name === 'Водяной насос'), true);
    [...document.querySelectorAll('.smqo')].find(b => b.textContent.startsWith('17')).click(); eq('выбор варианта', cam().qty, 17);
    smCalc(); eq('после расчёта', [cam().qty, SE.rows.find(r => r.name === 'Видеокамера IP')?.qty], [17, 17]);
    eq('открытых вопросов', smOpenQs(SE).length, 1);
    smQUndo(0); eq('вернуть', [cam().qty, smOpenQs(SE).length], [27, 2]);
    const v = document.querySelector('.smqv'); v.value = '20'; v.onchange(); eq('своё количество', cam().qty, 20);
    let html = ''; window.open = () => ({ document: { write: h => html += h, close() {} }, focus() {}, print() {}, close() {} }); smPrint();
    eq('в печати только нерешённые', [html.includes('Нужны ли часы?'), html.includes('Камер 27 или 17?')], [true, false]);
    smQDone(1); html = ''; smPrint(); eq('всё решено — без оговорки', html.includes('требует уточнения'), false);
    SE.questions = ['Старый вопрос текстом']; render(); eq('прежние сметы открываются', document.querySelector('#smQBox').textContent.includes('Старый вопрос текстом'), true);
    smQAdd(0); eq('добавить позицию', SE.spec.items.at(-1).name, ''); smQUndo(0); eq('отмена добавления', SE.spec.items.at(-1).name !== '', true);
    return bad;
  });
  if (bad.length || errors.length) { console.log([...bad, ...errors].join('\n')); process.exitCode = 1; }
  await browser.close();
})().catch(e => { console.log(e.stack.slice(0, 900)); process.exit(1); });
