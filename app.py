"""ALMA Web v0.7 — PetsRWise AI assistant for animal wellness information.

ALMA is not a veterinarian and does not provide diagnoses or direct vet calls.
Keeps the user's working terminal alma_chat.py and .env untouched.
"""
from __future__ import annotations

import base64
import hashlib
import html
import os
from pathlib import Path
import inspect
import json
from urllib.parse import urlsplit

import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv
from openai import OpenAI, OpenAIError
from PIL import Image

from alma_backend import AlmaProfile, ask_alma, possible_emergency, emergency_message, vector_ids_from_env
from alma_profile_store import (
    DEFAULT_PROFILE,
    is_shared_profile_complete,
    load_shared_profile,
    mark_shared_profile_complete,
    save_shared_profile,
)
from alma_voice import DEFAULT_SPEED, synthesize_reply, transcribe_recording
from vet_report import (
    build_vet_report_pdf,
    summarize_owner_messages,
    vet_report_filename,
)

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
for secret_name in (
    "OPENAI_API_KEY", "ALMA_VECTOR_STORE_IDS", "ALMA_VECTOR_STORE_ID", "ALMA_MODEL",
    "ALMA_LIVE_VOICE_URL",
):
    if not os.getenv(secret_name):
        try:
            secret_value = st.secrets[secret_name]
            if secret_value:
                os.environ[secret_name] = str(secret_value)
        except Exception:
            pass
ASSETS = ROOT / "assets"
LOGO = ASSETS / "petsrwise_logo_original.png"
ICON = ASSETS / "petsrwise_icon.png"
AVATAR = ASSETS / "portrait_mockup.png"
SPECIES_CHOICES = {
    "Perro": "Dog", "Gato": "Cat", "Caballo": "Horse", "Bovino": "Cattle",
    "Oveja": "Sheep", "Cabra": "Goat", "Cerdo": "Pig", "Conejo": "Rabbit",
    "Ave": "Bird", "Reptil": "Reptile",
}


def uri(filename: str) -> str:
    path = ASSETS / filename
    mime = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".svg": "image/svg+xml",
    }.get(path.suffix.lower(), "image/png")
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"



def follow_chat_response(enabled: bool) -> None:
    """Follow new response content; let readers scroll up without being pulled back."""
    components.html(
        """<script>
        (() => {
            const doc = window.parent.document;
            const host = window.parent;
            if (host.__almaChatFollowCleanup) host.__almaChatFollowCleanup();
            let following = FOLLOW_ENABLED;
            let frame = 0;
            let disposed = false;
            const reducedMotion = host.matchMedia('(prefers-reduced-motion: reduce)').matches;
            const messages = () => doc.querySelectorAll('[data-testid="stChatMessage"]');
            function follow() {
                frame = 0;
                if (!following || disposed) return;
                const list = messages();
                const latest = list[list.length - 1];
                if (latest) latest.scrollIntoView({block: 'end', behavior: reducedMotion ? 'instant' : 'smooth'});
            }
            function schedule() {
                if (following && !frame) frame = host.requestAnimationFrame(follow);
            }
            const observed = new WeakSet();
            const resize = new host.ResizeObserver(schedule);
            function watchMessages() {
                messages().forEach(message => {
                    message.style.scrollMarginBottom = '140px';
                    if (!observed.has(message)) { resize.observe(message); observed.add(message); }
                });
            }
            const root = doc.querySelector('[data-testid="stMain"]') || doc.querySelector('[data-testid="stAppViewContainer"]');
            if (!root) return;
            const mutations = new host.MutationObserver(() => { watchMessages(); schedule(); });
            mutations.observe(root, {childList: true, subtree: true, characterData: true});
            const wheel = event => { if (event.deltaY < 0) following = false; };
            const keyboard = event => {
                if (event.target.closest('input, textarea, [contenteditable="true"]')) return;
                if (['ArrowUp', 'PageUp', 'Home'].includes(event.key)) following = false;
            };
            let touchY = null;
            const touchStart = event => { touchY = event.touches[0]?.clientY ?? null; };
            const touchMove = event => {
                if (touchY !== null && event.touches[0]?.clientY > touchY + 5) following = false;
            };
            doc.addEventListener('wheel', wheel, {passive: true});
            doc.addEventListener('keydown', keyboard);
            doc.addEventListener('touchstart', touchStart, {passive: true});
            doc.addEventListener('touchmove', touchMove, {passive: true});
            const cleanup = () => {
                disposed = true;
                mutations.disconnect(); resize.disconnect(); host.cancelAnimationFrame(frame);
                doc.removeEventListener('wheel', wheel); doc.removeEventListener('keydown', keyboard);
                doc.removeEventListener('touchstart', touchStart); doc.removeEventListener('touchmove', touchMove);
                if (host.__almaChatFollowCleanup === cleanup) delete host.__almaChatFollowCleanup;
            };
            host.__almaChatFollowCleanup = cleanup;
            window.addEventListener('pagehide', cleanup, {once: true});
            watchMessages(); schedule();
        })();
        </script>""".replace("FOLLOW_ENABLED", "true" if enabled else "false"),
        height=0,
    )


def esc(s: str) -> str:
    return html.escape(str(s), quote=True)


def tr(es: str, en: str, language: str) -> str:
    return es if language == "Español" else en


def clear_vet_report_draft() -> None:
    st.session_state["vet_report_open"] = False
    st.session_state.pop("vet_report_summary", None)
    st.session_state.pop("vet_report_confirmed", None)
    for field in ("pet_name", "species", "breed", "age", "sex"):
        st.session_state.pop(f"vet_report_{field}", None)


PROFILE_WIDGET_KEYS = {
    "species": "mobile_species",
    "pet_name": "mobile_pet_name",
    "breed": "mobile_breed",
    "age": "mobile_age",
    "sex": "mobile_sex",
}
PROFILE_QUESTIONS = {
    "species": ("¿Qué especie es tu mascota?", "What species is your pet?"),
    "pet_name": ("¿Cómo se llama tu mascota?", "What is your pet's name?"),
    "breed": ("¿Sabes qué raza o tipo es?", "Do you know the breed or type?"),
    "age": ("¿Qué edad aproximada tiene, en años?", "About how old is your pet, in years?"),
    "sex": ("¿Cuál es el sexo de tu mascota?", "What is your pet's sex?"),
}
PROFILE_FIELDS_ORDER = tuple(PROFILE_QUESTIONS)
PROFILE_SPECIES_PROMPT = "Selecciona la especie"
OPTIONAL_PROFILE_SKIPS = {"breed": "No sé", "age": None, "sex": "No sé"}
PROFILE_WIZARD_VERSION = 2


def begin_profile_wizard() -> None:
    st.session_state.pet_profile_wizard_active = True
    st.session_state.pet_profile_wizard_step = 0
    st.session_state._pet_profile_wizard_version = PROFILE_WIZARD_VERSION
    for field, widget_key in PROFILE_WIDGET_KEYS.items():
        value = st.session_state.get(
            widget_key, shared_pet_profile[field]
        )
        if not shared_profile_complete and field in ("species", "pet_name") and value == DEFAULT_PROFILE[field]:
            value = PROFILE_SPECIES_PROMPT if field == "species" else ""
        if not shared_profile_complete and field in ("breed", "sex") and value == DEFAULT_PROFILE[field]:
            value = OPTIONAL_PROFILE_SKIPS[field]
        if field == "age":
            st.session_state.pet_wizard_age_unknown = value is None or (
                not shared_profile_complete and value == DEFAULT_PROFILE["age"]
            )
            value = DEFAULT_PROFILE["age"] if value is None else value
        st.session_state[f"pet_wizard_{field}"] = value


def finish_profile_setup() -> bool:
    try:
        mark_shared_profile_complete()
    except ValueError as ex:
        st.error(str(ex))
        return False
    st.session_state.pet_profile_wizard_done = True
    return True


