"use strict";

const start = document.querySelector("#start");
const stop = document.querySelector("#stop");
const mute = document.querySelector("#mute");
const muteLabel = document.querySelector("#mute-label");
const statusEl = document.querySelector("#status");
const durationEl = document.querySelector("#duration");
const micStatus = document.querySelector("#mic-status");
const activity = document.querySelector("#activity");
const audio = document.querySelector("#audio");
const play = document.querySelector("#play");
const profileCount = document.querySelector("#profile-count");
const profileQuestion = document.querySelector("#profile-question");
const profileAnswerWrap = document.querySelector("#profile-answer-wrap");
const profileSkip = document.querySelector("#profile-skip");
const profileNext = document.querySelector("#profile-next");
const profileStatus = document.querySelector("#profile-status");
let active = null;
let petProfile = {
  species: "Perro",
  pet_name: "Max",
  breed: "Criollo / Mestizo",
  age: 3,
  sex: "Hembra",
};
let profileStep = 0;
const profileFields = [
  {key: "species", question: "¿Qué especie es tu mascota?", type: "select",
    options: ["Perro", "Gato", "Caballo", "Bovino", "Oveja", "Cabra", "Cerdo", "Conejo", "Ave", "Reptil"]},
  {key: "pet_name", question: "¿Qué nombre ficticio quieres usar?", type: "text"},
  {key: "breed", question: "¿Sabes qué raza o tipo es?", type: "text"},
  {key: "age", question: "¿Qué edad aproximada tiene, en años?", type: "number"},
  {key: "sex", question: "¿Cuál es el sexo de tu mascota?", type: "select",
    options: ["Hembra", "Macho", "No sé"]},
];
const report = (message) => { statusEl.textContent = message; };
const setCallState = (state) => { document.body.dataset.callState = state; };

function renderProfileQuestion() {
  const field = profileFields[profileStep];
  const control = document.createElement(field.type === "select" ? "select" : "input");
  control.id = "profile-answer";
  control.name = field.key;
  control.setAttribute("aria-label", field.question);
  if (field.type === "select") {
    const options = [...field.options];
    if (petProfile[field.key] && !options.includes(petProfile[field.key])) {
      options.push(petProfile[field.key]);
    }
    options.forEach((value) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = value;
      control.append(option);
    });
  } else {
    control.type = field.type;
    control.maxLength = field.key === "pet_name" ? 50 : 70;
    if (field.type === "number") {
      control.min = "0";
      control.max = "100";
      control.step = "0.5";
    }
  }
  control.value = String(petProfile[field.key] ?? "");
  profileCount.textContent = `Pregunta ${profileStep + 1} de ${profileFields.length}`;
  profileQuestion.textContent = field.question;
  profileNext.textContent = profileStep === profileFields.length - 1
    ? "Guardar perfil" : "Guardar y continuar";
  profileAnswerWrap.replaceChildren(control);
}

async function loadPetProfile() {
  try {
    const response = await fetch("/profile");
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "No se pudo cargar el perfil.");
    petProfile = result.profile;
  } catch (error) {
    profileStatus.textContent = error.message || "No se pudo cargar el perfil compartido.";
  }
  renderProfileQuestion();
}

function advanceProfile() {
  if (profileStep === profileFields.length - 1) {
    profileStep = 0;
    profileStatus.textContent = "Terminaste las preguntas. Puedes editar el perfil cuando quieras.";
  } else {
    profileStep += 1;
    profileStatus.textContent = "";
  }
  renderProfileQuestion();
}

async function saveProfileAnswer() {
  const field = profileFields[profileStep];
  const answer = document.querySelector("#profile-answer");
  const value = field.type === "number" ? Number(answer.value) : answer.value.trim();
  if (field.type === "number" && (!Number.isFinite(value) || value < 0 || value > 100)) {
    profileStatus.textContent = "La edad debe estar entre 0 y 100 años.";
    return;
  }
  profileNext.disabled = true;
  profileSkip.disabled = true;
  try {
    const response = await fetch("/profile", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({[field.key]: value}),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "No se pudo guardar el perfil.");
    petProfile = result.profile;
    advanceProfile();
  } catch (error) {
    profileStatus.textContent = error.message || "No se pudo guardar el perfil.";
  } finally {
    profileNext.disabled = false;
    profileSkip.disabled = false;
  }
}

