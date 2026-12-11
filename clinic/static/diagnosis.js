"use strict";
{
  const field = document.getElementById("diagnosis");
  const hint = document.getElementById("diagnosis-hint");
  if (field && hint) {
    const standard = "II класс по Блэку";
    // Require both an explicit second class and a supported spelling of the name.
    const phrase = /(?<![\p{L}\p{N}-])(?<!\d[.,/])(?:второй|2(?:[-‑]?(?:й|ой))?|ii|ⅱ)[ \t\u00a0]+класс[ \t\u00a0]+(?:по[ \t\u00a0]+бл[эе]ку|п[ао]блеса|паблессов)(?![\p{L}\p{N}-])/giu;
    let previous = field.value;
    let pending = [];

    function render() {
      const match = pending[0];
      hint.hidden = !match;
      if (match) document.getElementById("diagnosis-heard").textContent = match[0];
    }

    field.addEventListener("input", () => {
      const current = field.value;
      let start = 0, oldEnd = previous.length, end = current.length;
      while (start < oldEnd && start < end && previous[start] === current[start]) start++;
      while (oldEnd > start && end > start && previous[oldEnd-1] === current[end-1]) {
        oldEnd--;
        end--;
      }
      previous = current;
      const candidates = Array.from(current.matchAll(phrase)).filter(match => match[0] !== standard);
      pending = candidates.filter(match => {
        if (match.index < end && match.index + match[0].length > start) return true;
        // Keep earlier suggestions attached to their own occurrence after other edits.
        return pending.some(prior => {
          const offset = oldEnd <= prior.index ? end - oldEnd : 0;
          return match.index === prior.index + offset && match[0] === prior[0];
        });
      });
      render();
    });

    document.getElementById("diagnosis-accept").onclick = () => {
      if (!pending.length || previous !== field.value) { pending = []; render(); return; }
      const match = pending.shift();
      const start = match.index, end = start + match[0].length;
      field.setRangeText(standard, start, end, "end");
      field.dispatchEvent(new Event("input", {bubbles:true}));
      field.focus();
    };
    document.getElementById("diagnosis-keep").onclick = () => {
      pending.shift();
      render();
      field.focus();
    };
  }
}