def render_profile_wizard(language: str) -> None:
    step = st.session_state.pet_profile_wizard_step
    field = PROFILE_FIELDS_ORDER[step]
    question_es, question_en = PROFILE_QUESTIONS[field]
    wizard_key = f"pet_wizard_{field}"
    with st.container(border=True):
        st.caption(
            tr(f"Pregunta {step + 1} de {len(PROFILE_FIELDS_ORDER)}",
               f"Question {step + 1} of {len(PROFILE_FIELDS_ORDER)}", language)
        )
        st.progress((step + 1) / len(PROFILE_FIELDS_ORDER))
        question = tr(question_es, question_en, language)
        if field == "species":
            wizard_species = list(SPECIES_CHOICES)
            if not shared_profile_complete:
                wizard_species.insert(0, PROFILE_SPECIES_PROMPT)
            current_species = st.session_state[wizard_key]
            if current_species not in wizard_species:
                wizard_species.append(current_species)
            st.selectbox(
                question,
                wizard_species,
                format_func=lambda value: value if language == "Español" else SPECIES_CHOICES.get(value, value),
                key=wizard_key,
            )
        elif field == "pet_name":
            st.text_input(question, max_chars=50, key=wizard_key)
        elif field == "breed":
            st.text_input(question, max_chars=70, key=wizard_key)
        elif field == "age":
            st.checkbox(
                tr("No sé la edad", "I don't know the age", language),
                key="pet_wizard_age_unknown",
            )
            st.number_input(
                question,
                min_value=0.0,
                max_value=100.0,
                step=0.5,
                key=wizard_key,
                disabled=st.session_state.pet_wizard_age_unknown,
            )
        else:
            st.selectbox(question, ["Hembra", "Macho", "No sé"], key=wizard_key)
        if not shared_profile_complete:
            st.caption(
                tr(
                    "Para comenzar son obligatorios la especie y el nombre de tu mascota. Puedes omitir raza, edad y sexo.",
                    "Your pet's species and name are required to begin. Breed, age and sex are optional.",
                    language,
                )
            )
        else:
            st.caption(
                tr("Puedes omitir cualquier pregunta y usar los datos reales de tu mascota.",
                   "You can skip any question and use your pet's actual details.", language)
            )
        back_col, skip_col, next_col = st.columns(3)
        with back_col:
            if st.button(
                tr("Anterior", "Back", language),
                key="pet_wizard_previous",
                disabled=step == 0,
            ):
                st.session_state.pet_profile_wizard_step -= 1
                st.rerun()
        with skip_col:
            optional_or_editing = shared_profile_complete or field not in ("species", "pet_name")
            if st.button(
                tr("Saltar", "Skip", language),
                key="pet_wizard_skip",
                disabled=not optional_or_editing,
            ):
                if not shared_profile_complete:
                    save_shared_profile({field: OPTIONAL_PROFILE_SKIPS[field]})
                    if field == "age":
                        st.session_state.pet_wizard_age_unknown = True
                    st.session_state["_shared_profile_revision"] = -1
                if step == len(PROFILE_FIELDS_ORDER) - 1:
                    if not shared_profile_complete:
                        if not finish_profile_setup():
                            return
                    st.session_state.pet_profile_wizard_active = False
                else:
                    st.session_state.pet_profile_wizard_step += 1
                st.rerun()
        with next_col:
            is_final_step = step == len(PROFILE_FIELDS_ORDER) - 1
            if is_final_step and not shared_profile_complete:
                label = tr("Guardar perfil y comenzar", "Save profile and start chat", language)
            else:
                label = tr("Guardar perfil", "Save profile", language) if is_final_step else tr("Siguiente", "Next", language)
            if st.button(label, type="primary", key="pet_wizard_next"):
                value = st.session_state[wizard_key]
                if field == "species" and value == PROFILE_SPECIES_PROMPT:
                    st.warning(tr("Selecciona la especie para continuar.", "Select a species to continue.", language))
                    return
                if field == "pet_name" and not value.strip():
                    st.warning(tr("Escribe el nombre de tu mascota para continuar.", "Enter your pet's name to continue.", language))
                    return
                if field == "age" and st.session_state.pet_wizard_age_unknown:
                    value = None
                save_shared_profile({field: value})
                st.session_state["_shared_profile_revision"] = -1
                if is_final_step:
                    if not shared_profile_complete:
                        if not finish_profile_setup():
                            return
                    st.session_state.pet_profile_wizard_active = False
                else:
                    st.session_state.pet_profile_wizard_step += 1
                st.rerun()
    if st.button(
        tr("Cerrar cuestionario", "Close questionnaire", language),
        key="pet_wizard_cancel",
    ):
        st.session_state.pet_profile_wizard_active = False
        st.rerun()


st.set_page_config(
    page_title="ALMA | PetsRWise",
    page_icon=Image.open(ICON),
    layout="wide",
    initial_sidebar_state="collapsed",
    menu_items={"About": "ALMA / PetsRWise — asistente de IA para orientación general; no sustituye atención veterinaria."},
)

wordmark_font = base64.b64encode((ASSETS / "HeyComic.otf").read_bytes()).decode("ascii")
poppins_weights = {
    400: "Poppins-Regular.ttf",
    500: "Poppins-Medium.ttf",
    600: "Poppins-SemiBold.ttf",
    700: "Poppins-Bold.ttf",
}
poppins_font_faces = "".join(
    "@font-face{font-family:PetsRWisePoppins;"
    f"src:url(data:font/truetype;base64,{base64.b64encode((ASSETS / 'fonts' / filename).read_bytes()).decode('ascii')}) "
    f'format("truetype");font-weight:{weight};font-style:normal;font-display:swap;' + '}'
    for weight, filename in poppins_weights.items()
)
st.markdown(
    "<style>@font-face{font-family:PetsRWiseHeyComics;src:url(data:font/otf;base64,"
    + wordmark_font
    + ") format('opentype');font-weight:400;font-style:normal;font-display:swap;}"
    + poppins_font_faces
    + ".stApp,button,input,textarea,select{font-family:PetsRWisePoppins,sans-serif!important;}"
    + "h1,h2,h3,h4,h5,h6{font-family:PetsRWisePoppins,sans-serif!important;}"
    + ".prw-home-voice-cta,.prw-live-voice-link{font-family:PetsRWisePoppins,sans-serif!important;}"
    + ".prw-wordmark{font-size:1.12em;color:#EF4A9B!important;font-family:PetsRWiseHeyComics,sans-serif!important;font-weight:400!important;letter-spacing:0;line-height:1.15;}</style>",
    unsafe_allow_html=True,
)

