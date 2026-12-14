"use strict";
{
  const field = document.getElementById("diagnosis");
  const hint = document.getElementById("diagnosis-hint");
  if (field && hint) {
    // Require both an explicit second class and a supported spelling of the name.
    const blackClass = /(?<![\p{L}\p{N}-])(?<!\d[.,/])(?:второй|2(?:[-‑]?(?:й|ой))?|ii|ⅱ)[ \t\u00a0]+класс[ \t\u00a0]+(?:по[ \t\u00a0]+бл[эе]ку|п[ао]блеса|паблессов|паблэка)(?![\p{L}\p{N}-])/giu;
    const space = String.raw`[ \t\u00a0]`;
    const separator = String.raw`(?:${space}*[:=,]${space}*|${space}+)`;
    const decimal = String.raw`(?:0[.,]3|ноль${space}+(?:целых${space}+три${space}+десятых|три))`;
    const spokenIndex = String.raw`(?:[еи]ропс|иропз)${separator}${decimal}`;
    const compactTranscription = String.raw`(?:ер[оа]пс|иропс)-(?:03|0[.,]3)`;
    // Exclude prefixes of longer numbers, fractions and ranges.
    const numberTail = String.raw`[\p{L}\p{N}_]|[.,]\d|${space}*[-–—/±]${space}*\d|${space}+(?:\d|(?:ноль|один|два|три|четыре|пять|шесть|семь|восемь|девять|десятых|сотых|тысячных)(?!\p{L}))`;
    const iropz = new RegExp(String.raw`(?<![\p{L}\p{N}_-])(?:${spokenIndex}|${compactTranscription})(?!${numberTail})`, "giu");
    const rules = [[blackClass, "II класс по Блэку"], [iropz, "ИРОПЗ = 0,3"]];
    const heard = document.getElementById("diagnosis-heard");
    const suggested = document.getElementById("diagnosis-suggested");
    let previous = field.value;
    let pending = [];

    function render() {
      const match = pending[0];
      hint.hidden = !match;
      if (match) {
        heard.textContent = match.text;
        suggested.textContent = match.replacement;
      }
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
      const candidates = rules.flatMap(([pattern, replacement]) =>
        Array.from(current.matchAll(pattern), match => ({text: match[0], index: match.index, replacement}))
          .filter(match => match.text !== replacement)
      ).sort((a, b) => a.index - b.index);
      pending = candidates.filter(match => {
        if (match.index < end && match.index + match.text.length > start) return true;
        // Keep earlier suggestions attached to their own occurrence after other edits.
        return pending.some(prior => {
          const offset = oldEnd <= prior.index ? end - oldEnd : 0;
          return match.index === prior.index + offset && match.text === prior.text;
        });
      });
      render();
    });

    document.getElementById("diagnosis-accept").onclick = () => {
      if (!pending.length || previous !== field.value) { pending = []; render(); return; }
      const match = pending.shift();
      const start = match.index, end = start + match.text.length;
      field.setRangeText(match.replacement, start, end, "end");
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