function updateDuration(call) {
  if (active !== call || !call.startedAt) return;
  const elapsed = Math.floor((Date.now() - call.startedAt) / 1000);
  const minutes = String(Math.floor(elapsed / 60)).padStart(2, "0");
  const seconds = String(elapsed % 60).padStart(2, "0");
  durationEl.textContent = `${minutes}:${seconds}`;
}

function end(message = "Llamada finalizada.") {
  const call = active;
  active = null;
  if (call) {
    clearTimeout(call.setupTimer);
    clearTimeout(call.durationTimer);
    clearInterval(call.clockInterval);
    call.controller.abort();
    call.mic?.getTracks().forEach((track) => track.stop());
    call.channel?.close();
    call.pc?.close();
  }
  audio.srcObject = null;
  play.hidden = true;
  start.hidden = false;
  start.disabled = false;
  stop.hidden = true;
  stop.disabled = true;
  mute.hidden = true;
  mute.disabled = true;
  mute.setAttribute("aria-pressed", "false");
  muteLabel.textContent = "Silenciar";
  durationEl.textContent = "00:00";
  micStatus.textContent = "Micrófono apagado";
  activity.textContent = "Español latinoamericano";
  setCallState("idle");
  report(message);
}

async function respondToKnowledgeCall(call, event) {
  if (!event.call_id || active !== call) return;
  let output;
  try {
    const args = JSON.parse(event.arguments || "{}");
    if (typeof args.query !== "string" || !args.query.trim()) {
      throw new Error("La búsqueda llegó sin una pregunta válida.");
    }
    activity.textContent = "Consultando la biblioteca de ALMA…";
    const response = await fetch("/knowledge-search", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({query: args.query}),
      signal: call.controller.signal,
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "No se pudo consultar la biblioteca.");
    output = result;
    const sourceCount = Array.isArray(result.sources) ? result.sources.length : 0;
    activity.textContent = sourceCount
      ? `Biblioteca consultada · ${sourceCount} fuente${sourceCount === 1 ? "" : "s"}`
      : "La biblioteca no encontró fuentes para esta pregunta";
  } catch (error) {
    if (active !== call) return;
    output = {error: error.message || "No se pudo consultar la biblioteca de ALMA."};
    activity.textContent = "No se pudo consultar la biblioteca";
  }
  if (active !== call || call.channel?.readyState !== "open") return;
  call.channel.send(JSON.stringify({
    type: "conversation.item.create",
    item: {
      type: "function_call_output",
      call_id: event.call_id,
      output: JSON.stringify(output),
    },
  }));
  call.channel.send(JSON.stringify({type: "response.create"}));
}

async function respondToProfileSave(call, event) {
  if (!event.call_id || active !== call) return;
  let output;
  try {
    const updates = JSON.parse(event.arguments || "{}");
    activity.textContent = "Actualizando el perfil compartido…";
    const response = await fetch("/profile", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(updates),
      signal: call.controller.signal,
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "No se pudo guardar el perfil.");
    petProfile = result.profile;
    renderProfileQuestion();
    profileStatus.textContent = "Alma actualizó el perfil que confirmaste.";
    activity.textContent = "Perfil compartido actualizado";
    output = {saved_fields: Object.keys(updates), status: "Perfil actualizado."};
  } catch (error) {
    if (active !== call) return;
    output = {error: error.message || "No se pudo actualizar el perfil."};
    activity.textContent = "No se pudo actualizar el perfil";
  }
  if (active !== call || call.channel?.readyState !== "open") return;
  call.channel.send(JSON.stringify({
    type: "conversation.item.create",
    item: {
      type: "function_call_output",
      call_id: event.call_id,
      output: JSON.stringify(output),
    },
  }));
  call.channel.send(JSON.stringify({type: "response.create"}));
}

