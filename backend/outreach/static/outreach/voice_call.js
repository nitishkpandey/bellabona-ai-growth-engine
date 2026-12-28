"use strict";
// The microphone is requested in exactly one place, and only for a call with consent.
const base = document.body.dataset.base;
const byId = (id) => document.getElementById(id);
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
  item.textContent = (who === "prospect" ? "Sie: " : "KI: ") + text;
  if (note) item.append(Object.assign(document.createElement("small"), { textContent: note }));
  byId("log").append(item);
}

async function send(path, body) {
  const response = await fetch(base + path, {
    method: "POST", body, headers: { "X-CSRFToken": document.body.dataset.token },
  });
  const data = await response.json().catch(() => ({ error: "Unerwartete Antwort." }));
  if (!response.ok) throw new Error(data.error || "Fehler " + response.status);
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

function wav(chunks, rate) {
  const length = chunks.reduce((sum, chunk) => sum + chunk.length, 0);
  const view = new DataView(new ArrayBuffer(44 + length * 2));
  const word = (at, text) => [...text].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
  word(0, "RIFF"); view.setUint32(4, 36 + length * 2, true); word(8, "WAVEfmt ");
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true);
  view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  word(36, "data"); view.setUint32(40, length * 2, true);
  let at = 44;
  for (const chunk of chunks) for (const value of chunk) {
    view.setInt16(at, Math.max(-1, Math.min(1, value)) * 32767, true); at += 2;
  }
  return new Blob([view], { type: "audio/wav" });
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
  show("Gespräch beendet. Das Mikrofon ist aus.");
}

async function answer(data) {
  const s = data.seconds;
  const note = s.listen === undefined ? "" :
    `Hören ${s.listen} s, Verstehen ${s.understand} s, Sprechen ${s.speak} s`;
  log("assistant", data.text, note);
  if (data.ended) hangUp(); else show("KI spricht. Es wird nicht aufgenommen.");
  // The text is on the page, so a sound that cannot be played ends nothing.
  await play(data.sound).catch(() => {});
}

async function talk() {
  while (!over) {
    show("Mikrofon ist an. Bitte sprechen.", true);
    const recording = await listen();
    if (over) return;
    show("Einen Moment …");
    // Only the sending is repeated, with the same number: the server answers it only once.
    const path = `turn/${turn + 1}/`;
    let data;
    try {
      data = await send(path, recording).catch(() => send(path, recording));
    } catch (error) {
      hangUp();
      byId("controls").hidden = false;
      show(error.message + " Das Gespräch ist noch offen. Bitte beenden oder die Seite neu laden.");
      return;
    }
    turn = data.turn;
    log("prospect", data.heard || "(nichts verstanden)");
    await answer(data);
  }
}

async function checkTools() {
  const data = await fetch(base + "status/").then((r) => r.json()).catch(() => null);
  if (data && !data.missing.length) return;
  const what = data ? data.missing.join(", ") : "Prüfung fehlgeschlagen";
  byId("missing").textContent = `Sprechen ist gerade nicht möglich. Es fehlt: ${what}. ` +
    "Hinweis und Einwilligung funktionieren als Text, und das Gespräch lässt sich beenden.";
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
      show("Ihr Nein wurde nicht gespeichert. Es wird nichts aufgenommen. Bitte noch einmal wählen.");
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
      await end("Abgebrochen: " + error.message);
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
      show("Das Mikrofon ist nicht verfügbar: " + error.message);
    }
  };
  byId("done").onclick = () => capture && capture();
  byId("stop").onclick = async () => {
    hangUp();
    if (byId("resume")) byId("resume").disabled = true;
    if (capture) capture();
    await end("Gespräch beendet. Das Mikrofon ist aus.");
  };
}

if (byId("delete")) byId("delete").onclick = async () => {  // Also there after the call.
  hangUp();
  if (byId("resume")) byId("resume").disabled = true;
  if (capture) capture();
  await end("Gespräch beendet und Aufnahme gelöscht. Das Mikrofon ist aus.", true);
};

async function end(message, remove = false) {
  // Tell the server. If that fails, say so and keep the button, or the call would stay open.
  try {
    log("assistant", (await send("stop/", new URLSearchParams({ delete: remove ? "yes" : "no" }))).text);
    show(message);
    byId("deletion").hidden = remove;  // After a normal end the recording can still be deleted.
  } catch (error) {
    if (byId("controls")) byId("controls").hidden = false;
    byId("deletion").hidden = false;
    if (remove) return show("Das Mikrofon ist aus, aber die Aufnahme wurde nicht gelöscht. Bitte erneut löschen.");
    show("Das Mikrofon ist aus, aber das Ende wurde nicht gespeichert. Bitte erneut beenden.");
  }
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