st.markdown("""
<style>
:root{--pink:#EF2990;--pink2:#EE4A9C;--rose:#FFF0F7;--ink:#192036;--muted:#687187;--edge:#EEE9F0;}
.stApp{background-color:#FFFDFC!important;background-image:radial-gradient(circle at 12% 18%,rgba(239,41,144,.055) 0 16px,transparent 17px),radial-gradient(circle at 78% 10%,rgba(239,41,144,.045) 0 12px,transparent 13px),radial-gradient(circle at 88% 72%,rgba(239,41,144,.055) 0 18px,transparent 19px),linear-gradient(135deg,#FFF8FB 0%,#FFFDFC 48%,#FFF4FA 100%)!important;}
[data-testid="stAppViewContainer"]:before{content:"🐾  ·  🐾  ·  🐾";position:fixed;right:34px;top:92px;font-size:2.2rem;color:rgba(239,41,144,.10);letter-spacing:42px;transform:rotate(-18deg);pointer-events:none;z-index:0;}
[data-testid="stSidebar"]{background:white;border-right:1px solid #F0EDF3;}
[data-testid="stSidebar"] .block-container{padding-top:1.5rem;}
[data-testid="stSidebar"] [data-testid="stImage"] img{max-width:174px;object-fit:contain;object-position:left;}
[data-testid="stSidebar"] .stRadio > div{gap:.42rem;}
[data-testid="stSidebar"] [role="radiogroup"] label{background:#FFF;border-radius:13px;padding:.52rem .75rem;}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked){background:#FFF0F7;color:#B61F74;}
.stButton button{border-radius:13px!important;border:1px solid #EDE5EC!important;font-weight:650!important;min-height:41px;}
.prw-live-voice-link{display:flex;align-items:center;justify-content:center;width:100%;min-height:41px;padding:.45rem .75rem;border:1px solid #EDE5EC;border-radius:13px;background:#FFF0F7;color:#A91E60;font-weight:650;text-align:center;text-decoration:none!important;}
.prw-live-voice-link:hover{border-color:#EF2990;color:#8E1550;}
.prw-live-voice-link:focus-visible{outline:2px solid #EF2990;outline-offset:2px;}
[data-testid="stChatMessage"]{background:rgba(255,255,255,.96)!important;border:1px solid #F3DDE8!important;border-radius:20px!important;box-shadow:0 6px 18px #A73A7012!important;}
[data-testid="stChatMessage"] p{line-height:1.55;font-family:'PetsRWisePoppins',sans-serif!important;}
[data-testid="stChatMessage"] [data-testid="stChatMessageAvatarAssistant"] img,[data-testid="stChatMessage"] [data-testid="stChatMessageAvatarUser"] img{object-fit:cover!important;border-radius:50%!important;}
[data-testid="stChatInput"]{position:fixed!important;z-index:1000!important;left:calc(19rem + 2.1rem)!important;right:2.1rem!important;bottom:1.35rem!important;max-width:none!important;background:transparent!important;padding:0!important;}
[data-testid="stChatInput"] > div{max-width:none!important;border-radius:26px!important;border:1px solid #E7DFE6!important;background:#FFFFFF!important;box-shadow:0 8px 28px #34213718!important;min-height:58px!important;}
[data-testid="stChatInput"] textarea{min-height:58px!important;max-height:120px!important;border:0!important;border-radius:26px!important;padding:15px 18px!important;font-family:'PetsRWisePoppins',sans-serif!important;font-size:.96rem!important;resize:none!important;}
[data-testid="stChatInput"] button{border-radius:50%!important;}
/* Match conversation and welcome options to the typing field. */
.st-key-alma_main_content [data-testid="stMarkdownContainer"] p,
.st-key-alma_main_content [data-testid="stMarkdownContainer"] li,
.st-key-alma_main_content .stButton button,
.st-key-alma_main_content .stButton button p,
.st-key-alma_main_content .prw-hero-sub,
[data-testid="stChatMessage"] [data-testid="stMarkdownContainer"],
[data-testid="stChatInput"] textarea{
  font-family:'PetsRWisePoppins',sans-serif!important;
  font-size:.96rem!important;
  font-weight:400!important;
  line-height:1.55!important;
}

[data-testid="stExpander"]{border:1px solid #EFE6EE;border-radius:14px;background:#fff;}
[data-testid="stAlert"]{border-radius:14px;}
[data-testid="stTextInput"] input,[data-testid="stSelectbox"]>div{border-radius:12px;}
.prw-bar{display:flex;justify-content:flex-start;align-items:center;gap:11px;padding:4px 0 14px;margin-bottom:8px;border-bottom:1px solid #F2EEF3;height:64px;overflow:hidden;}
.prw-brand{display:flex;align-items:center;gap:10px;height:52px;}
.prw-sidebar-brand{display:flex;align-items:center;gap:12px;margin:0 0 20px;}
.prw-sidebar-brand img{width:60px;height:60px;object-fit:contain;flex-shrink:0;}
.prw-sidebar-brand-name{font-size:21px;font-weight:750;line-height:1.2;color:#262332;}
.prw-sidebar-brand-name b{color:#2563EB;font-family:PetsRWiseHeyComics,sans-serif!important;font-weight:400!important;letter-spacing:0;}
.prw-sidebar-brand-lab{font-size:13px;font-weight:600;letter-spacing:.04em;color:#62596B;margin-top:5px;}
.prw-brand-logo{width:56px;height:56px;max-width:56px;max-height:56px;object-fit:contain;border-radius:11px;}
.prw-brand-name{font-size:1.32rem;font-weight:900;color:#24283B;letter-spacing:-.04em;line-height:1;white-space:nowrap;}
.prw-brand-name b{color:#2563EB;font-family:PetsRWiseHeyComics,sans-serif!important;font-weight:400!important;letter-spacing:0;}
.prw-brand-lab{display:block;font-size:.62rem;color:#7E6676;font-weight:850;letter-spacing:.12em;text-transform:uppercase;margin-top:5px;}
.prw-hero{background:linear-gradient(110deg,#FCE7F1,#FFF9FC 54%,#EEF3FF);border-radius:25px;padding:18px 22px;display:grid;grid-template-columns:minmax(75px,100px) minmax(0,1fr) minmax(145px,175px) minmax(85px,110px);gap:14px;align-items:center;border:1px solid #F1E5F0;margin-bottom:17px;min-height:205px;overflow:hidden;}
.prw-hero-copy{min-width:0;}
.prw-alma-photo{display:block;width:100%;height:142px;object-fit:cover;object-position:center 24%;border:3px solid #fff;border-radius:25px 25px 18px 18px;background:#fff0f7;box-shadow:0 8px 18px #9F4D9620;}
.prw-robot{display:block;width:100%;height:166px;object-fit:contain;filter:drop-shadow(0 9px 14px #9F4D9630);}
.prw-hero-eyebrow{display:block;color:#E92787;font-size:.62rem;font-weight:850;letter-spacing:.11em;text-transform:uppercase;margin-bottom:5px;}
.prw-hero-title{padding:0!important;font-size:clamp(1.55rem,2.5vw,2.05rem);font-weight:750;letter-spacing:-.045em;line-height:1.08;margin:0 0 7px;color:#192036;}
.prw-hero-title b{color:#F32588;}
.prw-hero-sub{font-size:.86rem;color:#3F4354;line-height:1.45;}
.prw-hero-chat{display:inline-flex;align-items:center;gap:9px;margin-top:10px;padding:6px 11px;border:1px solid #303043;border-radius:12px;background:#fff;color:#25283A!important;font-size:.72rem;font-weight:700;text-decoration:none!important;box-shadow:0 2px 6px #35273A0A;}
.prw-hero-chat:hover{border-color:#E92787;color:#A91E60!important;background:#FFF8FB;}
.prw-hero-chat:focus-visible{outline:3px solid #A91E60;outline-offset:3px;}
.prw-hero-pill{display:block;color:#A15C7B;font-size:.66rem;font-weight:650;margin-top:8px;}
.prw-hero-features{list-style:none;margin:0;padding:0 0 0 15px;border-left:1px solid #EBDCE8;display:grid;gap:7px;min-width:0;}
.prw-hero-features li{display:flex;align-items:center;gap:7px;min-width:0;padding:6px 8px;border:1px solid #F0E7F0;border-radius:12px;background:#FFFFFFD9;color:#383447;font-size:.67rem;font-weight:650;line-height:1.25;}
.prw-feature-icon{display:inline-flex;align-items:center;justify-content:center;flex:0 0 17px;width:17px;height:17px;border-radius:6px;background:#FFF0F7;color:#E92787;font-size:.72rem;font-weight:800;}
.prw-home-voice-cta{display:inline-flex;align-items:center;justify-content:center;min-height:44px;margin-top:14px;padding:10px 16px;border:1px solid #E92787;border-radius:14px;background:#E92787;color:#fff!important;font-size:.9rem;font-weight:650;text-decoration:none!important;box-shadow:0 5px 14px #E9278726;transition:background .15s ease,transform .15s ease;}
.prw-home-voice-cta:hover{background:#C91D70;transform:translateY(-1px);}
.prw-home-voice-cta:focus-visible{outline:3px solid #8E1550;outline-offset:3px;}
.prw-home-voice-help{margin:8px 0 0!important;color:#6C5A68;font-size:.8rem!important;}
h2.prw-quick-title{padding:0!important;margin:0 0 10px!important;color:#25283A!important;font-size:1.08rem!important;line-height:1.35!important;font-weight:600!important;letter-spacing:-.02em!important;}
.st-key-prw_quick_actions [data-testid="stColumn"]{min-width:0;padding:12px 12px 8px;border:1px solid #F0E4EC;border-radius:18px;background:#fff;box-shadow:0 4px 14px #48223A0A;transition:border-color .15s ease,box-shadow .15s ease;}
.st-key-prw_quick_actions [data-testid="stColumn"]:hover{border-color:#EABBD2;box-shadow:0 8px 20px #48223A12;}
.prw-card-image{display:block;width:min(100%,220px);height:auto;object-fit:contain;border-radius:12px;margin:0 auto 8px;}
.st-key-prw_quick_actions .stButton button{min-height:46px!important;width:100%;border-radius:12px!important;background:#fff!important;color:#3B3040!important;font-size:.84rem!important;line-height:1.25!important;}
.st-key-prw_quick_actions .stButton button:hover{border-color:#E92787!important;background:#FFF6FA!important;color:#A91E60!important;}
.st-key-prw_quick_actions .stButton button:focus-visible{outline:3px solid #A91E60!important;outline-offset:2px;}
.st-key-vet_search,[data-testid="stForm"]{position:relative;height:auto;max-height:none;overflow:visible;background:#FFFFFF;border:1px solid #F2C7DC!important;border-radius:20px!important;padding:24px!important;}
[data-testid="stForm"] [data-testid="stWidgetLabel"] p{font-size:1rem!important;font-weight:700!important;color:#262332!important;}
[data-testid="stFormSubmitButton"] button{min-height:48px!important;width:100%!important;background:#EF2990!important;color:white!important;border-radius:12px!important;}
.prw-locator-intro{padding:24px;margin:12px 0 22px;background:#FFF0F7;border:1px solid #F2C7DC;border-radius:20px;}
.prw-locator-label{color:#A91E60;font-size:.8rem;font-weight:800;letter-spacing:.08em;}
.prw-locator-intro h1{font-size:clamp(1.7rem,3vw,2.3rem);line-height:1.15;color:#192036;margin:10px 0 14px;}
.prw-locator-intro p{font-size:1rem;color:#3F4354;line-height:1.6;}
.prw-locator-steps{font-size:.9rem;font-weight:700;line-height:1.7;color:#263D80;margin-top:16px;}
.prw-section{font-size:1.14rem;font-weight:800;letter-spacing:-.03em;margin:15px 0 8px;color:#24283B;}
.prw-muted{color:#788092;font-size:.84rem;line-height:1.5;}
.prw-alert{background:#FFF9FC;border:1px solid #F9DDEB;border-radius:17px;padding:16px 17px;color:#654859;font-size:.81rem;line-height:1.58;margin-top:8px;}
.prw-alert strong{color:#E02079;}
[data-testid="stForm"] [data-testid="stTextInput"] input{height:54px!important;border:1px solid #F2CFE1!important;border-radius:18px!important;background:#FFFFFF!important;box-shadow:none!important;font-size:.96rem!important;padding-left:14px!important;}
[data-testid="stAudioInput"]{width:60px!important;height:60px!important;max-height:60px!important;border-radius:50%!important;background:linear-gradient(135deg,#FFF0F7,#FFE2F0)!important;border:2px solid #EF2990!important;box-shadow:0 5px 14px #EF299033!important;overflow:hidden!important;}
[data-testid="stAudioInput"] button{width:60px!important;min-width:60px!important;height:60px!important;min-height:60px!important;border-radius:50%!important;border:0!important;background:transparent!important;font-size:1.65rem!important;padding:0!important;color:#C91A70!important;}
[data-testid="stAudioInput"] svg{width:24px!important;height:24px!important;}
[data-testid="stAudioInput"] > div:not(:first-child){display:none!important;}
.main .block-container{padding-bottom:7.5rem!important;}

div[data-testid="stVerticalBlock"][aria-label="alma_fixed_composer"],
div[data-testid="stElementContainer"]:has(> [aria-label="alma_fixed_composer"]){position:fixed!important;z-index:1000!important;left:calc(19rem + 2.1rem)!important;right:2.1rem!important;bottom:14px!important;}
[data-key="alma_fixed_composer"]{position:fixed!important;z-index:1000!important;left:calc(19rem + 2.1rem)!important;right:2.1rem!important;bottom:14px!important;height:72px!important;max-height:72px!important;overflow:hidden!important;background:linear-gradient(100deg,rgba(255,240,247,.98),rgba(255,250,253,.98))!important;border:1px solid #F1C8DE!important;border-radius:22px!important;padding:6px 8px!important;box-shadow:0 8px 28px #A73A701F!important;}

@media(max-width:768px){
  .prw-bar{height:56px;padding-bottom:10px;margin-bottom:10px;}
  .prw-hero{grid-template-columns:58px minmax(0,1fr) 64px;grid-template-areas:"alma copy robot" "features features features";gap:9px 8px;padding:12px!important;border-radius:19px!important;align-items:center;}
  .prw-alma-photo{grid-area:alma;height:104px;border-width:2px;border-radius:19px 19px 14px 14px;}
  .prw-robot{grid-area:robot;height:120px;}
  .prw-hero-copy{grid-area:copy;}
  .prw-hero .prw-hero-title{font-size:clamp(1.25rem,5vw,1.55rem)!important;letter-spacing:-.045em!important;line-height:1.1!important;margin:0 0 6px!important;white-space:normal;}
  .prw-hero-sub{font-size:.78rem;line-height:1.38;}
  .prw-hero-eyebrow{font-size:.56rem;margin-bottom:4px;}
  .prw-hero-chat{margin-top:8px;padding:6px 9px;font-size:.69rem;}
  .prw-hero-pill{font-size:.61rem;margin-top:6px;line-height:1.3;}
  .prw-hero-features{grid-area:features;padding:9px 0 0;border-left:0;border-top:1px solid #EBDCE8;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;}
  .prw-hero-features li{padding:5px 6px;font-size:.62rem;}
  .prw-feature-icon{flex-basis:16px;width:16px;height:16px;}
  .prw-home-voice-cta{width:auto;margin-top:8px;padding:7px 10px;font-size:.76rem;}
  h2.prw-quick-title{font-size:.98rem!important;}
  .st-key-prw_quick_actions [data-testid="stColumn"]{padding:9px 8px 6px;border-radius:15px;}
  .prw-card-image{width:100%;max-width:none;height:auto;border-radius:12px;margin-bottom:6px;}
  .st-key-prw_quick_actions .stButton button{height:auto!important;min-height:48px!important;padding:.4rem .3rem!important;font-size:.76rem!important;line-height:1.2!important;white-space:normal!important;}
  .st-key-prw_quick_actions .stButton button p{margin:0!important;font-size:.76rem!important;line-height:1.2!important;white-space:normal!important;overflow-wrap:anywhere;}
  [data-testid="stForm"]{padding:16px!important;}
  [data-testid="stForm"] [data-testid="stHorizontalBlock"]{flex-direction:column!important;gap:1rem!important;}
  [data-testid="stForm"] [data-testid="stColumn"]{width:100%!important;min-width:0!important;flex:1 1 auto!important;}
  [data-testid="stSidebar"][aria-expanded="true"]{width:min(88vw,350px)!important;max-width:min(88vw,350px)!important;z-index:1002!important;box-shadow:8px 0 32px #26233226;}
  [data-testid="stSidebar"][aria-expanded="false"]{width:0!important;min-width:0!important;max-width:0!important;visibility:hidden;}
  [data-testid="stExpandSidebarButton"]{min-width:44px!important;min-height:44px!important;border-radius:12px!important;background:#FFF0F7!important;color:#A91E60!important;}
  [data-testid="stExpandSidebarButton"] svg,[data-testid="stExpandSidebarButton"] span{display:none!important;}
  [data-testid="stExpandSidebarButton"]::before{content:"☰";font-size:26px;line-height:1;}
  [data-testid="stSidebarCollapseButton"], [data-testid="stSidebarCollapseButton"] button{min-width:44px!important;min-height:44px!important;}
  [data-testid="stMainBlockContainer"]{padding-left:1rem!important;padding-right:1rem!important;padding-bottom:8rem!important;}
  .prw-brand-name{font-size:1.15rem;}
  .prw-brand-logo{width:48px;height:48px;max-width:48px;max-height:48px;}
  .st-key-alma_main_content{width:100%;min-width:0;}
  [data-testid="stSidebar"][aria-expanded="true"] ~ [data-testid="stMain"]{margin-left:0!important;}
  [data-testid="stSidebar"] .block-container{padding:1rem 1.1rem 2rem!important;}
  [data-testid="stSidebar"] [data-testid="stExpander"]{margin:.25rem 0!important;}
  [data-testid="stChatInput"]{left:.65rem!important;right:.65rem!important;bottom:calc(1.75rem + env(safe-area-inset-bottom))!important;z-index:999!important;}
  .prw-hero{min-height:0!important;}
}
</style>
""", unsafe_allow_html=True)

