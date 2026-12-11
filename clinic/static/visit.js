"use strict";
const $ = id => document.getElementById(id);
const visit = $("visit");
const editable = visit.dataset.editable === "1";
const base = "/api/visits/" + visit.dataset.id;
const rows = [];
const rowCards = new WeakMap();
const toothOrder = new Map(JSON.parse(visit.dataset.toothOrder).map((tooth, index) => [String(tooth), index]));
let revision = Number(visit.dataset.revision);
let working = false, pendingFile = null, previewURL = null;
function markDirty() { window.hasUnsaved = true; if ($("save-status")) $("save-status").textContent = "Есть несохранённые правки"; }
window.addEventListener("beforeunload", e => { if (window.hasUnsaved) { e.preventDefault(); e.returnValue = ""; } });
function make(tag,text,cls) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (cls) element.className = cls;
  return element;
}
function qNumber() { return Number($("quadrant").value) || null; }
function orderRowsByChart() {
  const rank = row => toothOrder.get(row.tooth) ?? toothOrder.size;
  rows.sort((a, b) => rank(a) - rank(b));
  const list = $("rows");
  const focusedCard = document.activeElement?.closest("#rows .tooth-entry");
  // Move neighbours around the active input so the mobile keyboard and caret stay in place.
  let next = null;
  for (let i = rows.length - 1; i >= 0; i--) {
    const card = rowCards.get(rows[i]);
    if (card !== focusedCard && card.nextElementSibling !== next) list.insertBefore(card, next);
    next = card;
  }
}
function highlight() {
  if (editable) $("clear-rows").hidden = rows.length === 0;
  const marked = new Set(rows.map(row => row.tooth));
  document.querySelectorAll("#images [data-image-tooth]").forEach(link => marked.add(link.dataset.imageTooth));
  document.querySelectorAll("[data-tooth]").forEach(button => {
    const hasData = marked.has(button.dataset.tooth);
    button.classList.toggle("marked", hasData);
    button.disabled = !editable && !hasData;
    if (hasData) button.setAttribute("aria-haspopup", "dialog");
    else button.removeAttribute("aria-haspopup");
  });
}
function addRow(value = {}, dirty = true) {
  const row = {tooth:"",surface:"",state:"",source:"",issue:"",quadrant:editable ? qNumber() : 1, ...value};
  rows.push(row);
  const card = make("div",undefined,"tooth-entry");
  rowCards.set(row, card);
  $("rows").append(card);
  if (!editable) {
    card.textContent = [row.tooth,row.surface,row.state].filter(Boolean).join(" · ");
    highlight(); return;
  }
  const fields = make("div",undefined,"fields");
  for (const [key,caption] of [["tooth","Зуб FDI"],["surface","Поверхность"],["state","Состояние"]]) {
    const label = make("label",caption);
    const input = make("input");
    input.value = row[key];
    input.maxLength = key === "tooth" ? 2 : 600;
    if (key === "tooth") input.inputMode = "numeric";
    input.oninput = () => {
      row[key] = input.value;
      if (key === "tooth" && toothOrder.has(row.tooth)) {
        row.quadrant = Number(row.tooth[0]);
        orderRowsByChart();
        if (input === document.activeElement) input.scrollIntoView({block:"nearest"});
      }
      markDirty(); refresh(); highlight();
    };
    label.append(input); fields.append(label);
  }
  const message = make("p",undefined,"issue"), actions = make("div",undefined,"row-tools");
  const resolve = make("button","Проверено врачом","small");
  const remove = make("button","Убрать строку","quiet small");
  resolve.onclick = () => {
    if (!/^[1-4][1-8]$/.test(row.tooth)) {notify("Введите уточнённый номер постоянного зуба."); return;}
    row.issue = ""; row.quadrant = Number(row.tooth[0]); markDirty(); refresh();
  };
  remove.onclick = () => {rows.splice(rows.indexOf(row),1); card.remove(); markDirty(); highlight();};
  actions.append(resolve,remove); card.append(fields,message);
  if (row.source) {
    const original = make("details"); original.append(make("summary","Исходная диктовка"),make("p",row.source));
    card.append(original);
  }
  card.append(actions);
  function refresh() {
    const reason = row.issue;
    card.classList.toggle("flag",Boolean(reason));
    resolve.hidden = !reason;
    message.hidden = !reason;
    message.textContent = reason + (reason && row.source ? " Исходный текст: " + row.source : "");
  }
  refresh(); highlight();
  if (dirty) markDirty();
  return card;
}
document.querySelectorAll(".stored").forEach(el => {addRow(JSON.parse(el.dataset.row),false); el.remove();});
orderRowsByChart();
highlight();
function activeAudio() { return Boolean(window.micBusy); }
// Use the same literal spellings as the server. Match whole terms in Cyrillic and Latin.
const spellings = JSON.parse(visit.dataset.spellings);
const alternatives = Object.keys(spellings).sort((a,b) => b.length - a.length)
  .map(alias => alias.replace(/[.*+?^\$\{\}()|[\]\\]/g, "\\$&")).join("|");
