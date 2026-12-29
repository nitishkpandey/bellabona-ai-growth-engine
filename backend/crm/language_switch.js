// The links also work without this file. With it, whatever is typed but not sent stays: it waits
// in this tab until the page is there in the other language, and is then removed.
(() => {
  "use strict";
  const KEY = "typed-before-the-language-changed";
  const NEVER = ["password", "file", "submit", "button", "reset", "image"];
  const SECONDS = 30;  // Later it is somebody else's page. Nothing is filled in then.
  // Ticked rows and what to do with them are chosen anew: other rows may be there by then.
  const NOT_OURS = /^(csrfmiddlewaretoken|lang|_selected_action|action|select_across)$|-(TOTAL|INITIAL)_FORMS$/;

  function fields() {
    const found = {};
    [...document.forms].forEach((form, place) => {
      for (const field of form.elements) {
        if (!field.name || NEVER.includes(field.type) || NOT_OURS.test(field.name)) continue;
        const name = `${place} ${field.name} ${ticks(field) ? field.value : ""}`;
        let number = 0;
        while (`${name} ${number}` in found) number += 1;
        found[`${name} ${number}`] = field;
      }
    });
    return found;
  }
  const ticks = (field) => field.type === "checkbox" || field.type === "radio";
  // 1.000,50 and 1,000.50 are the same number.
  const swapped = (text) => text.replace(/[.,]/g, (mark) => (mark === "." ? "," : "."));

  // The admin reads 27/12/2026 on English and 27.12.2026 on German pages.
  const otherDay = (text) => text.replace(/[./]/g, (mark) => (mark === "." ? "/" : "."));
  // Rows such as contacts of a company, which the admin adds in the browser.
  const counts = () => document.querySelectorAll("[name$=-TOTAL_FORMS]");

  function addRows(rows) {
    for (const count of counts()) {
      const add = `#${count.name.replace("-TOTAL_FORMS", "-group")} .add-row a`;
      for (let left = rows[count.name] - count.value; left > 0; left -= 1) {
        document.querySelector(add)?.click();
      }
    }
  }

  function leave(event) {
    if (event.metaKey || event.ctrlKey || event.shiftKey) return;
    event.preventDefault();
    const link = event.currentTarget;
    if (link.hasAttribute("aria-current")) return;
    if (link.closest("[data-in-place]")) return stay(link);
    const values = {};
    const rows = Object.fromEntries([...counts()].map(({ name, value }) => [name, value]));
    for (const [name, field] of Object.entries(fields())) {
      values[name] = ticks(field) ? field.checked
        : field.multiple && field.options ? [...field.selectedOptions].map(({ value }) => value)
        : "number" in field.dataset ? swapped(field.value)
        : field.classList.contains("vDateField") ? otherDay(field.value) : field.value;
    }
    const open = [...document.querySelectorAll("details")].map((part) => part.open);
    const kept = { path: location.pathname, at: Date.now(), rows, open, values, down: window.scrollY };
    try { sessionStorage.setItem(KEY, JSON.stringify(kept)); } catch { /* Then nothing is kept. */ }
    location.assign(link.href);
  }

  // During a call: only the navigation changes. The call goes on, in its own language.
  function stay(link) {
    const { language } = link.dataset;
    const secure = location.protocol === "https:" ? "; secure" : "";
    document.cookie = `lang=${language}; path=/; max-age=31536000; samesite=lax${secure}`;
    for (const other of link.parentElement.children) other.removeAttribute("aria-current");
    link.setAttribute("aria-current", "true");
    for (const item of document.querySelectorAll("[data-en][data-de]")) {
      item.textContent = item.dataset[language];
    }
    document.querySelector(".workbar").lang = language;
  }

  function arrive() {
    let kept = null;
    try {
      kept = JSON.parse(sessionStorage.getItem(KEY));
      sessionStorage.removeItem(KEY);
    } catch { return; }
    if (!kept || kept.path !== location.pathname) return;
    if (Date.now() - kept.at > SECONDS * 1000) return;
    addRows(kept.rows);
    document.querySelectorAll("details").forEach((part, place) => {
      part.open ||= Boolean(kept.open[place]);
    });
    for (const [name, field] of Object.entries(fields())) {
      if (!(name in kept.values)) continue;
      const value = kept.values[name];
      if (ticks(field)) field.checked = value;
      else if (Array.isArray(value)) {
        for (const option of field.options) option.selected = value.includes(option.value);
      } else field.value = value;
    }
    window.scrollTo(0, kept.down);
  }

  for (const link of document.querySelectorAll("[data-language]")) link.addEventListener("click", leave);
  // On "load" the admin's own scripts are ready to add rows.
  if (document.readyState === "complete") arrive();
  else window.addEventListener("load", arrive);
})();
