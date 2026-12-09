const assert = require("node:assert/strict");
const {test} = require("node:test");
const {readFileSync} = require("node:fs");
const vm = require("node:vm");

function browser({micError, sessionError, knowledgeResult, clinicResult, profileMode, savedProfile} = {}) {
  const el = () => Object.assign(new EventTarget(), {
    textContent:"",
    disabled:false,
    hidden:false,
    children:[],
    play:async()=>{},
    setAttribute(name,value){this[name]=value;},
    replaceChildren(...children){this.children=children;},
    append(child){this.children.push(child);},
  });
  const [start, stop, mute, muteLabel, status, duration, micStatus, activity, audio, play, window, channel,
    profileCount, profileQuestion, profileAnswerWrap, profileSkip, profileNext, profileStatus] =
    Array.from({length:18},el);
  const body = {dataset:{}};
  body.dataset.profileMode = profileMode || "";
  const profilePrivacy = el();
  const map = {
    "#start":start,"#stop":stop,"#mute":mute,"#mute-label":muteLabel,
    "#status":status,"#duration":duration,"#mic-status":micStatus,
    "#activity":activity,"#audio":audio,"#play":play,
    "#profile-count":profileCount,"#profile-question":profileQuestion,
    "#profile-answer-wrap":profileAnswerWrap,"#profile-skip":profileSkip,
    "#profile-next":profileNext,"#profile-status":profileStatus,
    "#profile-privacy":profilePrivacy,
  };
  const track = {stopped:false, enabled:true, stop(){this.stopped=true;}};
  const sent = [];
  const requests = [];
  const storage = new Map();
  if (savedProfile) storage.set("alma-live-pet-profile-v1", JSON.stringify(savedProfile));
  let profile = {species:"Perro",pet_name:"Max",breed:"Criollo",age:3,sex:"Hembra"};
  let closed;
  channel.readyState = "open";
  channel.send = (value) => { sent.push(JSON.parse(value)); };
  channel.close = () => { channel.readyState = "closed"; };
  class Peer extends EventTarget {
    createDataChannel(){return channel;}
    async createOffer(){return {sdp:"test-offer"};}
    async setLocalDescription(offer){this.localDescription=offer;}
    addTrack(){}
    async setRemoteDescription(offer){
      assert.equal(offer.sdp,"test-answer");
      channel.dispatchEvent(new Event("open"));
    }
    close(){closed=true;}
  }
  const sandbox = {
    document:{
      querySelector:(key)=>key==="#profile-answer" ? profileAnswerWrap.children[0] : map[key],
      createElement:(tag)=>Object.assign(el(),{tagName:tag.toUpperCase()}),
      body,
    },
    localStorage:{
      getItem:(key)=>storage.get(key) ?? null,
      setItem:(key,value)=>storage.set(key,value),
    },
    window,
    AbortController,
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
    Date,
    navigator:{mediaDevices:{getUserMedia:async()=>{
      if(micError)throw Object.assign(new Error(),{name:"NotAllowedError"});
      return {getTracks:()=>[track],getAudioTracks:()=>[track]};
    }}},
    RTCPeerConnection:Peer,
    fetch:async(path,options)=>{
      requests.push({path,options});
      if(path==="/profile" && (!options || options.method!=="POST")) {
        return {ok:true,json:async()=>({profile,revision:1})};
      }
      if(path==="/profile") {
        profile={...profile,...JSON.parse(options.body)};
        return {ok:true,json:async()=>({profile,revision:2})};
      }
      if(path==="/knowledge-search") {
        return {
          ok:!knowledgeResult?.error,
          json:async()=>knowledgeResult || {text:"Respuesta de la biblioteca.",sources:[]},
        };
      }
      if(path==="/clinic-search") {
        return {
          ok:!clinicResult?.error,
          json:async()=>clinicResult || {
            text:"No pude verificar reseñas de Google Maps.",
            sources:[],
            google_maps_source_available:false,
            radius_miles:5,
          },
        };
      }
      if(path==="/hangup") {
        return {ok:true,json:async()=>({status:"closed"})};
      }
      return {
        ok:!sessionError,
        text:async()=>sessionError||"test-answer",
        headers:{
          get:(name)=>name==="X-ALMA-Session-Token" && profileMode==="browser"
            ? "a".repeat(32) : null,
        },
      };
    },
  };
  vm.createContext(sandbox);
  vm.runInContext(readFileSync(__dirname+"/voice.js","utf8"),sandbox);
  return {
    sandbox,status,duration,micStatus,activity,track,start,stop,mute,requests,sent,channel,
    profileAnswerWrap,profileNext,profileSkip,profileStatus,
    profilePrivacy,storage,
    get closed(){return closed;},
  };
}