for key, val in {
    "nav": "chat",
    "messages": [],
    "previous_response_id": None,
    "locator_reply": None,
    "pet_profile_wizard_active": False,
    "pet_profile_wizard_step": 0,
    "vet_report_open": False,
}.items():
    if key not in st.session_state:
        st.session_state[key] = val

shared_pet_profile, shared_profile_revision = load_shared_profile()
shared_profile_complete = is_shared_profile_complete()
if st.session_state.get("_shared_profile_revision") != shared_profile_revision:
    for field, widget_key in {
        "species": "mobile_species",
        "pet_name": "mobile_pet_name",
        "breed": "mobile_breed",
        "age": "mobile_age",
        "sex": "mobile_sex",
    }.items():
        value = shared_pet_profile[field]
        if field == "age":
            st.session_state["mobile_age_unknown"] = value is None
            value = DEFAULT_PROFILE["age"] if value is None else value
        st.session_state[widget_key] = value
    st.session_state["_shared_profile_revision"] = shared_profile_revision
if st.session_state.get("_optional_profile_version") != 1:
    if not shared_profile_complete:
        if (
            st.session_state.get("mobile_species", shared_pet_profile["species"])
            == DEFAULT_PROFILE["species"]
        ):
            st.session_state.mobile_species = PROFILE_SPECIES_PROMPT
        if (
            st.session_state.get("mobile_pet_name", shared_pet_profile["pet_name"])
            == DEFAULT_PROFILE["pet_name"]
        ):
            st.session_state.mobile_pet_name = ""
    st.session_state["_optional_profile_version"] = 1

