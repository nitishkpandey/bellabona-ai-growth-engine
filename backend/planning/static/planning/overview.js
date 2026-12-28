"use strict";
// Keeps the four numbers of each campaign current through GET /api/v1/overview/. The page works
// without this file: the server has already written the numbers.
const overview = document.querySelector(".overview");
const panels = [...overview.querySelectorAll("[data-campaign]")];
const PATIENCE_MS = 10000;
let latest = null;

function say(panel, text) {
  panel.querySelector("[data-status]").textContent = text;
}

// The tables and buttons belong to the city, persona and run the page was opened with. Numbers of
// another selection never go beside them.
function update(panel, campaign, time) {
  const { city, persona, run } = panel.dataset;
  const places = [...panel.querySelectorAll("[data-count]")];
  const same = campaign && campaign.city === city && campaign.persona === persona
    && (campaign.run_id || "") === run
    && places.every((place) => Number.isInteger(campaign[place.dataset.count]));
  if (!same) {
    say(panel, "The city, persona, saved run or your access has changed since this page was "
      + "opened. Reload the page.");
    return;
  }
  if (campaign.state === "no_saved_run") {
    say(panel, `No saved run for ${city}, ${persona}. Checked at ${time}.`);
    return;
  }
  for (const place of places) {
    place.querySelector("b").textContent = campaign[place.dataset.count];
  }
  say(panel, `Numbers checked at ${time}.`);
}

async function check() {
  if (latest) latest.abort();
  const mine = latest = new AbortController();
  const timer = setTimeout(() => mine.abort(), PATIENCE_MS);
  try {
    const response = await fetch(overview.dataset.api, {
      credentials: "same-origin", cache: "no-store", signal: mine.signal,
    });
    if (!response.ok) throw new Error(`Status ${response.status}`);
    const { campaigns } = await response.json();
    if (mine !== latest) return;
    const time = new Date().toLocaleTimeString("en-GB");
    for (const panel of panels) {
      update(panel, campaigns.find(({ id }) => String(id) === panel.dataset.campaign), time);
    }
  } catch {
    if (mine !== latest) return; // A newer request has taken over.
    for (const panel of panels) {
      say(panel, "The numbers could not be checked. They are from when this page was opened "
        + "or last checked. Reload the page to try again.");
    }
  } finally {
    clearTimeout(timer);
  }
}

if (panels.length) {
  check();
  document.addEventListener("visibilitychange", () => { if (!document.hidden) check(); });
  window.addEventListener("pageshow", (event) => { if (event.persisted) check(); });
}
