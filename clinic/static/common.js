"use strict";
let toastTimer;
function notify(message) {
  const node = document.querySelector("#notice");
  node.textContent = message;
  node.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { node.hidden = true; }, 8500);
}
async function api(url, payload, {raw = false, method = "POST"} = {}) {
  let response;
  try {
    response = await fetch(url, {method, headers:{"X-Cabinet":"1",
      "Content-Type":raw ? "application/octet-stream" : "application/json"}, body:raw ? payload : JSON.stringify(payload)});
  } catch {
    throw new Error("Связь с кабинетом прервалась. Проверьте сеть и повторите действие.");
  }
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(result.detail) ? "Проверьте заполненные поля и длину введённого текста." : result.detail;
    throw new Error(detail || "Не удалось выполнить действие. Повторите попытку.");
  }
  return result;
}
document.querySelectorAll("[data-modal]").forEach(b => b.onclick = () => document.getElementById(b.dataset.modal).showModal());
document.querySelectorAll("[data-close]").forEach(b => b.onclick = () => b.closest("dialog").close());
document.querySelectorAll("form[data-post]").forEach(form => form.onsubmit = async event => {
  event.preventDefault();
  const button = form.querySelector("button[type=submit],button.primary");
  button.disabled = true;
  try {
    const result = await api(form.dataset.post, Object.fromEntries(new FormData(form)));
    location.assign(result.url);
  } catch (err) {form.querySelector(".error").textContent = err.message; button.disabled = false;}
});
document.querySelectorAll("[data-delete-draft]").forEach(button => button.onclick = async () => {
  if (!confirm(button.getAttribute("aria-label") + " вместе с его снимками?")) return;
  button.disabled = true;
  const {deleteDraft, revision} = button.dataset;
  try {
    const result = await api("/api/visits/" + deleteDraft + "?revision=" + revision, undefined, {method:"DELETE"});
    location.assign(result.url);
  } catch (err) {
    notify(err.message);
    button.disabled = false;
  }
});
const logout = document.getElementById("logout");
const showPassword = document.getElementById("show-password");
if (showPassword) {
  const password = document.getElementById("login-password");
  showPassword.addEventListener("change", () => {
    password.type = showPassword.checked ? "text" : "password";
  });
}
if (logout) logout.onclick = async () => {
  if (window.hasUnsaved && !confirm("Выйти из кабинета и оставить несохранённые правки?")) return;
  try { await api("/api/logout",{}); window.hasUnsaved=false; location.assign("/login"); } catch (err) { notify(err.message); }
};
document.getElementById("print")?.addEventListener("click", () => print());
const helpForm = document.getElementById("help-form");
if (helpForm) helpForm.onsubmit = async e => {
  e.preventDefault();
  const button = helpForm.querySelector("button");
  button.disabled = true;
  document.querySelector("#help-result").hidden = false;
  const mode = document.querySelector("#help-mode"), answer = document.querySelector("#answer");
  mode.textContent = "Поиск по базе знаний…"; answer.textContent="";
  try {
    const result = await api("/api/help", {question:helpForm.elements.question.value});
    mode.textContent = result.mode === "qwen" ? "Ответ локальной модели" : "Справка по локальной базе";
    answer.textContent = result.answer;
  } catch(err) {mode.textContent=""; answer.textContent=err.message;}
  finally {button.disabled=false;}
};

const glossarySearch = document.getElementById("glossary-search");
glossarySearch?.addEventListener("input", () => {
  const query = glossarySearch.value.trim().toLowerCase();
  let count = 0;
  for (const entry of document.querySelectorAll(".term-list [data-aliases]")) {
    entry.hidden = !(entry.dataset.aliases + " " + entry.textContent).toLowerCase().includes(query);
    if (!entry.hidden) count++;
  }
  document.getElementById("glossary-empty").hidden = count > 0;
});
