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
const profilePrivacy = document.querySelector("#profile-privacy");
const profileMode = document.body.dataset.profileMode || "shared";
const profileStorageKey = "alma-live-pet-profile-v1";
const maxCallSeconds = Number(document.body.dataset.maxCallSeconds) || 300;
let active = null;
const defaultPetProfile = {
  species: "",
  pet_name: "",
  breed: "",
  age: null,
  sex: "",
};
let petProfile = {...defaultPetProfile};
let profileStep = 0;
const profileFields = [
  {key: "species", question: "¿Qué especie es tu mascota?", type: "select",
    options: ["", "Perro", "Gato", "Caballo", "Bovino", "Oveja", "Cabra", "Cerdo", "Conejo", "Ave", "Reptil"]},
  {key: "pet_name", question: "¿Cómo se llama tu mascota?", type: "text"},
  {key: "breed", question: "¿Sabes qué raza o tipo es?", type: "text"},
  {key: "age", question: "¿Qué edad aproximada tiene, en años?", type: "number"},
  {key: "sex", question: "¿Cuál es el sexo de tu mascota?", type: "select",
    options: ["Hembra", "Macho", "No sé"]},
];
const report = (message) => { statusEl.textContent = message; };
const setCallState = (state) => { document.body.dataset.callState = state; };

function validateProfileUpdates(updates) {
  if (!updates || typeof updates !== "object" || Array.isArray(updates)) {
    throw new Error("Los datos del perfil no son válidos.");
  }
  const allowedFields = new Set(["species", "pet_name", "breed", "age", "sex"]);
  const cleaned = {};
  for (const [field, value] of Object.entries(updates)) {
    if (!allowedFields.has(field)) throw new Error("El perfil contiene datos no permitidos.");
    if (field === "age") {
      if (value !== null && (typeof value !== "number" || !Number.isFinite(value) || value < 0 || value > 100)) {
        throw new Error("La edad debe estar entre 0 y 100 años.");
      }
      cleaned[field] = value;
      continue;
    }
    if (typeof value !== "string") throw new Error("Los datos del perfil no son válidos.");
    const text = value.trim();
    const limit = field === "pet_name" ? 50 : field === "breed" ? 70 : field === "species" ? 60 : 30;
    if (text.length > limit) throw new Error("La respuesta es demasiado larga.");
    cleaned[field] = text;
  }
  return cleaned;
}

function saveBrowserProfile(updates) {
  const nextProfile = {...petProfile, ...validateProfileUpdates(updates)};
  localStorage.setItem(profileStorageKey, JSON.stringify(nextProfile));
  petProfile = nextProfile;
  return petProfile;
}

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
      option.textContent = value || "Selecciona una especie";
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
  if (profileMode === "browser") {
    try {
      const saved = localStorage.getItem(profileStorageKey);
      petProfile = saved
        ? {...defaultPetProfile, ...validateProfileUpdates(JSON.parse(saved))}
        : {...defaultPetProfile};
      profilePrivacy.textContent =
        "El perfil se conserva en este navegador y se envía a OpenAI para dar contexto; no se comparte con otros visitantes ni se sincroniza con el chat.";
    } catch (error) {
      petProfile = {...defaultPetProfile};
      profileStatus.textContent = error.message || "No se pudo cargar el perfil del navegador.";
    }
    renderProfileQuestion();
    return;
  }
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
  const rawValue = answer.value.trim();
  const value = field.type === "number"
    ? rawValue === "" ? null : Number(rawValue)
    : rawValue;
  if (field.type === "number" && value !== null &&
      (!Number.isFinite(value) || value < 0 || value > 100)) {
    profileStatus.textContent = "La edad debe estar entre 0 y 100 años.";
    return;
  }
  profileNext.disabled = true;
  profileSkip.disabled = true;
  try {
    if (profileMode === "browser") {
      saveBrowserProfile({[field.key]: value});
      advanceProfile();
      return;
    }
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
    if (call.serverSessionToken) {
      fetch("/hangup", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({session_token: call.serverSessionToken}),
        keepalive: true,
      }).then((response) => {
        if (!response.ok) throw new Error("No se pudo confirmar el cierre remoto.");
      }).catch(() => {
        profileStatus.textContent =
          "El servidor finalizará la llamada dentro del límite de 5 minutos.";
      });
    }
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
      body: JSON.stringify({
        query: args.query,
        ...(profileMode === "browser" ? {profile: petProfile} : {}),
      }),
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

async function respondToClinicCall(call, event) {
  if (!event.call_id || active !== call) return;
  let output;
  try {
    const args = JSON.parse(event.arguments || "{}");
    if (
      !["zip", "city"].includes(args.location_type) ||
      typeof args.location !== "string" ||
      !args.location.trim()
    ) {
      throw new Error("Indica un ZIP o una ciudad para buscar clínicas.");
    }
    activity.textContent = "Buscando clínicas y reseñas disponibles…";
    const response = await fetch("/clinic-search", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        location_type: args.location_type,
        location: args.location,
        ...(profileMode === "browser" ? {profile: petProfile} : {}),
      }),
      signal: call.controller.signal,
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "No se pudo buscar clínicas.");
    output = result;
    activity.textContent = result.google_maps_source_available
      ? `Búsqueda web · radio objetivo ${result.radius_miles} mi · fuente de Google Maps`
      : "Búsqueda web · no se verificaron reseñas de Google Maps";
  } catch (error) {
    if (active !== call) return;
    output = {error: error.message || "No se pudo buscar clínicas."};
    activity.textContent = "No se pudo completar la búsqueda de clínicas";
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
    activity.textContent = profileMode === "browser"
      ? "Actualizando el perfil de este navegador…"
      : "Actualizando el perfil compartido…";
    if (profileMode === "browser") {
      saveBrowserProfile(updates);
      renderProfileQuestion();
      profileStatus.textContent = "Alma actualizó el perfil que confirmaste.";
      activity.textContent = "Perfil de este navegador actualizado";
      output = {saved_fields: Object.keys(updates), status: "Perfil actualizado."};
    } else {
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
    }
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
    report("Abre esta prueba en un navegador compatible desde una conexión segura.");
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
      }, maxCallSeconds * 1000);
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
        event.name === "search_veterinary_clinics"
      ) {
        respondToClinicCall(call, event).catch(() => {
          if (active === call) end("No se pudo completar la búsqueda de clínicas.");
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
    const isBrowserProfile = profileMode === "browser";
    const res = await fetch("/session", {
      method: "POST",
      headers: {"Content-Type": isBrowserProfile ? "application/json" : "application/sdp"},
      body: isBrowserProfile
        ? JSON.stringify({sdp: pc.localDescription.sdp, profile: petProfile})
        : pc.localDescription.sdp,
      signal: call.controller.signal,
    });
    const answer = await res.text();
    if (active !== call) return;
    if (!res.ok) throw new Error(answer || "No se pudo abrir la llamada.");
    if (isBrowserProfile) {
      call.serverSessionToken = res.headers.get("X-ALMA-Session-Token");
      if (!call.serverSessionToken) {
        throw new Error("El servidor no pudo configurar el cierre seguro de la llamada.");
      }
    }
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
