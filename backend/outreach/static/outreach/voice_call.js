"use strict";
// The microphone is requested in exactly one place: after the consent button was pressed.
const base = document.body.dataset.base;
const byId = (id) => document.getElementById(id);
const LOUD = 0.015, SILENCE_MS = 900, MAX_MS = 25000, NOTHING_MS = 9000;
let audio, stream, capture = null, turn = 0, over = false;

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
  byId("controls").hidden = true;
  show("Gespräch beendet. Das Mikrofon ist aus.");
}

async function answer(data) {
  const s = data.seconds;
  const note = s.listen === undefined ? "" :
    `Hören ${s.listen} s, Verstehen ${s.understand} s, Sprechen ${s.speak} s`;
  log("assistant", data.text, note);
  if (data.ended) hangUp(); else show("KI spricht. Es wird nicht aufgenommen.");
  await play(data.sound);
}

async function talk() {
  while (!over) {
    show("Mikrofon ist an. Bitte sprechen.", true);
    const recording = await listen();
    if (over) return;
    show("Einen Moment …");
    for (let attempt = 1; ; attempt += 1) {
      try {
        const data = await send(`turn/${turn + 1}/`, recording);
        turn = data.turn;
        log("prospect", data.heard || "(nichts verstanden)");
        await answer(data);
        break;
      } catch (error) {
        // The same turn number is safe to send again: the server answers it only once.
        if (attempt === 2) { show(error.message); hangUp(); show(error.message); return; }
      }
    }
  }
}

if (byId("begin")) {
  byId("begin").onclick = async () => {
    byId("begin").disabled = true;
    audio = new AudioContext();
    try {
      const data = await send("disclosure/");
      log("assistant", data.text);
      byId("consent").hidden = false;
      await play(data.sound);
    } catch (error) { show(error.message); byId("begin").disabled = false; }
  };
  byId("disagree").onclick = async () => {
    byId("consent").hidden = true;
    const data = await send("consent/", new URLSearchParams({ agreed: "no" }));
    await answer(data);
  };
  byId("agree").onclick = async () => {
    byId("consent").hidden = true;
    try {
      const data = await send("consent/", new URLSearchParams({ agreed: "yes" }));
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
      });
      byId("controls").hidden = false;
      await answer(data);
      await talk();
    } catch (error) {
      await send("stop/").catch(() => {});
      hangUp();
      show("Abgebrochen: " + error.message);
    }
  };
  byId("done").onclick = () => capture && capture();
  byId("stop").onclick = async () => {
    hangUp();
    if (capture) capture();
    log("assistant", (await send("stop/")).text);
  };
}