# Safe defaults for hamburger controls.
mobile_species = "Perro"
mobile_pet_name = "Max"
mobile_breed = "Criollo / Mestizo"
mobile_pet_age = 3.0
mobile_sex_choice = "Hembra"
mobile_country = "Estados Unidos"
mobile_region = "Florida"
mobile_city = "Miami"
mobile_speech_on = True
mobile_voice_choice = "Marin"
mobile_speed = DEFAULT_SPEED
mobile_auto_speak = True
mobile_web_on = True

# Keep navigation simple and left-aligned. The right panel owns the pet profile and voice settings.
with st.sidebar:
    st.markdown(f"""<div class="prw-sidebar-brand"><a href="https://www.petsrwise.com/" target="_blank" rel="noopener noreferrer" aria-label="PetsRWise website"><img src="{uri('petsrwise_website_logo.png')}" alt="PetsRWise"></a><div><div class="prw-sidebar-brand-name"><span class="prw-wordmark">PetsRWise</span> <b>Alma</b></div><div class="prw-sidebar-brand-lab">Veterinary Lab</div></div></div>""", unsafe_allow_html=True)
    language = st.selectbox("Idioma / Language", ["Español", "English"], key="alma_language")
    routes = {
        "chat": tr("💬 Hablar con ALMA", "💬 Chat with ALMA", language),
        "locator": tr("📍 Buscar veterinario", "📍 Find a veterinarian", language),
        "public_spaces": "PetsRWise Alma Public Spaces",
        "about": tr("ⓘ Conocer ALMA", "ⓘ About ALMA", language),
    }
    st.radio("Navegación" if language == "Español" else "Navigation",
             list(routes), format_func=lambda k: routes[k], key="nav", label_visibility="collapsed")
    st.divider()
    hosted_voice_url = os.getenv("ALMA_LIVE_VOICE_URL", "").strip().rstrip("/")
    local_voice_enabled = os.getenv("ALMA_LOCAL_LIVE_VOICE", "0").strip() == "1"
    hosted_url_parts = urlsplit(hosted_voice_url)
    if hosted_voice_url and (
        hosted_url_parts.scheme != "https"
        or not hosted_url_parts.netloc
        or hosted_url_parts.username
        or hosted_url_parts.password
        or hosted_url_parts.path
        or hosted_url_parts.query
        or hosted_url_parts.fragment
    ):
        st.error("ALMA_LIVE_VOICE_URL debe ser el origen HTTPS del servidor de voz.")
        hosted_voice_url = ""
    live_voice_url = hosted_voice_url or (
        "http://localhost:8765" if local_voice_enabled else ""
    )
    if live_voice_url:
        st.markdown(
            f'<a class="prw-live-voice-link" href="{html.escape(live_voice_url, quote=True)}" '
            'target="_blank" rel="noopener noreferrer">🎙️ Hablar con Alma en vivo</a>',
            unsafe_allow_html=True,
        )
    else:
        voice_help = (
            "Configura ALMA_LIVE_VOICE_URL en Secrets para habilitar el piloto alojado."
            if not local_voice_enabled
            else "Activa ALMA_LOCAL_LIVE_VOICE=1 para habilitar el piloto local."
        )
        st.button(
            "🎙️ Hablar con Alma en vivo",
            disabled=True,
            use_container_width=True,
            help=voice_help,
            key="live_voice_disabled",
        )
    if st.button(tr("↻ Nueva conversación", "↻ New conversation", language), use_container_width=True):
        st.session_state.messages = []
        st.session_state.previous_response_id = None
        st.session_state.locator_reply = None
        clear_vet_report_draft()
        st.rerun()
    st.caption(tr("ALMA es una asistente de IA para orientación general; no sustituye a una veterinaria. Ante una posible urgencia, contacta ahora a un servicio veterinario de urgencias.",
                  "ALMA is an AI assistant for general guidance, not a substitute for a veterinarian. For a possible emergency, contact an emergency veterinarian now.", language))
    st.caption("© PetsRWise · ALMA Web v0.7")

    if st.button(
        tr("📝 Completar perfil paso a paso", "📝 Complete pet profile step by step", language),
        use_container_width=True,
        key="open_pet_profile_wizard",
    ):
        begin_profile_wizard()
        st.rerun()

    if st.session_state.pet_profile_wizard_active:
        render_profile_wizard(language)
    if st.session_state.pop("pet_profile_wizard_done", False):
        st.success(tr("Perfil compartido actualizado.", "Shared pet profile updated.", language))

    with st.expander(tr("🐾 Perfil de mascota", "🐾 Pet profile", language), expanded=False):
        profile_species_options = list(SPECIES_CHOICES)
        if st.session_state.mobile_species not in profile_species_options:
            profile_species_options.append(st.session_state.mobile_species)
        mobile_species = st.selectbox(tr("Especie", "Species", language), profile_species_options,
                                      format_func=lambda s: s if language == "Español" else SPECIES_CHOICES.get(s, s),
                                      key="mobile_species")
        mobile_pet_name = st.text_input(tr("Nombre de la mascota", "Pet name", language), max_chars=50, key="mobile_pet_name")
        mobile_breeds = {
            "Perro": ["Criollo / Mestizo", "Golden Retriever", "Labrador Retriever", "Pastor Alemán", "Bulldog", "Otra / No sé"],
            "Gato": ["Criollo / Mestizo", "Persa", "Siamés", "Maine Coon", "Ragdoll", "Otra / No sé"],
            "Caballo": ["Criollo", "Paso Fino", "Árabe", "Frisón", "Otra / No sé"],
            "Bovino": ["Criollo", "Holstein", "Brahman", "Hereford", "Angus", "Otra / No sé"],
            "Ave": ["Mestiza", "Canario", "Periquito", "Papagayo", "Gallina", "Otra / No sé"],
        }
        breed_options = list(mobile_breeds.get(mobile_species, ["Otra / No sé"]))
        if st.session_state.mobile_breed not in breed_options:
            breed_options.append(st.session_state.mobile_breed)
        mobile_breed = st.selectbox(tr("Raza", "Breed", language), breed_options, key="mobile_breed")
        mobile_age, mobile_sex = st.columns(2)
        with mobile_age:
            mobile_age_unknown = st.checkbox(
                tr("No sé la edad", "I don't know the age", language),
                key="mobile_age_unknown",
            )
            mobile_pet_age = st.number_input(
                tr("Edad", "Age", language),
                0.0,
                100.0,
                step=0.5,
                key="mobile_age",
                disabled=mobile_age_unknown,
            )
        with mobile_sex:
            sex_options = ["Hembra", "Macho", "No sé"]
            if st.session_state.mobile_sex not in sex_options:
                sex_options.append(st.session_state.mobile_sex)
            mobile_sex_choice = st.selectbox(tr("Sexo", "Sex", language), sex_options,
                                             format_func=lambda s: s if language == "Español" else {"Hembra":"Female", "Macho":"Male", "No sé":"Unknown"}.get(s, s),
                                             key="mobile_sex")

    with st.expander(tr("📍 Ubicación", "📍 Location", language), expanded=False):
        mobile_country = st.selectbox(tr("País", "Country", language), ["Estados Unidos", "Venezuela"], key="mobile_country")
        mobile_states = {
            "Estados Unidos": ["Florida", "California", "Texas", "New York", "New Jersey", "Illinois", "Pennsylvania", "Washington", "Georgia", "Arizona", "Otro estado"],
            "Venezuela": ["Distrito Capital", "Miranda", "Zulia", "Carabobo", "Aragua", "Lara", "Anzoátegui", "Bolívar", "Táchira", "Falcón", "Otro estado"],
        }
        mobile_region = st.selectbox(tr("Estado / región", "State / region", language), mobile_states[mobile_country], key="mobile_region")
        mobile_city = st.text_input(tr("Ciudad", "City", language), value="Miami" if mobile_country == "Estados Unidos" else "Caracas", key="mobile_city")

    with st.expander(tr("🎙️ Voz de ALMA", "🎙️ ALMA voice", language), expanded=False):
        mobile_speech_on = st.toggle(tr("Activar voz y micrófono", "Enable voice and microphone", language), value=True, key="mobile_speech_on")
        mobile_voice_choice = st.selectbox(tr("Voz", "Voice", language), ["Marin", "Coral", "Shimmer"], disabled=not mobile_speech_on, key="mobile_voice_choice")
        mobile_speed = st.slider(tr("Velocidad", "Speed", language), .80, 1.60, DEFAULT_SPEED, .05, disabled=not mobile_speech_on, key="mobile_speed")
        mobile_auto_speak = st.toggle(tr("Reproducir automáticamente", "Auto-play answers", language), value=True, disabled=not mobile_speech_on, key="mobile_auto_speak")

    with st.expander(tr("📚 Fuentes", "📚 Sources", language), expanded=False):
        mobile_web_on = st.toggle(tr("Permitir búsqueda web", "Allow web search", language), value=True, key="mobile_web_on")