async function setup() {
  if (active) return;
  if (!navigator.mediaDevices?.getUserMedia || !globalThis.RTCPeerConnection) {
    report("Abre esta prueba en un navegador compatible desde localhost.");
    return;
  }
  const call = {controller: new AbortController(), connected: false};
  active = call;
  setCallState("connecting");
  start.hidden = true;
  start.disabled = true;
  stop.hidden = false;
  stop.disabled = false;
  mute.hidden = true;
  mute.disabled = true;
  report("Llamando a ALMA…");
  micStatus.textContent = "Solicitando acceso al micrófono…";
  activity.textContent = "Conexión privada en este dispositivo";
  try {
    const mic = await navigator.mediaDevices.getUserMedia({
      audio: {echoCancellation: true, noiseSuppression: true}
    });
    if (active !== call) {
      mic.getTracks().forEach((track) => track.stop());
      return;
    }
    call.mic = mic;
    micStatus.textContent = "Micrófono activo";
    report("Conectando con ALMA…");
    call.setupTimer = setTimeout(() => {
      if (active === call) end("La conexión tardó demasiado. Inténtalo de nuevo.");
    }, 32000);
    const pc = call.pc = new RTCPeerConnection();
    pc.addEventListener("track", ({track, streams}) => {
      if (active !== call) return;
      audio.srcObject = streams[0] ?? new MediaStream([track]);
      audio.play().catch(() => { if (active === call) play.hidden = false; });
    });
    pc.addEventListener("connectionstatechange", () => {
      if (active === call && ["failed", "closed"].includes(pc.connectionState)) {
        end("La llamada se desconectó. Puedes volver a intentarlo.");
      }
    });
    mic.getTracks().forEach((track) => pc.addTrack(track, mic));
    const channel = call.channel = pc.createDataChannel("oai-events");
    channel.addEventListener("open", () => {
      if (active !== call) return;
      call.connected = true;
      clearTimeout(call.setupTimer);
      setCallState("connected");
      mute.hidden = false;
      mute.disabled = false;
      report("En llamada con ALMA");
      call.startedAt = Date.now();
      updateDuration(call);
      call.clockInterval = setInterval(() => updateDuration(call), 1000);
      call.durationTimer = setTimeout(() => {
        if (active === call) end("Terminó el límite de 5 minutos de la prueba.");
      }, 300000);
      channel.send(JSON.stringify({type: "response.create"}));
    });
    channel.addEventListener("message", ({data}) => {
      if (active !== call) return;
      let event;
      try {
        event = JSON.parse(data);
      } catch {
        return;
      }
      if (event.type === "error") {
        end("La llamada se interrumpió. Vuelve a intentarlo.");
      } else if (
        event.type === "response.function_call_arguments.done" &&
        event.name === "search_alma_knowledge"
      ) {
        respondToKnowledgeCall(call, event).catch(() => {
          if (active === call) end("No se pudo completar la búsqueda de ALMA.");
        });
      } else if (
        event.type === "response.function_call_arguments.done" &&
        event.name === "save_pet_profile"
      ) {
        respondToProfileSave(call, event).catch(() => {
          if (active === call) end("No se pudo actualizar el perfil compartido.");
        });
      }
    });
    channel.addEventListener("close", () => {
      if (active === call) end("Llamada desconectada.");
    });
    const offer = await pc.createOffer();
    if (active !== call) return;
    await pc.setLocalDescription(offer);
    if (active !== call) return;
    const res = await fetch("/session", {
      method: "POST",
      headers: {"Content-Type": "application/sdp"},
      body: pc.localDescription.sdp,
      signal: call.controller.signal,
    });
    const answer = await res.text();
    if (active !== call) return;
    if (!res.ok) throw new Error(answer || "No se pudo abrir la llamada.");
    await pc.setRemoteDescription({type: "answer", sdp: answer});
  } catch (error) {
    if (active !== call) return;
    end(error.name === "NotAllowedError"
      ? "No hay permiso de micrófono. Habilítalo en el navegador e inténtalo de nuevo."
      : (error.message || "No se pudo abrir la llamada."));
  }
}

start.addEventListener("click", setup);
stop.addEventListener("click", () => end());
profileSkip.addEventListener("click", advanceProfile);
profileNext.addEventListener("click", saveProfileAnswer);
mute.addEventListener("click", () => {
  if (!active?.mic) return;
  const tracks = active.mic.getAudioTracks();
  const shouldMute = tracks.some((track) => track.enabled);
  tracks.forEach((track) => { track.enabled = !shouldMute; });
  mute.setAttribute("aria-pressed", String(shouldMute));
  muteLabel.textContent = shouldMute ? "Activar micrófono" : "Silenciar";
  micStatus.textContent = shouldMute ? "Micrófono silenciado" : "Micrófono activo";
});
play.addEventListener("click", () => audio.play().then(() => { play.hidden = true; })
  .catch(() => report("El navegador no pudo reproducir el sonido.")));
window.addEventListener("pagehide", () => end());
loadPetProfile();