test("opens a call and releases the mic when it ends",async()=>{
  const b=browser();
  await vm.runInContext("setup()",b.sandbox);
  assert.match(b.status.textContent,/En llamada/);
  assert.equal(b.duration.textContent,"00:00");
  assert.equal(b.track.stopped,false);
  b.stop.dispatchEvent(new Event("click"));
  assert.equal(b.track.stopped,true);
  assert.equal(b.closed,true);
  assert.equal(b.start.hidden,false);
});

test("permission denial returns to idle with a useful error",async()=>{
  const b=browser({micError:true});
  await vm.runInContext("setup()",b.sandbox);
  assert.match(b.status.textContent,/No hay permiso/);
  assert.equal(b.start.disabled,false);
  assert.equal(b.track.stopped,false);
});

test("failed session releases the mic",async()=>{
  const b=browser({sessionError:"No se pudo abrir la llamada."});
  await vm.runInContext("setup()",b.sandbox);
  assert.match(b.status.textContent,/No se pudo abrir/);
  assert.equal(b.track.stopped,true);
});

test("routes Realtime knowledge calls to the local vector search endpoint",async()=>{
  const b=browser({knowledgeResult:{text:"Respuesta sustentada.",sources:[{title:"guia.pdf"}]}});
  await vm.runInContext("setup()",b.sandbox);
  b.channel.dispatchEvent(new MessageEvent("message",{data:JSON.stringify({
    type:"response.function_call_arguments.done",
    name:"search_alma_knowledge",
    call_id:"call-1",
    arguments:JSON.stringify({query:"¿Qué recomienda la guía?"}),
  })}));
  await new Promise((resolve)=>setTimeout(resolve,0));
  const search = b.requests.find((item)=>item.path==="/knowledge-search");
  assert.ok(search);
  assert.deepEqual(JSON.parse(search.options.body),{query:"¿Qué recomienda la guía?"});
  const output = b.sent.find((item)=>item.type==="conversation.item.create");
  assert.equal(output.item.type,"function_call_output");
  assert.equal(output.item.call_id,"call-1");
  assert.match(output.item.output,/Respuesta sustentada/);
  assert.ok(b.sent.filter((item)=>item.type==="response.create").length >= 2);
  assert.match(b.activity.textContent,/1 fuente/);
  b.stop.dispatchEvent(new Event("click"));
});

test("routes spoken clinic searches and reports Google Maps source presence",async()=>{
  const b=browser({profileMode:"browser",clinicResult:{
    text:"Google Maps muestra reseñas para la Clínica Norte.",
    sources:[{title:"Google Maps",url:"https://www.google.com/maps/place/clinic"}],
    google_maps_source_available:true,
    radius_miles:5,
  }});
  await vm.runInContext("setup()",b.sandbox);
  b.channel.dispatchEvent(new MessageEvent("message",{data:JSON.stringify({
    type:"response.function_call_arguments.done",
    name:"search_veterinary_clinics",
    call_id:"clinic-call-1",
    arguments:JSON.stringify({location_type:"zip",location:"33139"}),
  })}));
  await new Promise((resolve)=>setTimeout(resolve,0));
  const search = b.requests.find((item)=>item.path==="/clinic-search");
  assert.ok(search);
  assert.deepEqual(JSON.parse(search.options.body),{
    location_type:"zip",
    location:"33139",
    profile:{
      species:"",
      pet_name:"",
      breed:"",
      age:null,
      sex:"",
    },
  });
  const output = b.sent.find((item)=>item.type==="conversation.item.create");
  assert.equal(output.item.call_id,"clinic-call-1");
  assert.match(output.item.output,/google_maps_source_available/);
  assert.match(b.activity.textContent,/radio objetivo 5 mi/);
  b.stop.dispatchEvent(new Event("click"));
});