species = "" if mobile_species == PROFILE_SPECIES_PROMPT else mobile_species
pet_name = mobile_pet_name
breed = mobile_breed
pet_age = mobile_pet_age
pet_sex = mobile_sex_choice
country = mobile_country
region = mobile_region
city = mobile_city
speech_on = mobile_speech_on
voice_choice = mobile_voice_choice
speed = mobile_speed
auto_speak = mobile_auto_speak
web_on = mobile_web_on
vectors = vector_ids_from_env()
pet_age_for_profile = None if mobile_age_unknown else float(mobile_pet_age)

shared_pet_profile, shared_profile_revision = save_shared_profile({
    "species": species,
    "pet_name": pet_name,
    "breed": breed,
    "age": pet_age_for_profile,
    "sex": pet_sex,
})
st.session_state["_shared_profile_revision"] = shared_profile_revision
shared_profile_complete = is_shared_profile_complete()

profile_is_identified = bool(species.strip() and pet_name.strip())
if profile_is_identified and not shared_profile_complete:
    mark_shared_profile_complete()
    shared_profile_complete = True
profile_values = {
    "species": species.lower() if profile_is_identified else "",
    "pet_name": pet_name if profile_is_identified else "",
    "breed": breed if profile_is_identified else "",
    "age": pet_age_for_profile if profile_is_identified else None,
    "sex": pet_sex if profile_is_identified else "",
    "language": language,
    "country": country,
    "state": region,
    "city": city,
}
profile_parameters = inspect.signature(AlmaProfile).parameters
profile = AlmaProfile(**{name: value for name, value in profile_values.items() if name in profile_parameters})
model = os.getenv("ALMA_MODEL", "gpt-5.4-mini")
profile_breed = getattr(profile, "breed", breed)
profile_age = getattr(profile, "age", pet_age_for_profile)
profile_sex = getattr(profile, "sex", pet_sex)
signature = (profile.species, profile.pet_name, profile_breed, profile_age, profile_sex,
             profile.language, profile.country, profile.state, profile.city,
             tuple(vectors), model, web_on)
if st.session_state.get("profile_signature") not in (None, signature):
    st.session_state.messages = []
    st.session_state.previous_response_id = None
    st.session_state.locator_reply = None
    clear_vet_report_draft()
st.session_state.profile_signature = signature


def sources_panel(sources: list[dict], key: str) -> None:
    with st.expander(tr("Fuentes consultadas", "Sources consulted",language) + f" · {len(sources)}"):
        if not sources:
            st.caption(tr("No se recuperaron fuentes en este turno. No se ha verificado la información.",
                          "No sources retrieved this turn. Information isn't verified.", language))
        for index, source in enumerate(sources):
            title = source.get("title", "") or "Referencia"
            st.write(("📄 " if source.get("type") == "file" else "🌐 ") + title)
            url = source.get("url")
            if isinstance(url, str) and url.startswith(("https://", "http://")):
                st.link_button(tr("Abrir fuente", "Open source",language), url)


def ask(question: str, do_web: bool, previous: str | None):
    return ask_alma(OpenAI(timeout=60, max_retries=1), question, profile, vectors,
                    previous_response_id=previous, use_web_search=do_web, model=model)

