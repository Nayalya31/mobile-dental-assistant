"use strict";

const toothDialog = document.getElementById("tooth-history");
const sectionNames = JSON.parse(toothDialog.dataset.sections);
let historyRequest;

function historyElement(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function renderToothVisit(entry, tooth) {
  const section = historyElement("section", "", "tooth-visit");
  const heading = historyElement("div", "", "headline compact");
  const day = entry.day.split("-").reverse().join(".");
  const title = historyElement("h3", day + " · Осмотр № " + entry.id);
  const draft = entry.status === "draft";
  heading.append(title, historyElement("span", draft ? "Черновик" : "Подтверждён", draft ? "tag draft" : "tag"));
  section.append(heading);

  for (const row of entry.rows) {
    const card = historyElement("div", "", "tooth-entry");
    if (row.surface) card.append(historyElement("div", "Поверхность: " + row.surface));
    if (row.state) card.append(historyElement("div", "Состояние: " + row.state));
    if (!row.state && !row.surface) card.append(historyElement("div", "Зуб отмечен в формуле"));
    if (row.issue) card.append(historyElement("div", row.issue, "issue"));
    if (row.source) {
      const original = historyElement("details");
      original.append(historyElement("summary", "Исходная диктовка"), historyElement("p", row.source, "prose"));
      card.append(original);
    }
    section.append(card);
  }

  if (entry.images.length) {
    const gallery = historyElement("div", "", "tooth-photos");
    entry.images.forEach((id, index) => {
      const link = historyElement("a", "", "photo");
      link.href = "/visits/" + entry.id + "/images/" + id;
      link.target = "_blank";
      link.rel = "noopener";
      const image = historyElement("img");
      image.alt = "Зуб " + tooth + ", снимок " + (index + 1) + " от " + day;
      image.src = link.href;
      image.loading = "lazy";
      link.append(image, historyElement("small", "Снимок " + (index + 1)));
      gallery.append(link);
    });
    section.append(gallery);
  }
  const notes = Object.entries(sectionNames).filter(([key]) => entry.notes[key]?.trim());
  if (notes.length) {
    const details = historyElement("details");
    details.append(historyElement("summary", "Общая запись осмотра"));
    for (const [key, label] of notes) {
      details.append(historyElement("strong", label), historyElement("p", entry.notes[key], "prose"));
    }
    section.append(details);
  }
  if (document.getElementById("visit")?.dataset.id !== String(entry.id)) {
    const visitLink = historyElement("a", "Открыть осмотр");
    visitLink.href = "/visits/" + entry.id;
    section.append(visitLink);
  }
  return section;
}

async function openToothHistory(tooth, currentDraft) {
  historyRequest?.abort();
  const request = new AbortController();
  historyRequest = request;
  const content = document.getElementById("tooth-visits");
  const status = document.getElementById("tooth-status");
  toothDialog.dataset.tooth = tooth;
  document.getElementById("tooth-title").textContent = "Зуб " + tooth;
  content.replaceChildren();
  if (currentDraft) content.append(renderToothVisit(currentDraft, tooth));
  status.textContent = "Загрузка истории…";
  toothDialog.showModal();
  try {
    const response = await fetch("/api/patients/" + toothDialog.dataset.patient + "/teeth/" + tooth,
                                 {signal: request.signal});
    if (!response.ok) throw new Error();
    let entries = await response.json();
    if (request.signal.aborted) return;
    if (currentDraft) {
      entries = entries.filter(entry => entry.id !== currentDraft.id);
      entries.push(currentDraft);
      entries.sort((a, b) => b.day.localeCompare(a.day) || b.id - a.id);
    }
    content.replaceChildren(...entries.map(entry => renderToothVisit(entry, tooth)));
    status.textContent = entries.length ? "" : "Для этого зуба пока нет записей и снимков.";
  } catch {
    if (!request.signal.aborted) status.textContent = "Не удалось загрузить историю. Закройте окно и нажмите на зуб ещё раз.";
  }
}

toothDialog.addEventListener("close", () => {
  if (!toothDialog.open) {
    historyRequest?.abort();
    document.getElementById("tooth-visits").replaceChildren();
  }
});
document.querySelectorAll("#patient-chart button.marked").forEach(button => {
  button.onclick = () => openToothHistory(button.dataset.tooth);
});
