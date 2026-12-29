"use strict";
// The microphone is requested in exactly one place, and only for a call with consent.
const base = document.body.dataset.base;
const byId = (id) => document.getElementById(id);
const words = JSON.parse(byId("words").textContent);  // In the language of the call.
const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, name) => values[name]);
const LOUD = 0.015, SILENCE_MS = 900, MAX_MS = 25000, NOTHING_MS = 9000;
let audio, stream, capture = null, over = false;
let turn = Number(document.body.dataset.turn || 0);

function show(text, live = false) {
  byId("status").textContent = text;
  byId("status").classList.toggle("live", live);
}

function log(who, text, note = "") {
  const item = document.createElement("li");
  item.className = who;
  item.textContent = (who === "prospect" ? words.you : words.assistant) + text;
  if (note) {
    const details = document.createElement("details");
    details.append(Object.assign(document.createElement("summary"), { textContent: words.timing }), note);
    item.append(details);
  }
  byId("log").append(item);
}

async function send(path, body) {
  const response = await fetch(base + path, {
    method: "POST", body, headers: { "X-CSRFToken": document.body.dataset.token },
  });
  const data = await response.json().catch(() => ({ error: words.bad_answer }));
  if (!response.ok) throw new Error(data.error || words.error + " " + response.status);
  return data;
}

async function play(sound) {
  if (!sound) return;
  const bytes = Uint8Array.from(atob(sound), (c) => c.charCodeAt(0));
  const source = audio.createBufferSource();
  source.buffer = await audio.decodeAudioData(bytes.buffer);
  source.connect(audio.destination);
  await new Promise((resolve) => { source.onended = resolve; source.start(); });
}

function listen() {
  // Resolves with one statement: speech followed by a short silence.
  return new Promise((resolve) => {
    const input = audio.createMediaStreamSource(stream);
    const node = audio.createScriptProcessor(4096, 1, 1);
    const chunks = [], started = performance.now();
    let lastLoud = 0;
    const finish = () => {
      if (!capture) return;
      capture = null;
      node.disconnect(); input.disconnect();
      byId("done").disabled = true;
      resolve(wav(chunks, audio.sampleRate));
    };
    node.onaudioprocess = (event) => {
      const data = event.inputBuffer.getChannelData(0);
      chunks.push(new Float32Array(data));
      const now = performance.now();
      if (Math.sqrt(data.reduce((sum, v) => sum + v * v, 0) / data.length) > LOUD) lastLoud = now;
      const quiet = lastLoud ? now - lastLoud > SILENCE_MS : now - started > NOTHING_MS;
      if (quiet || now - started > MAX_MS) finish();
    };
    capture = finish;
    byId("done").disabled = false;
    input.connect(node); node.connect(audio.destination);
  });
}

function hangUp() {
  over = true;
  if (stream) stream.getTracks().forEach((track) => track.stop());
  if (byId("controls")) byId("controls").hidden = true;
  if (byId("begin")) byId("begin").hidden = true;
  byId("delete").textContent = words.delete_later;  // The call is over.
  show(words.ended);
}

function showResult({ summary, outcome, next_step }) {
  byId("outcome").textContent = outcome ? `: ${outcome}` : "";
  byId("next-step").textContent = next_step;
  byId("summary").textContent = summary;
  byId("result").hidden = !summary;
}

async function answer(data) {
  const s = data.seconds;
  const note = s.listen === undefined ? "" :
    fill(words.times, s);
  log("assistant", data.text, note);
  if (data.ended) {
    hangUp();
    showResult(data);
  } else show(words.speaking);
  // The text is on the page, so a sound that cannot be played ends nothing.
  await play(data.sound).catch(() => {});
}

async function talk() {
  while (!over) {
    show(words.listening, true);
    const recording = await listen();
    if (over) return;
    show(words.wait);
    // Only the sending is repeated, with the same number: the server answers it only once.
    const path = `turn/${turn + 1}/`;
    let data;
    try {
      data = await send(path, recording).catch(() => send(path, recording));
    } catch (error) {
      hangUp();
      byId("controls").hidden = false;
      show(`${error.message} ${words.open_after_error}`);
      return;
    }
    turn = data.turn;
    log("prospect", data.heard || words.nothing_heard);
    await answer(data);
  }
}

async function checkTools() {
  const data = await fetch(base + "status/").then((r) => r.json()).catch(() => null);
  if (data && !data.missing.length) return;
  const what = data ? data.missing.join(", ") : words.check_failed;
  byId("missing").textContent = fill(words.missing, { what });
  byId("missing").hidden = false;
}

if (byId("missing")) checkTools();

if (byId("controls")) {
  if (byId("begin")) byId("begin").onclick = async () => {
    byId("begin").disabled = true;
    audio = new AudioContext();
    try {
      const data = await send("disclosure/");
      log("assistant", data.text);
      byId("consent").hidden = false;
      await play(data.sound).catch(() => {});
    } catch (error) { show(error.message); byId("begin").disabled = false; }
  };
  if (byId("disagree")) byId("disagree").onclick = async () => {
    byId("consent").hidden = true;
    try {
      await answer(await send("consent/", new URLSearchParams({ agreed: "no" })));
    } catch (error) {
      byId("consent").hidden = false;
      show(words.no_not_saved);
    }
  };
  if (byId("agree")) byId("agree").onclick = async () => {
    byId("consent").hidden = true;
    try {
      const data = await send("consent/", new URLSearchParams({ agreed: "yes" }));
      if (!(await openMicrophone())) return;
      await answer(data);
      await talk();
    } catch (error) {
      hangUp();
      await end(words.cancelled + reason(error));
    }
  };
  if (byId("resume")) byId("resume").onclick = async () => {
    byId("resume").disabled = true;
    audio = new AudioContext();
    try {
      if (!(await openMicrophone())) return;
      await talk();
    } catch (error) {
      hangUp();
      byId("controls").hidden = false;
      byId("resume").disabled = false;
      over = false;
      show(words.microphone_missing + reason(error));
    }
  };
  byId("done").onclick = () => capture && capture();
  byId("stop").onclick = async () => {
    hangUp();
    if (byId("resume")) byId("resume").disabled = true;
    if (capture) capture();
    await end(words.ended);
  };
}

if (byId("delete")) byId("delete").onclick = async () => {  // Also there after the call.
  hangUp();
  if (byId("resume")) byId("resume").disabled = true;
  if (capture) capture();
  await end(words.ended_deleted, true);
};

async function end(message, remove = false) {
  // Tell the server. If that fails, say so and keep the button, or the call would stay open.
  try {
    const data = await send("stop/", new URLSearchParams({ delete: remove ? "yes" : "no" }));
    log("assistant", data.text);
    showResult(data);
    show(message);
    byId("deletion").hidden = remove;  // After a normal end the recording can still be deleted.
  } catch (error) {
    if (byId("controls")) byId("controls").hidden = false;
    byId("deletion").hidden = false;
    if (remove) return show(words.delete_failed);
    show(words.stop_failed);
  }
}

function reason(error) {
  return error.name === "NotAllowedError" ? words.microphone_denied : error.message;
}

async function openMicrophone() {
  // Only after consent: from the consent button, or when a call with consent goes on.
  byId("deletion").hidden = false;
  const opened = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
  });
  if (over) {  // Stopped while the browser was still asking for permission.
    opened.getTracks().forEach((track) => track.stop());
    return false;
  }
  stream = opened;
  byId("controls").hidden = false;
  return true;
}