with st.container(key="alma_main_content"):
    if st.session_state.nav != "public_spaces":
        st.markdown(f"""<header class="prw-bar"><div class="prw-brand"><img class="prw-brand-logo" src="{uri('petsrwise_icon.png')}" alt="PetsRWise"><div><span class="prw-brand-name"><span class="prw-wordmark">PetsRWise</span> <b>Alma</b></span><span class="prw-brand-lab">Veterinary AI LAB</span></div></div></header>""",unsafe_allow_html=True)
    if st.session_state.nav == "locator":
        st.markdown(f"""<section class="prw-locator-intro">
        <div class="prw-locator-label">{tr('BUSCADOR VETERINARIO', 'VETERINARY SEARCH', language)}</div>
        <h1>{tr('Encuentra opciones veterinarias en tu ciudad', 'Find veterinary options in your city', language)}</h1>
        <p>{tr('Alma te ayuda a localizar clínicas y hospitales según la especie y el tipo de atención que buscas. Completa el formulario y pulsa Buscar veterinarios.', 'Alma helps you find clinics and hospitals for your animal’s species and care needs. Complete the form and select Find veterinarians.', language)}</p>
        </section>""", unsafe_allow_html=True)
    elif st.session_state.nav != "public_spaces":
        voice_cta = ""
        if st.session_state.nav == "chat":
            if live_voice_url:
                voice_cta = (
                    f'<a class="prw-home-voice-cta" href="{html.escape(live_voice_url, quote=True)}" '
                    f'target="_blank" rel="noopener noreferrer">{tr("🎙️ Hablar con ALMA en vivo","🎙️ Talk with ALMA live",language)}</a>'
                )
            else:
                voice_cta = (
                    f'<p class="prw-home-voice-help">{tr("La llamada en vivo aún no está configurada en este entorno.","Live voice is not configured in this environment yet.",language)}</p>'
                )
        hero_features = (
            ("✚", tr("Preguntas de salud", "Health questions", language)),
            ("✦", tr("Recomendaciones", "Personalized guidance", language)),
            ("▣", tr("Reporte para el veterinario", "Vet visit report", language)),
            ("⌖", tr("Buscar una clínica", "Find a clinic", language)),
        )
        feature_items = "".join(
            f'<li><span class="prw-feature-icon" aria-hidden="true">{icon}</span>{label}</li>'
            for icon, label in hero_features
        )
        st.markdown(f"""<section class="prw-hero" aria-labelledby="prw-home-title">
        <img class="prw-alma-photo" src="{uri('portrait_mockup.png')}" alt="{tr('Foto ilustrativa de ALMA','Illustrative photo of ALMA',language)}">
        <div class="prw-hero-copy">
        <span class="prw-hero-eyebrow">{tr('Conoce a ALMA','Meet ALMA',language)}</span>
        <h1 id="prw-home-title" class="prw-hero-title">{tr('Tu asistente veterinaria con IA','Your AI Vet Assistant',language)}</h1>
        <div class="prw-hero-sub">{tr('Orientación confiable y el siguiente paso adecuado para tu mascota, 24/7.','Get trusted guidance, personalized care, and the right next step for your pet, 24/7.',language)}</div>
        <a class="prw-hero-chat" href="#prw-quick-actions">{tr('Chatea con ALMA','Chat with ALMA',language)} <span aria-hidden="true">→</span></a>
        {voice_cta}
        <div class="prw-hero-pill">{tr('Orientación general; no sustituye a una veterinaria.','General guidance; not a substitute for a veterinarian.',language)}</div>
        </div><ul class="prw-hero-features" aria-label="{tr('Funciones de ALMA','ALMA features',language)}">{feature_items}</ul>
        <img class="prw-robot" src="{uri('alma_robot.svg')}" alt="{tr('Robot asistente de ALMA','ALMA assistant robot',language)}"></section>""",unsafe_allow_html=True)
    if st.session_state.nav == "chat":
        if not st.session_state.messages:
            welcome = (
                tr(
                    f"¿Qué te gustaría consultar sobre {pet_name}?",
                    f"What would you like help with for {pet_name}?", language)
                if profile_is_identified
                else tr(
                    "¿Qué te gustaría consultar sobre tu mascota?",
                    "What would you like help with for your pet?", language)
            )
            actions = [
                ("dog_mockup.png", tr("Tiene síntomas", "Has symptoms", language),
                 tr("Mi mascota tiene síntomas. Ayúdame a ordenarlos, una pregunta a la vez.", "My pet has symptoms. Help me organize them, one question at a time.", language)),
                ("pets_mockup.png", tr("Quiero saber si es urgente", "Could it be urgent?", language), "__emergency_info__"),
                ("hospital_mockup.png", tr("Buscar clínica", "Find a clinic", language), "__locator__"),
                ("cat_mockup.png", tr("Solo necesito orientación", "I just need guidance", language),
                 tr("Solo necesito orientación general para mi mascota. Pregúntame sobre qué tema.", "I just need general guidance for my pet. Ask which topic.", language)),
            ]
            suggestion = None
            st.markdown(f"<h2 class='prw-quick-title' id='prw-quick-actions'>{esc(welcome)}</h2>", unsafe_allow_html=True)
            with st.container(key="prw_quick_actions"):
                cols = st.columns(2, gap="small")
                for idx, (pic, title, question) in enumerate(actions):
                    with cols[idx % 2]:
                        st.markdown(f"<img class='prw-card-image' src='{uri(pic)}' alt='' aria-hidden='true'>",unsafe_allow_html=True)
                        if question == "__locator__":
                            # Streamlit callbacks execute before keyed widgets are instantiated.
                            st.button(title, key=f"action_{idx}", use_container_width=True,
                                      on_click=lambda: st.session_state.update(nav="locator"))
                        elif st.button(title, key=f"action_{idx}", use_container_width=True):
                            if question == "__emergency_info__":
                                st.warning(tr(
                                    "Si notas dificultad para respirar, colapso, convulsiones, imposibilidad de orinar, un traumatismo grave o posible ingestión tóxica, busca atención veterinaria de emergencia ahora. No esperes a responder preguntas aquí.",
                                    "For breathing difficulty, collapse, seizures, inability to urinate, major trauma or possible toxic ingestion, seek emergency veterinary care now. Do not wait to answer questions here.", language))
                            elif question == "__profile__":
                                st.info(tr("El perfil de prueba está a la derecha. La gestión real de mascotas llegará más adelante.",
                                           "Your test profile is on the right. Actual pet-account management is not connected.",language))
                            else:
                                suggestion = question
            st.divider()
        else:
            suggestion = None
        for idx, item in enumerate(st.session_state.messages):
            avatar = str(ICON) if item["role"] == "assistant" else "👤"
            with st.chat_message(item["role"], avatar=avatar):
                st.markdown(item["content"])
                if item["role"] == "assistant":
                    sources_panel(item.get("sources", []), f"source_{idx}")
                    if speech_on and not item.get("emergency"):
                        sig = (language, voice_choice, speed)
                        if item.get("audio") and item.get("audio_sig") == sig:
                            st.audio(item["audio"], format="audio/mp3")
                        elif st.button(tr("🔊 Escuchar", "🔊 Listen", language), key=f"listen_{idx}"):
                            try:
                                with st.spinner(tr("Generando voz…", "Generating speech…", language)):
                                    audio = synthesize_reply(OpenAI(timeout=60, max_retries=1), item["content"], language, voice_choice.lower(), speed)
                                item["audio"], item["audio_sig"] = audio, sig
                                st.audio(audio, format="audio/mp3")
                            except Exception as ex:
                                st.warning(tr("La voz no está disponible.", "Voice is unavailable.", language))
                                st.caption(type(ex).__name__)
        chat_value = st.chat_input(
            tr("Pregúntale a ALMA…", "Ask ALMA…", language),
            key="alma_native_chat",
            accept_audio=speech_on,
            submit_mode="submit",
        )

        question = suggestion
        if chat_value is not None:
            question_text = chat_value if isinstance(chat_value, str) else getattr(chat_value, "text", None)
            question_audio = getattr(chat_value, "audio", None)
            if question_audio is not None:
                try:
                    with st.spinner(tr("Transcribiendo y enviando…", "Transcribing and sending…", language)):
                        question = transcribe_recording(OpenAI(timeout=60, max_retries=1), question_audio, language)
                except Exception as ex:
                    st.error(tr("No se pudo transcribir la grabación.", "Unable to transcribe recording.", language))
                    st.caption(type(ex).__name__)
            elif isinstance(question_text, str) and question_text.strip():
                question = question_text.strip()

        follow_chat_response(enabled=bool(question))

        if question:
            clear_vet_report_draft()
            st.session_state.messages.append({"role": "user", "content": question})
            with st.chat_message("user", avatar="👤"):
                st.markdown(question)
            with st.chat_message("assistant", avatar=str(ICON)):
                if possible_emergency(question):
                    msg = emergency_message(language)
                    st.error(msg)
                    st.session_state.messages.append({"role":"assistant", "content":msg, "emergency":True, "sources":[]})
                elif not os.getenv("OPENAI_API_KEY"):
                    st.error(tr("Agrega OPENAI_API_KEY a .env.", "Add OPENAI_API_KEY to .env.",language))
                    st.session_state.messages.pop()
                else:
                    try:
                        with st.spinner(tr("ALMA está preparando tu respuesta…", "ALMA is preparing your answer…", language)):
                            result = ask(question, web_on, st.session_state.previous_response_id)
                        st.markdown(result.text)
                        sources_panel(result.sources, "latest_sources")
                        entry = {"role":"assistant", "content":result.text, "sources":result.sources}
                        st.session_state.messages.append(entry)
                        st.session_state.previous_response_id = result.response_id
                        if speech_on:
                            try:
                                speech = synthesize_reply(OpenAI(timeout=60, max_retries=1), result.text, language, voice_choice.lower(), speed)
                                entry["audio"], entry["audio_sig"] = speech, (language,voice_choice,speed)
                                st.audio(speech, format="audio/mp3", autoplay=True)
                            except Exception as ex:
                                st.caption(tr("Respuesta de texto lista; audio no disponible.", "Text reply is ready; audio unavailable.",language))
                                st.caption(f"{type(ex).__name__}: {str(ex)[:500]}")
                    except Exception as ex:
                        st.error(tr("Error de conexión a OpenAI; revisa credenciales, vectores o red.",
                                    "OpenAI connection error; check credentials, vector stores or internet.",language))
                        st.caption(type(ex).__name__)
                        st.session_state.messages.pop()
        if st.session_state.messages:
            st.divider()
            if not st.session_state.vet_report_open and st.button(
                tr("📄 Preparar reporte para el veterinario", "📄 Prepare a vet visit report", language),
                key="prepare_vet_report",
                use_container_width=True,
            ):
                if not os.getenv("OPENAI_API_KEY"):
                    st.error(tr(
                        "Configura OPENAI_API_KEY para preparar el borrador.",
                        "Configure OPENAI_API_KEY to prepare the draft.",
                        language,
                    ))
                else:
                    try:
                        with st.spinner(tr(
                            "Preparando un borrador para revisar…",
                            "Preparing a draft for your review…",
                            language,
                        )):
                            draft = summarize_owner_messages(
                                OpenAI(timeout=60, max_retries=1),
                                st.session_state.messages,
                                language,
                                model,
                            )
                    except (OpenAIError, ValueError) as ex:
                        st.error(tr(
                            "No se pudo preparar el borrador. Inténtalo de nuevo.",
                            "The draft could not be prepared. Please try again.",
                            language,
                        ))
                        st.caption(type(ex).__name__)
                    else:
                        report_profile = {
                            "pet_name": pet_name if profile_is_identified else "",
                            "species": species if profile_is_identified else "",
                            "breed": breed if profile_is_identified else "",
                            "age": pet_age_for_profile if profile_is_identified else None,
                            "sex": pet_sex if profile_is_identified else "",
                        }
                        for field, value in report_profile.items():
                            if field == "age" and isinstance(value, (int, float)):
                                unit = "años" if language == "Español" else "years"
                                value = f"{value:g} {unit}"
                            st.session_state[f"vet_report_{field}"] = (
                                "" if value is None else str(value)
                            )
                        st.session_state.vet_report_summary = draft
                        st.session_state.vet_report_confirmed = False
                        st.session_state.vet_report_open = True

            if st.session_state.vet_report_open:
                st.subheader(tr("Revisa el borrador", "Review the draft", language))
                st.button(
                    tr("Cerrar borrador", "Close draft", language),
                    key="close_vet_report",
                    on_click=clear_vet_report_draft,
                )
                st.info(tr(
                    "El resumen se basa solo en tus mensajes. Revisa y corrige también la ficha de la mascota antes de descargar.",
                    "The summary uses only your messages. Also review and correct the pet profile before downloading.",
                    language,
                ))
                with st.expander(
                    tr("Ficha de la mascota para el PDF", "Pet profile for the PDF", language),
                    expanded=True,
                ):
                    report_name = st.text_input(
                        tr("Nombre", "Name", language),
                        key="vet_report_pet_name",
                        max_chars=50,
                    )
                    report_species = st.text_input(
                        tr("Especie", "Species", language),
                        key="vet_report_species",
                        max_chars=60,
                    )
                    report_breed = st.text_input(
                        tr("Raza / tipo", "Breed / type", language),
                        key="vet_report_breed",
                        max_chars=70,
                    )
                    report_age = st.text_input(
                        tr("Edad (años o descripción)", "Age (years or description)", language),
                        key="vet_report_age",
                        max_chars=40,
                    )
                    report_sex = st.text_input(
                        tr("Sexo", "Sex", language),
                        key="vet_report_sex",
                        max_chars=30,
                    )
                report_summary = st.text_area(
                    tr("Resumen para el veterinario", "Summary for the veterinarian", language),
                    key="vet_report_summary",
                    height=260,
                )
                report_confirmed = st.checkbox(
                    tr(
                        "Confirmo que revisé la ficha y el resumen; este reporte no es un diagnóstico.",
                        "I reviewed the pet profile and summary; this report is not a diagnosis.",
                        language,
                    ),
                    key="vet_report_confirmed",
                )
                if report_confirmed and report_summary.strip():
                    report_profile = {
                        "pet_name": report_name,
                        "species": report_species,
                        "breed": report_breed,
                        "age": report_age,
                        "sex": report_sex,
                    }
                    pdf_data = build_vet_report_pdf(report_profile, report_summary, language)
                    st.download_button(
                        tr("Descargar reporte PDF", "Download PDF report", language),
                        data=pdf_data,
                        file_name=vet_report_filename(report_profile["pet_name"]),
                        mime="application/pdf",
                        key="download_vet_report",
                        use_container_width=True,
                    )
                elif report_confirmed:
                    st.warning(tr(
                        "El resumen está vacío. Agrega información antes de descargar.",
                        "The summary is empty. Add information before downloading.",
                        language,
                    ))
        if st.session_state.messages:
            st.caption(tr(
                "Al solicitarlo, ALMA usará tus mensajes para preparar el borrador. El PDF se descarga en tu dispositivo; no se envía ni se guarda como expediente. Si es una urgencia, no demores la atención para crear el reporte.",
                "When requested, ALMA uses your messages to prepare the draft. The PDF downloads to your device; it is not sent or stored as a medical record. For an emergency, do not delay care to create a report.",
                language,
            ))
    elif st.session_state.nav == "locator":
        with st.container(border=True, key="vet_search"):
            st.caption(tr("Completa los datos y pulsa Buscar veterinarios.", "Enter your details and select Find veterinarians.", language))
            search_country = st.selectbox(tr("País", "Country", language),
                                          ["Estados Unidos", "Venezuela"],
                                          index=0 if country == "Estados Unidos" else 1,
                                          format_func=lambda value: "United States" if language == "English" and value == "Estados Unidos" else value,
                                          key="vet_country")
            locations = json.loads((ASSETS / "vet_locations.json").read_text())
            state_options = list(locations[search_country]) + ["__other__"]
            state_key = f"vet_state_{search_country}"
            selected_state = st.selectbox(tr("Estado / región", "State / region", language), state_options,
                index=state_options.index(region) if region in state_options else 0,
                format_func=lambda value: tr("Otro estado / región", "Other state / region", language) if value == "__other__" else value,
                key=state_key)
            search_state = selected_state
            if selected_state == "__other__":
                search_state = st.text_input(tr("Escribe el estado / región", "Enter state / region", language), key=f"vet_custom_state_{search_country}")
            city_options = locations[search_country].get(selected_state, []) + ["__other__"]
            selected_city = st.selectbox(tr("Ciudad *", "City *", language), city_options,
                index=city_options.index(city) if city in city_options else 0,
                format_func=lambda value: tr("Otra ciudad", "Other city", language) if value == "__other__" else value,
                key=f"vet_city_{search_country}_{selected_state}")
            search_city = selected_city
            if selected_city == "__other__":
                search_city = st.text_input(tr("Escribe la ciudad *", "Enter city *", language), key=f"vet_custom_city_{search_country}_{selected_state}")
            st.caption(tr("Listas de ciudades frecuentes. Si no aparece la tuya, elige Otra ciudad.",
                          "Common cities are listed. If yours is missing, select Other city.", language))
            c1, c2 = st.columns(2)
            with c1:
                search_species = st.selectbox(tr("Especie", "Species", language), list(SPECIES_CHOICES),
                                               index=list(SPECIES_CHOICES).index(species),
                                               format_func=lambda value: value if language == "Español" else SPECIES_CHOICES[value],
                                               key="vet_species")
            with c2:
                service = st.selectbox(tr("Tipo de atención", "Care type", language),
                                       [tr("Consulta general", "General care", language),
                                        tr("Especialista", "Specialist", language),
                                        tr("Hospital de emergencias", "Emergency hospital", language)], key="vet_service")
            st.caption(tr("* Ciudad obligatoria. Se buscarán hasta 3 opciones con fuentes públicas.",
                          "* City is required. Search for up to 3 options with public sources.", language))
            submitted = st.button(tr("Buscar veterinarios", "Find veterinarians", language), key="vet_search_submit", type="primary", use_container_width=True)
        if submitted:
            st.session_state.locator_reply = None
            st.session_state.pop("locator_search_details", None)
            if not search_state.strip():
                st.warning(tr("Escribe un estado o región.", "Enter a state or region.", language))
            elif not search_city.strip():
                st.warning(tr("Escribe una ciudad.", "Enter a city.",language))
            elif not os.getenv("OPENAI_API_KEY"):
                st.warning(tr("Primero configura tu API key.", "Configure your API key first.",language))
            else:
                query = (f"Search web for up to three real veterinary facilities "
                         f"for {search_species} in {search_city}, {search_state}, {search_country}; care type: {service}. "
                         "Only include results with sources. Provide grounded address and URL. Do not invent services, hours, "
                         "availability, phone numbers, partnerships or bookings. Recommend contacting clinics to confirm "
                         f"species suitability. Respond in {'Spanish' if language == 'Español' else 'English'}.")
                try:
                    with st.spinner(tr("Buscando fuentes públicas…", "Searching public sources…",language)):
                        st.session_state.locator_reply = ask(query, True, None)
                        st.session_state.locator_search_details = " · ".join([
                            search_city.strip(), search_state.strip(), search_country,
                            search_species if language == "Español" else SPECIES_CHOICES[search_species], service,
                        ])
                except Exception as ex:
                    st.error(tr("La búsqueda no pudo completarse.", "Search failed.",language))
                    st.caption(type(ex).__name__)
        res = st.session_state.locator_reply
        if not res and not submitted:
            st.info(tr("Aquí aparecerán hasta 3 opciones con sus fuentes. Después de buscar, revisa los datos y contacta directamente a la clínica para confirmar que atiende a tu especie y tiene disponibilidad.",
                       "Up to 3 options and their sources will appear here. After searching, review the details and contact the clinic directly to confirm species coverage and availability.", language))
        if res:
            st.subheader(tr("Resultados de búsqueda", "Search results", language))
            if st.session_state.get("locator_search_details"):
                st.caption(st.session_state.locator_search_details)
            st.markdown(res.text)
            sources_panel(res.sources, "locator_sources")
            st.info(tr("Los resultados no son socios verificados de PetsRWise. Verifica por teléfono que atiendan la especie y estén disponibles.",
                       "Results are not verified PetsRWise partners. Call to confirm species coverage and availability.",language))
        st.caption(tr("Sin GPS ni reservas automáticas. Para una emergencia real, no demores buscando en esta demo.",
                      "No GPS or automatic bookings. For a real emergency, don't delay care to use this demo.", language))
    elif st.session_state.nav == "public_spaces":
        st.image(str(ASSETS / "alma_public_spaces.png"), use_container_width=True)
    else:
        st.markdown(f"<div class='prw-section'>✨ {tr('Conoce ALMA','About ALMA',language)}</div>",unsafe_allow_html=True)
        st.write(tr("ALMA es una asistente de IA de PetsRWise para educación general, organización de preguntas y descubrimiento de opciones de atención veterinaria.",
                    "ALMA is a PetsRWise AI assistant for general education, organizing questions, and finding veterinary services.",language))
        st.info(tr("Esta versión utiliza bibliotecas clínicas en borrador. No equivale a un veterinario ni está lista para atender casos reales.",
                   "This build uses draft clinical knowledge. It is not a veterinarian and is not ready for real cases.",language))
        st.markdown(tr("**Próximas funciones:** videopersona sincronizada, directorio de clínicas verificadas y transferencia a profesionales acreditados.",
                       "**Upcoming:** lip-synced avatar, verified hospital directory, and handoff to licensed professionals.",language))
    if st.session_state.nav != "public_spaces":
        st.markdown("<div class='prw-footer'>© PetsRWise · ALMA Web v0.7 · "
                    "<a href='https://www.petsrwise.com/' target='_blank' rel='noopener noreferrer'>petsrwise.com</a></div>",unsafe_allow_html=True)