test("saves spoken profile answers through the shared local profile endpoint",async()=>{
  const b=browser();
  await vm.runInContext("setup()",b.sandbox);
  b.channel.dispatchEvent(new MessageEvent("message",{data:JSON.stringify({
    type:"response.function_call_arguments.done",
    name:"save_pet_profile",
    call_id:"profile-call-1",
    arguments:JSON.stringify({species:"Gato",pet_name:"Luna"}),
  })}));
  await new Promise((resolve)=>setTimeout(resolve,0));
  const save = b.requests.find((item)=>item.path==="/profile" && item.options?.method==="POST");
  assert.ok(save);
  assert.deepEqual(JSON.parse(save.options.body),{species:"Gato",pet_name:"Luna"});
  const output = b.sent.find((item)=>item.type==="conversation.item.create");
  assert.equal(output.item.call_id,"profile-call-1");
  assert.match(output.item.output,/Perfil actualizado/);
  assert.match(b.profileStatus.textContent,/actualizó el perfil/);
  b.stop.dispatchEvent(new Event("click"));
});

test("saves one interactive profile answer then advances to the next question",async()=>{
  const b=browser();
  await new Promise((resolve)=>setTimeout(resolve,0));
  const species = b.profileAnswerWrap.children[0];
  assert.equal(species.value,"Perro");
  await vm.runInContext("saveProfileAnswer()",b.sandbox);
  assert.equal(b.profileNext.disabled,false);
  assert.equal(b.profileAnswerWrap.children[0].name,"pet_name");
  assert.ok(b.requests.some((item)=>item.path==="/profile" && item.options?.method==="POST"));
});

test("public voice profile stays in this browser and is sent with session setup",async()=>{
  const b=browser({profileMode:"browser"});
  await new Promise((resolve)=>setTimeout(resolve,0));
  assert.equal(b.profilePrivacy.textContent,
    "El perfil se conserva en este navegador y se envía a OpenAI para dar contexto; no se comparte con otros visitantes ni se sincroniza con el chat.");
  assert.equal(b.requests.length,0);
  const species = b.profileAnswerWrap.children[0];
  assert.equal(species.value,"");
  species.value = "Gato";
  await vm.runInContext("saveProfileAnswer()",b.sandbox);
  const saved = JSON.parse(b.storage.get("alma-live-pet-profile-v1"));
  assert.equal(saved.species,"Gato");
  assert.equal(b.profileAnswerWrap.children[0].name,"pet_name");

  await vm.runInContext("setup()",b.sandbox);
  const session = b.requests.find((item)=>item.path==="/session");
  assert.equal(session.options.headers["Content-Type"],"application/json");
  assert.deepEqual(JSON.parse(session.options.body),{
    sdp:"test-offer",
    profile:saved,
  });
  b.stop.dispatchEvent(new Event("click"));
});

test("public voice leaves an omitted age unset instead of assuming zero",async()=>{
  const b=browser({profileMode:"browser"});
  await new Promise((resolve)=>setTimeout(resolve,0));
  await vm.runInContext("profileStep = 3; renderProfileQuestion();",b.sandbox);
  assert.equal(b.profileAnswerWrap.children[0].value,"");
  await vm.runInContext("saveProfileAnswer()",b.sandbox);
  const saved = JSON.parse(b.storage.get("alma-live-pet-profile-v1"));
  assert.equal(saved.age,null);
});

test("public voice tool profile updates do not write to the shared server profile",async()=>{
  const b=browser({profileMode:"browser"});
  await vm.runInContext("setup()",b.sandbox);
  b.channel.dispatchEvent(new MessageEvent("message",{data:JSON.stringify({
    type:"response.function_call_arguments.done",
    name:"save_pet_profile",
    call_id:"browser-profile-call",
    arguments:JSON.stringify({species:"Gato",pet_name:"Luna"}),
  })}));
  await new Promise((resolve)=>setTimeout(resolve,0));
  const saved = JSON.parse(b.storage.get("alma-live-pet-profile-v1"));
  assert.equal(saved.species,"Gato");
  assert.equal(saved.pet_name,"Luna");
  assert.equal(b.requests.some((item)=>item.path==="/profile"),false);
  b.stop.dispatchEvent(new Event("click"));
});