const termPattern = new RegExp("(^|[^\\p{L}\\p{N}_])(" + alternatives + ")(?![\\p{L}\\p{N}_])", "giu");
function normalizeField(field) {
  const updated = field.value.replace(termPattern, (match, prefix, term) =>
    prefix + (spellings[term.toLowerCase()] ?? term));
  if (updated !== field.value) {
    field.value = updated;
    field.dispatchEvent(new Event("input", {bubbles:true}));
  }
}
async function operation(button, fn) {
  if (working || activeAudio()) {notify("Завершите текущее действие."); return;}
  working = true; button.disabled = true;
  try {await fn();} catch(err) {notify(err.message);}
  finally {working = false; button.disabled = false;}
}
function pictureReset() {
  if (previewURL) URL.revokeObjectURL(previewURL);
  previewURL = null; pendingFile = null;
  $("preview-img").removeAttribute("src"); $("preview").hidden = true;
  $("choose").value = ""; $("camera").value = ""; $("image-tooth").value = "";
}
function appendImage(id,tooth) {
  const url = "/visits/" + visit.dataset.id + "/images/" + id;
  const link = make("a",undefined,"photo"), img = make("img");
  link.dataset.imageTooth = tooth;
  link.dataset.imageId = id;
  link.href = url; link.target="_blank"; link.rel="noopener"; img.src=url; img.alt="Сохранённый снимок";
  link.append(img,make("small", tooth ? "Зуб " + tooth : "Снимок визита")); $("images").append(link);
  highlight();
}
function snapshot() {
  return {revision,rows:rows.map(row => ({...row})),
    notes:Object.fromEntries([...document.querySelectorAll("[data-note]")].map(e => [e.dataset.note,e.value]))};
}
async function parseFormula(field,quadrant) {
    const original=field.value;
    if (!original.trim()) throw new Error("Введите или запишите фрагмент формулы.");
    $("extract-result").textContent = "Разбираю текст…";
    let data;
    try {data = await api(base+"/extract",{text:original,quadrant});}
    catch(err) {$("extract-result").textContent="Текст сохранён в поле диктовки."; throw err;}
    data.rows.forEach(row => {
      if (row.tooth && rows.some(r=>r.tooth===row.tooth && r.surface.toLowerCase()===row.surface.toLowerCase()))
        row.issue = row.issue || "Повтор зуба и поверхности. Сверьте обе записи.";
      addRow(row);
    });
    orderRowsByChart();
    $("extract-result").textContent = data.message || "Сверьте строки с диктовкой.";
    if (data.rows.length && field.value===original) field.value="";
 }
function addToothEntry(tooth) {
  const card = addRow({tooth, quadrant:Number(tooth[0])});
  orderRowsByChart();
  card.querySelectorAll("input")[1].focus();
}

document.querySelectorAll("[data-tooth]").forEach(button => button.onclick = () => {
  const tooth = button.dataset.tooth;
  if (!button.classList.contains("marked")) {
    if (editable) addToothEntry(tooth);
    return;
  }
  const currentDraft = editable ? {
    id: Number(visit.dataset.id), day: visit.dataset.day, status: "draft",
    rows: rows.filter(row => row.tooth === tooth),
    images: [...document.querySelectorAll("#images [data-image-tooth]")].filter(
      link => link.dataset.imageTooth === tooth).map(link => link.dataset.imageId),
    notes: snapshot().notes
  } : null;
  openToothHistory(tooth, currentDraft);
});

document.querySelectorAll("[data-delete-image]").forEach(button => button.onclick = () => operation(button, async () => {
  if (!window.confirm(button.getAttribute("aria-label") + " из этого осмотра?")) return;
  const url = base + "/images/" + button.dataset.deleteImage + "?revision=" + revision;
  const result = await api(url, undefined, {method:"DELETE"});
  revision = result.revision;
  button.closest(".saved-image").remove();
  $("no-images").hidden = $("images").childElementCount > 0;
  highlight();
  notify("Снимок удалён.");
}));

if (editable) {
  visit.addEventListener("focusout", e => {
    if (e.target.matches("[data-note], .fields input:not([inputmode])")) normalizeField(e.target);
  });
  visit.addEventListener("input",e => {if (e.target.matches("textarea")) markDirty();});
  $("add-tooth").onclick = () => addRow().querySelector("input").focus();
  $("clear-rows").onclick = e => operation(e.currentTarget, () => {
    if (!window.confirm("Удалить все строки зубной формулы из этого черновика?")) return;
    rows.length = 0;
    $("rows").replaceChildren();
    $("extract-result").textContent = "";
    markDirty();
    highlight();
  });
  $("add-history-row").onclick = () => {
    toothDialog.close();
    addToothEntry(toothDialog.dataset.tooth);
  };
  $("extract").onclick = e => operation(e.currentTarget, () => parseFormula($("transcript"),qNumber()));
  for (const id of ["choose","camera"]) $(id).onchange = e => {
    const file = e.target.files[0];
    if (!file || working) return;
    if (file.size>10*1024*1024) {notify("Выберите файл до 10 МиБ.");e.target.value="";return;}
    pictureReset(); pendingFile=file; previewURL=URL.createObjectURL(file);
    $("preview-img").src=previewURL; $("preview").hidden=false;
  };
  $("cancel-image").onclick = () => { if (!working) pictureReset(); };
  $("upload").onclick = e => operation(e.currentTarget,async () => {
    if (!pendingFile) return;
    const result = await api(base+"/images?tooth="+encodeURIComponent($("image-tooth").value)+"&revision="+revision,pendingFile,{raw:true});
    revision=result.revision; appendImage(result.id,result.tooth); pictureReset(); notify("Снимок добавлен в визит.");
  });
  for (const [id,action] of [["save","draft"],["confirm","confirm"]]) $(id).onclick = e => operation(e.currentTarget,async () => {
    if ($("transcript").value.trim() || pendingFile)
      throw new Error("Сначала разберите текст диктовки и сохраните или отмените выбранный снимок.");
    const payload=snapshot();
    // Keep the review on screen while its exact contents are committed.
    visit.inert=true;
    try {
      const result=await api(base+"/"+action,payload);
      revision=result.revision; window.hasUnsaved=false;
      if (action==="confirm") location.assign(result.url);
      else {$("save-status").textContent="Черновик сохранён"; notify("Черновик сохранён.");}
    } finally {visit.inert=false;}
  });
}
