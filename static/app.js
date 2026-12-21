const form = document.querySelector("#tts-form");
const statusEl = document.querySelector("#status");
const logEl = document.querySelector("#log");
const audioEl = document.querySelector("#audio");
const downloadLink = document.querySelector("#download-link");
const submitButton = document.querySelector("#submit");
const loadVoicesButton = document.querySelector("#load-voices");
const voiceSelect = document.querySelector("#voice_id");
const remoteSettings = document.querySelector("#remote-settings");
const refAudioInput = document.querySelector("#ref_audio");
const fileLabel = document.querySelector("#file-label");

const setStatus = (message) => {
  statusEl.textContent = message;
};

const setLog = (message, isError = false) => {
  logEl.textContent = message;
  logEl.classList.toggle("error", isError);
};

const getSelectedMode = () => new FormData(form).get("mode") || "standard";

const updateMode = () => {
  remoteSettings.classList.toggle("is-hidden", getSelectedMode() !== "remote");
};

const voicesUrl = () => {
  const data = new FormData(form);
  const params = new URLSearchParams();
  for (const key of ["mode", "emotion", "api_base", "model_name"]) {
    const value = data.get(key);
    if (value) params.set(key, value);
  }
  return `/api/voices?${params.toString()}`;
};

const loadVoices = async () => {
  loadVoicesButton.disabled = true;
  setStatus("Loading voices");
  setLog("Loading preset voices...");

  try {
    const response = await fetch(voicesUrl());
    const data = await response.json();
    if (!data.ok) throw new Error(data.error || "Cannot load voices");

    voiceSelect.innerHTML = '<option value="">Default voice</option>';
    for (const voice of data.voices) {
      const option = document.createElement("option");
      option.value = voice.id;
      option.textContent = `${voice.description} (${voice.id})`;
      voiceSelect.append(option);
    }
    setStatus("Ready");
    setLog(`Loaded ${data.voices.length} preset voices.`);
  } catch (error) {
    setStatus("Needs SDK");
    setLog(error.message, true);
  } finally {
    loadVoicesButton.disabled = false;
  }
};

form.addEventListener("change", (event) => {
  if (event.target.name === "mode") updateMode();
});

refAudioInput.addEventListener("change", () => {
  fileLabel.textContent = refAudioInput.files[0]?.name || "Reference audio";
});

loadVoicesButton.addEventListener("click", loadVoices);

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  submitButton.disabled = true;
  audioEl.hidden = true;
  downloadLink.hidden = true;
  setStatus("Synthesizing");
  setLog("Generating audio...");

  try {
    const response = await fetch("/api/synthesize", {
      method: "POST",
      body: new FormData(form),
    });
    const data = await response.json();
    if (!data.ok) throw new Error(data.error || "Synthesis failed");

    const result = data.result;
    audioEl.src = result.audio_url;
    audioEl.hidden = false;
    downloadLink.href = result.audio_url;
    downloadLink.download = result.file_name;
    downloadLink.hidden = false;

    const details = [
      `Saved: ${result.file_name}`,
      `Mode: ${result.mode}`,
      `Emotion: ${result.emotion}`,
      result.used_clone ? "Voice: cloned reference" : `Voice: ${result.used_voice || "default"}`,
      ...normalizationLines(result.text_normalization, result.spoken_text),
    ];
    setStatus("Ready");
    setLog(details.join("\n"));
  } catch (error) {
    setStatus("Error");
    setLog(error.message, true);
  } finally {
    submitButton.disabled = false;
  }
});

const previewButton = document.querySelector("#preview-normalize");
const vaiStatusEl = document.querySelector("#vai-status");

function normalizationLines(norm, spokenText) {
  if (!norm) return [];
  const lines = [`VAI-1.3: ${norm.provider === "vai" ? "on" : "off"} (${norm.reason})`];
  if (norm.provider === "vai") {
    lines.push(`Batches: ${norm.batches}, corrections: ${norm.corrections}, tokens: ${norm.usage.prompt_tokens}/${norm.usage.completion_tokens}`);
  }
  for (const problem of norm.problems || []) lines.push(`! ${problem}`);
  if (norm.changed && spokenText) lines.push("", "Text đã đọc:", spokenText);
  return lines;
}

previewButton.addEventListener("click", async () => {
  previewButton.disabled = true;
  setStatus("Normalizing");
  setLog("Đang chuẩn hóa bằng VAI-1.3...");
  try {
    const data = new FormData(form);
    const response = await fetch("/api/normalize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: data.get("text"), normalize: data.get("normalize") }),
    });
    const body = await response.json();
    if (!body.ok) throw new Error(body.error || "Normalize failed");
    const result = body.result;
    setStatus("Ready");
    setLog([...normalizationLines(result), "", result.changed ? "Text sẽ đọc:" : "Text sẽ đọc (không đổi):", result.text].join("\n"));
  } catch (error) {
    setStatus("Error");
    setLog(error.message, true);
  } finally {
    previewButton.disabled = false;
  }
});

const loadVaiStatus = async () => {
  try {
    const body = await (await fetch("/api/llm/status")).json();
    const s = body.text_normalization;
    vaiStatusEl.textContent = !s.enabled ? "(đang tắt)" : s.configured ? `(bật, ${s.model})` : "(bật, thiếu .env)";
  } catch {
    vaiStatusEl.textContent = "";
  }
};

updateMode();
loadVaiStatus();
