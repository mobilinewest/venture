// Делает маленький «проект» в PDF: таблица спецификации, план этажа и структурная схема — настоящим текстом и линиями.
// Листы напечатаны вверх ногами: тест потом ставит им поворот 180°, как в проектах из AutoCAD.
const { chromium } = require('playwright');
const at = (x, y, t, extra = '') => `<div style="position:absolute;left:${x}pt;top:${y}pt;white-space:nowrap;${extra}">${t}</div>`;
const box = (x, y, color) => `<div style="position:absolute;left:${x}pt;top:${y}pt;width:9pt;height:9pt;border:1.2pt solid ${color}"></div>`;
const page = body => `<section style="position:relative;width:1191pt;height:840pt;overflow:hidden;page-break-after:always;transform:rotate(180deg)">${body}</section>`;
const head = ['Поз.', 'Наименование и техническая характеристика', 'Тип, марка', 'Код продукции', 'Поставщик', 'Ед. измерения', 'Кол.', 'Масса 1 ед., кг', 'Примечание'];
const rows = [['', 'Видеонаблюдение', '', '', '', '', '', '', ''],
  ['1', 'Сетевая видеокамера внутренняя', 'DS-TEST-1143', '', '', 'шт', '5', '', ''],
  ['2', 'Извещатель пожарный дымовой адресный', 'ИП 212-64', '', '', 'шт', '2', '', ''],
  ['3', 'Кабель витая пара медный', 'UTP Cat 6', '', '', 'м', '120', '', ''],
  ['4', 'Труба гофрированная', 'Д20', '', '', 'м', '40', '', '']];
const widths = [30, 330, 130, 90, 90, 60, 50, 60, 100];
const table = `<table style="position:absolute;left:60pt;top:80pt;border-collapse:collapse;table-layout:fixed;width:${widths.reduce((a, b) => a + b)}pt">
  <colgroup>${widths.map(w => `<col style="width:${w}pt">`).join('')}</colgroup>${[head, ...rows].map(r => `<tr style="height:24pt">${r.map(c => `<td style="border:0.7pt solid #000;padding:1pt 3pt">${c}</td>`).join('')}</tr>`).join('')}</table>`;
const plan = at(300, 30, 'План сети 1-го этажа', 'font-size:18pt') +
  box(200, 212, '#e00000') + at(212, 200, 'КМ1') + at(212, 212, 'h=0,8') +
  box(400, 212, '#e000e0') + at(412, 200, 'КМ2') + at(412, 212, 'h=2') +
  at(600, 200, 'КТ1') + at(700, 300, 'ВН1') + at(700, 312, 'h=2,5') +
  at(500, 400, 'BIAD1') + at(503, 409, '3 Вт') + box(518, 422, '#000') + at(800, 400, '1BTH1.7') + at(850, 400, '1BTH1.8') +
  at(300, 500, 'BIAD2') + at(303, 509, '3 Вт') + box(318, 522, '#000') + at(400, 600, 'КМ1') + box(388, 612, '#e00000');
const dev = (y, k, color, n) => at(893, y, k) + box(915, y, color) + at(940, y + 10, String(n));
const scheme = at(100, 100, 'Структурная схема') + dev(100, 'ВН', '#000', 3) + dev(130, 'КМ', '#e00000', 4) + dev(160, 'КМ', '#e000e0', 2) + dev(190, 'КТ', '#e000e0', 1) +
  at(940, 230, '1- Этаж') + at(800, 130, 'UTP 4 шт');
(async () => {
  const browser = await chromium.launch(), p = await browser.newPage();
  await p.setContent(`<style>@page{size:1191pt 842pt;margin:0} body{margin:0;font:9pt sans-serif} section:last-child{page-break-after:auto}</style>${page(table)}${page(plan)}${page(scheme)}`);
  await p.pdf({ path: process.argv[2], preferCSSPageSize: true, printBackground: true });
  await browser.close();
})().catch(e => { console.log(e.message); process.exit(1); });
