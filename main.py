import os
import re
import hmac
import json
import time
import base64
import random
import asyncio
import logging
from datetime import datetime, timezone, timedelta
import warnings

import httpx
from fastapi import FastAPI, Request, HTTPException, Form, Header, WebSocket, WebSocketDisconnect, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from supabase import create_client, Client
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ConversationHandler,
    ContextTypes,
    filters,
)
from telegram.warnings import PTBUserWarning

warnings.filterwarnings("ignore", category=PTBUserWarning)

# -------------------------------------------------------------------
# Secure Configuration & Environment Variables (Synced with Render)
# -------------------------------------------------------------------
ADMIN_PANEL_PASSWORD = os.getenv("ADMIN_PANEL_PASSWORD", "").strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
RENDER_EXTERNAL_URL = os.getenv("RENDER_EXTERNAL_URL", "https://nexa-bot-f5al.onrender.com").strip().rstrip("/")
SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip()
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "").strip()

# Primary AI Engine: Gemini (with automatic Groq fallback on quota/rate-limit or failure)
GEMINI_API_KEY = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
GEMINI_BASE_URL = os.getenv("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta").strip().rstrip("/")
GEMINI_TEXT_MODEL = os.getenv("GEMINI_TEXT_MODEL", "gemini-2.5-flash").strip()
GEMINI_VISION_MODEL = os.getenv("GEMINI_VISION_MODEL", "gemini-2.5-flash").strip()
GEMINI_AUDIO_MODEL = os.getenv("GEMINI_AUDIO_MODEL", "gemini-2.5-flash").strip()

# Secondary / Fallback AI Engine: Groq
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_BASE_URL = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1").strip().rstrip("/")
GROQ_TEXT_MODEL = os.getenv("GROQ_TEXT_MODEL", "llama-3.3-70b-versatile").strip()
GROQ_AUDIO_MODEL = os.getenv("GROQ_AUDIO_MODEL", "whisper-large-v3").strip()
GROQ_VISION_MODEL = os.getenv("GROQ_VISION_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct").strip()

ADMIN_TELEGRAM_ID = os.getenv("ADMIN_TELEGRAM_ID", "").strip()

# Addis AI Speech & Language Configuration (Loaded securely from Render Env Vars)
ADDIS_API_KEY = (
    os.getenv("ADDIS_API_KEY")
    or os.getenv("ADDIS_AI_API_KEY")
    or os.getenv("ADDISASSISTANT_API_KEY")
    or ""
).strip()
ADDIS_BASE_URL = os.getenv("ADDIS_BASE_URL", "https://api.addisassistant.com").strip().rstrip("/")
ADDIS_AMHARIC_VOICE_ID = os.getenv("ADDIS_AMHARIC_VOICE_ID", "am-hamen").strip()
ADDIS_STT_BACKEND = os.getenv("ADDIS_STT_BACKEND", "turbo").strip().lower()
TELEGRAM_WEBHOOK_SECRET = (
    os.getenv("TELEGRAM_WEBHOOK_SECRET")
    or os.getenv("NETLIFY_WEBHOOK_SECRET")
    or ""
).strip()
NETLIFY_WEBHOOK_SECRET = TELEGRAM_WEBHOOK_SECRET
NETLIFY_DASHBOARD_URL = os.getenv("NETLIFY_DASHBOARD_URL", "https://admin-nexa-bot.netlify.app").strip()
NETLIFY_PROJECT_ID = os.getenv("NETLIFY_PROJECT_ID", "1661bfe9-a578-413d-b746-6376b245cfa0").strip()
NEXA_CALL_BASE_URL = os.getenv("NEXA_CALL_BASE_URL", "https://nexa-ai-voicecall.netlify.app").strip().rstrip("/")

TELEBIRR_ACCOUNT_MASKED = os.getenv("TELEBIRR_ACCOUNT_MASKED", "").strip()
AWASH_ACCOUNT_MASKED = os.getenv("AWASH_ACCOUNT_MASKED", "").strip()

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("NexaAI")

# Initialize FastAPI app
app = FastAPI(title="Nexa AI Elite Commerce Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://admin-nexa-bot.netlify.app",
        "https://admin-nexa-telegram-bot-dashboard.netlify.app",
        "https://nexa-ai-voicecall.netlify.app",
        "https://nexa-ai-call.netlify.app",
        "https://nexa-bot-f5al.onrender.com",
        "http://localhost:3000",
        "http://localhost:8000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 4-Tier Feature & Pricing Matrix
TIER_CONFIG = {
    1: {
        "name": "Tier 1 (Starter)",
        "price": 1000,
        "features": "Core AI Sales, Text Catalog, Photo Support, Basic Leads",
        "allows_photos": True,
        "allows_videos": False,
        "allows_voice": False,
        "allows_foreign_clients": False,
        "credits": 500,
    },
    2: {
        "name": "Tier 2 (Business Pro)",
        "price": 2500,
        "features": "Advanced AI, Photo Catalogs, Priority Lead Tracking, Custom Themes",
        "allows_photos": True,
        "allows_videos": False,
        "allows_voice": False,
        "allows_foreign_clients": False,
        "credits": 2500,
    },
    3: {
        "name": "Tier 3 (Enterprise VIP)",
        "price": 5000,
        "features": "Unlimited AI, Full Photo & Video Streaming, VIP Concierge, Advanced Analytics",
        "allows_photos": True,
        "allows_videos": True,
        "allows_voice": False,
        "allows_foreign_clients": False,
        "credits": 999999,
    },
    4: {
        "name": "Tier 4 (Foreign Client English Voice Concierge)",
        "price": 7000,
        "features": "Everything in VIP + Contact Your Foreign Clients Globally, Fluent English AI Voice Concierge, Live AI Voice Calls & Custom Phone Number Integration",
        "allows_photos": True,
        "allows_videos": True,
        "allows_voice": True,
        "allows_foreign_clients": True,
        "credits": 999999,
    },
}


def safe_escape_html(value) -> str:
    """Safely escapes text for HTML and XML responses."""
    text = "" if value is None else str(value)
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


def safe_escape_js_single(value) -> str:
    """Safely escapes values embedded inside single-quoted inline JavaScript strings."""
    text = "" if value is None else str(value)
    return (
        text.replace("\\", "\\\\")
        .replace("'", "\\'")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )


def normalize_phone_digits(raw_phone: str | None) -> str:
    """Normalizes phone numbers into canonical digits (e.g. 251911... or 0911...)."""
    if not raw_phone:
        return ""
    digits = re.sub(r"\D+", "", str(raw_phone))
    if not digits:
        return ""
    if digits.startswith("00") and len(digits) > 4:
        digits = digits[2:]
    if len(digits) == 10 and digits.startswith(("09", "07")):
        return "251" + digits[1:]
    if len(digits) == 9 and digits.startswith(("9", "7")):
        return "251" + digits
    return digits


def is_foreign_phone_or_client(
    raw_phone: str = "",
    language: str = "",
    raw_text: str = "",
) -> bool:
    """Detects whether a caller or message represents a non-Ethiopian / international client."""
    cleaned_phone = str(raw_phone or "").strip()
    digits = normalize_phone_digits(cleaned_phone)
    if digits and not digits.startswith("251") and len(digits) >= 7:
        return True
    if cleaned_phone.startswith("+") and not cleaned_phone.startswith("+251"):
        return True
    lang_norm = (language or "").strip().lower()
    if lang_norm and lang_norm not in ("amharic", "am", "oromo", "om", "tigrinya", "ti", "sidama", "sid", "wolaytta", "wal"):
        return True
    text_sample = str(raw_text or "")
    foreign_markers = ("international", "abroad", "foreign", "usd", "europe", "america", "dubai", "uk", "canada")
    return any(m in text_sample.lower() for m in foreign_markers)


def build_copy_url_keyboard(url: str) -> InlineKeyboardMarkup:
    """Builds a Telegram inline keyboard with a callback button to view/copy a generated link."""
    token_hash = abs(hash(url)) % 100000000
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("📋 ሊንኩን ለመቅዳት ይጫኑ (Copy Link)", callback_data=f"copy_url_alert_{token_hash}")]]
    )


async def append_one_by_one_lead_conversation(
    bot_token: str,
    visitor_id: str,
    visitor_name: str,
    phone_number: str | None,
    user_turn: str,
    ai_turn: str,
    is_foreign: bool = False,
):
    """Appends each conversation turn sequentially to the merchant's lead record in Supabase."""
    if not supabase or not bot_token:
        return
    clean_user = " ".join(str(user_turn or "").split()).strip()
    clean_ai = " ".join(str(ai_turn or "").split()).strip()
    if not clean_user and not clean_ai:
        return

    turn_label = "🌍 Foreign Client" if is_foreign else "💬 Client"
    one_by_one_entry = f"{turn_label} ({visitor_name}): {clean_user} → 🤖 AI: {clean_ai}"

    try:
        existing_res = await asyncio.to_thread(
            lambda: supabase.table("leads")
            .select("interest_summary, phone_number, visitor_name")
            .eq("bot_token", bot_token)
            .eq("visitor_telegram_id", str(visitor_id))
            .limit(1)
            .execute()
        )

        prev_summary = ""
        existing_phone = None
        existing_name = None
        if existing_res.data:
            row = existing_res.data[0]
            prev_summary = str(row.get("interest_summary") or "").strip()
            existing_phone = row.get("phone_number")
            existing_name = row.get("visitor_name")

        if prev_summary:
            merged_summary = f"{prev_summary}\n• {one_by_one_entry}"
        else:
            merged_summary = f"• {one_by_one_entry}"

        if len(merged_summary) > 3800:
            turns_list = [t.strip() for t in merged_summary.split("\n• ") if t.strip()]
            merged_summary = "\n• " + "\n• ".join(turns_list[-25:])

        final_name = visitor_name
        if existing_name and (not visitor_name or visitor_name.startswith("User ") or visitor_name.startswith("Call Visitor")):
            final_name = existing_name

        payload = {
            "bot_token": bot_token,
            "visitor_telegram_id": str(visitor_id),
            "visitor_name": final_name,
            "interest_summary": merged_summary,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        chosen_phone = phone_number or existing_phone
        if chosen_phone:
            payload["phone_number"] = chosen_phone

        await asyncio.to_thread(
            lambda: supabase.table("leads").upsert(
                payload, on_conflict="bot_token,visitor_telegram_id"
            ).execute()
        )
    except Exception as e:
        logger.error(f"One-by-one lead conversation append error: {e}")

# Initialize Supabase Client
supabase: Client | None = create_client(SUPABASE_URL, SUPABASE_KEY) if SUPABASE_URL and SUPABASE_KEY else None
if not supabase:
    logger.warning("⚠️ SUPABASE_URL or SUPABASE_KEY is missing!")

if GEMINI_API_KEY:
    logger.info("✅ Gemini Primary AI key detected (Groq configured as automatic limit fallback).")
else:
    logger.warning("⚠️ GEMINI_API_KEY is missing! Falling back directly to Groq AI.")

if not GROQ_API_KEY:
    logger.warning("⚠️ GROQ_API_KEY is missing! Groq fallback features will not work.")

if ADDIS_API_KEY:
    logger.info("✅ Addis AI Speech & Language key detected.")
else:
    logger.info("ℹ️ ADDIS_API_KEY not set; using Gemini + Groq Whisper STT fallback until configured on Render.")

# Master Telegram Bot Application & Shared HTTP Client
telegram_app: Application | None = (
    Application.builder().token(TELEGRAM_BOT_TOKEN).read_timeout(15).write_timeout(15).build()
    if TELEGRAM_BOT_TOKEN
    else None
)
if not telegram_app:
    logger.warning("⚠️ TELEGRAM_BOT_TOKEN is missing! Master Telegram bot is disabled.")
http_client: httpx.AsyncClient | None = None

# Onboarding Conversation States
STORE_NAME, INDUSTRY, UI_THEME, PLAN_TIER, INVENTORY, BOT_TOKEN, STORE_PHONE, CHANGE_PHONE = range(8)


def _groq_headers() -> dict:
    """Builds authorization headers for Groq API requests."""
    return {
        "Authorization": f"Bearer {GROQ_API_KEY}",
    }


def _has_any_llm_key() -> bool:
    """Returns True if either primary Gemini or fallback Groq API key is configured."""
    return bool(GEMINI_API_KEY or GROQ_API_KEY)


def _is_gemini_limit_or_unavailable(exc: Exception) -> bool:
    """Detects HTTP 429 quota/rate limits, 503 overload, or API errors requiring Groq fallback."""
    if isinstance(exc, httpx.HTTPStatusError) and exc.response is not None:
        if exc.response.status_code in (400, 401, 403, 404, 408, 429, 500, 502, 503, 504):
            return True
    err_lower = str(exc).lower()
    return any(
        k in err_lower
        for k in ("429", "quota", "rate limit", "resource_exhausted", "exceeded", "overloaded", "unavailable", "timeout")
    )


def _build_gemini_contents(
    prompt: str,
    history_messages: list[dict] | None = None,
) -> list[dict]:
    """Converts chat-style role/content dictionaries and a prompt into Gemini REST contents."""
    contents: list[dict] = []
    for msg in (history_messages or []):
        role = "model" if msg.get("role") in ("assistant", "model") else "user"
        text = str(msg.get("content") or "").strip()
        if text:
            contents.append({"role": role, "parts": [{"text": text}]})
    contents.append({"role": "user", "parts": [{"text": prompt}]})
    return contents


async def generate_gemini_text(
    prompt: str,
    system_instruction: str | None = None,
    history_messages: list[dict] | None = None,
    temperature: float = 0.7,
    max_output_tokens: int = 800,
    json_mode: bool = False,
    model_name: str | None = None,
) -> str:
    """Runs async Gemini text or structured JSON generation via Google Gemini REST API."""
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not configured")

    client = http_client
    owns_client = False
    if client is None:
        client = httpx.AsyncClient(timeout=22.0)
        owns_client = True

    try:
        chosen_model = model_name or GEMINI_TEXT_MODEL
        gen_config: dict = {
            "temperature": temperature,
            "maxOutputTokens": max_output_tokens,
        }
        if json_mode:
            gen_config["responseMimeType"] = "application/json"

        payload: dict = {
            "contents": _build_gemini_contents(prompt=prompt, history_messages=history_messages),
            "generationConfig": gen_config,
        }
        if system_instruction:
            payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

        resp = await client.post(
            f"{GEMINI_BASE_URL}/models/{chosen_model}:generateContent",
            params={"key": GEMINI_API_KEY},
            headers={"Content-Type": "application/json"},
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
        candidates = data.get("candidates") or []
        parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
        text_out = "".join(str(p.get("text") or "") for p in parts).strip()
        if not text_out:
            raise RuntimeError("Empty text response from Gemini")
        return text_out
    finally:
        if owns_client:
            await client.aclose()


def _addis_headers() -> dict:
    """Builds x-api-key headers for Addis AI requests."""
    if not ADDIS_API_KEY:
        raise RuntimeError("ADDIS_API_KEY is not configured")
    return {
        "x-api-key": ADDIS_API_KEY,
    }


def _map_addis_lang_code(lang: str) -> str:
    """Maps Nexa language names to Addis AI ISO codes (am, om, ti, en, fr, sw, ha, sid, wal)."""
    norm = (lang or "amharic").strip().lower()
    if norm in ("am", "amharic", "am-et"):
        return "am"
    if norm in ("om", "oromo", "afaan oromo", "om-et"):
        return "om"
    if norm in ("ti", "tigrinya", "ti-et"):
        return "ti"
    if norm in ("en", "english", "en-us", "en-gb"):
        return "en"
    if norm in ("fr", "french"):
        return "fr"
    if norm in ("sw", "swahili"):
        return "sw"
    if norm in ("ha", "hausa"):
        return "ha"
    if norm in ("sid", "sidama"):
        return "sid"
    if norm in ("wal", "wolaytta"):
        return "wal"
    return "am"


class AddisTTSRequest(BaseModel):
    text: str
    language: str = "amharic"
    voice_id: str | None = None
    output_format: str = "mp3_44100"


async def synthesize_addis_speech_bytes(
    text: str,
    language: str = "amharic",
    voice_id: str | None = None,
    output_format: str = "mp3_44100",
) -> tuple[bytes, str]:
    """Synthesizes speech via Addis AI Voices 2 (/api/v1/voice/generations)."""
    clean_text = (text or "").strip()
    if not clean_text or not ADDIS_API_KEY:
        return b"", "audio/mpeg"

    lang_code = _map_addis_lang_code(language)
    chosen_voice = voice_id or (ADDIS_AMHARIC_VOICE_ID if lang_code == "am" else None)

    payload: dict = {
        "text": clean_text,
        "language": lang_code,
        "output_format": output_format,
    }
    if chosen_voice:
        payload["voice_id"] = chosen_voice

    client = http_client
    owns_client = False
    if client is None:
        client = httpx.AsyncClient(timeout=30.0)
        owns_client = True

    try:
        resp = await client.post(
            f"{ADDIS_BASE_URL}/api/v1/voice/generations",
            headers={**_addis_headers(), "Content-Type": "application/json"},
            json=payload,
        )
        resp.raise_for_status()

        content_type = resp.headers.get("content-type", "")
        if content_type.startswith("audio/"):
            return bytes(resp.content), content_type.split(";")[0]

        data = resp.json()
        data_obj = data.get("data") if isinstance(data.get("data"), dict) else {}
        audio_b64 = (
            data.get("audio_base64")
            or data.get("audio")
            or data_obj.get("audio_base64")
            or data_obj.get("audio")
        )
        if audio_b64:
            media_type = "audio/wav" if "wav" in output_format else "audio/mpeg"
            return base64.b64decode(audio_b64), media_type

        audio_url = (
            data.get("audio_url")
            or data.get("url")
            or data_obj.get("audio_url")
        )
        if audio_url:
            dl = await client.get(audio_url)
            dl.raise_for_status()
            dl_type = dl.headers.get("content-type", "audio/mpeg").split(";")[0]
            return bytes(dl.content), dl_type

        return b"", "audio/mpeg"
    except Exception as e:
        logger.error(f"Addis TTS generation error: {e}")
        return b"", "audio/mpeg"
    finally:
        if owns_client:
            await client.aclose()


async def transcribe_audio_addis_stt(
    audio_bytes: bytes,
    filename: str = "audio.webm",
    mime_type: str = "audio/webm",
    language: str = "amharic",
) -> str:
    """Transcribes audio bytes using Addis Scribe (/api/v1/scribe/transcribe)."""
    if not ADDIS_API_KEY or not audio_bytes:
        return ""

    lang_code = _map_addis_lang_code(language)
    backend_mode = ADDIS_STT_BACKEND if ADDIS_STT_BACKEND in ("turbo", "standard") else "turbo"
    client = http_client
    owns_client = False
    if client is None:
        client = httpx.AsyncClient(timeout=30.0)
        owns_client = True

    try:
        resp = await client.post(
            f"{ADDIS_BASE_URL}/api/v1/scribe/transcribe",
            params={"backend": backend_mode, "language": lang_code},
            headers=_addis_headers(),
            files={"audio": (filename, audio_bytes, mime_type)},
        )
        resp.raise_for_status()
        payload = resp.json()
        data_obj = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        transcript = (
            data_obj.get("text")
            or data_obj.get("transcription")
            or payload.get("text")
            or payload.get("transcription")
            or ""
        )
        return str(transcript).strip()
    except Exception as e:
        logger.error(f"Addis STT transcription error: {e}")
        return ""
    finally:
        if owns_client:
            await client.aclose()


@app.post("/api/tts")
async def api_text_to_speech(req: AddisTTSRequest):
    """Generates natural Amharic/Oromo speech audio via Addis AI for web call playback."""
    if not ADDIS_API_KEY:
        raise HTTPException(status_code=503, detail="ADDIS_API_KEY is not configured on Render")

    audio_bytes, media_type = await synthesize_addis_speech_bytes(
        text=req.text,
        language=req.language,
        voice_id=req.voice_id,
        output_format=req.output_format,
    )
    if not audio_bytes:
        raise HTTPException(status_code=502, detail="Failed to synthesize speech via Addis AI")

    return Response(content=audio_bytes, media_type=media_type)


@app.post("/api/stt")
async def api_speech_to_text(
    audio: UploadFile = File(...),
    language: str = Form("amharic"),
):
    """Transcribes browser microphone audio via Addis Scribe with Gemini + Groq Whisper fallback."""
    audio_bytes = await audio.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Empty audio upload")

    filename = audio.filename or "recording.webm"
    mime_type = audio.content_type or "audio/webm"
    lang_norm = (language or "amharic").strip().lower()

    transcript = ""
    provider = "none"

    if ADDIS_API_KEY and lang_norm in ("amharic", "am", "oromo", "om", "tigrinya", "ti", "english", "en", "french", "fr", "swahili", "sw", "hausa", "ha", "sidama", "sid", "wolaytta", "wal"):
        transcript = await transcribe_audio_addis_stt(
            audio_bytes=audio_bytes,
            filename=filename,
            mime_type=mime_type,
            language=lang_norm,
        )
        if transcript:
            provider = "addis"

    if not transcript and _has_any_llm_key():
        transcript, llm_provider = await transcribe_audio_gemini_with_groq_fallback(
            audio_bytes=audio_bytes,
            filename=filename,
            mime_type=mime_type,
            language=lang_norm,
        )
        if transcript:
            provider = llm_provider

    return {
        "status": "success" if transcript else "empty",
        "transcript": transcript,
        "provider": provider,
    }


def _build_groq_messages(
    prompt: str,
    system_instruction: str | None = None,
    history_messages: list[dict] | None = None,
) -> list[dict]:
    """Converts chat-style role/content dictionaries and a prompt into Groq chat messages."""
    messages: list[dict] = []
    if system_instruction:
        messages.append({"role": "system", "content": system_instruction})

    for msg in (history_messages or []):
        role = "assistant" if msg.get("role") in ("assistant", "model") else "user"
        text = str(msg.get("content") or "").strip()
        if text:
            messages.append({"role": role, "content": text})

    messages.append({"role": "user", "content": prompt})
    return messages


async def generate_groq_text(
    prompt: str,
    system_instruction: str | None = None,
    history_messages: list[dict] | None = None,
    temperature: float = 0.7,
    max_output_tokens: int = 800,
    json_mode: bool = False,
    model_name: str | None = None,
) -> str:
    """Runs async Groq text or structured JSON generation via Groq Chat Completions API."""
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY is not configured")

    client = http_client
    owns_client = False
    if client is None:
        client = httpx.AsyncClient(timeout=20.0)
        owns_client = True

    try:
        payload: dict = {
            "model": model_name or GROQ_TEXT_MODEL,
            "messages": _build_groq_messages(
                prompt=prompt,
                system_instruction=system_instruction,
                history_messages=history_messages,
            ),
            "temperature": temperature,
            "max_tokens": max_output_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        headers = {
            **_groq_headers(),
            "Content-Type": "application/json",
        }
        resp = await client.post(
            f"{GROQ_BASE_URL}/chat/completions",
            headers=headers,
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
        choices = data.get("choices") or []
        content = choices[0].get("message", {}).get("content", "") if choices else ""
        return str(content or "").strip()
    finally:
        if owns_client:
            await client.aclose()


async def generate_ai_text(
    prompt: str,
    system_instruction: str | None = None,
    history_messages: list[dict] | None = None,
    temperature: float = 0.7,
    max_output_tokens: int = 800,
    json_mode: bool = False,
    gemini_model: str | None = None,
    groq_model: str | None = None,
) -> str:
    """Tries Gemini first; if rate/quota limit is reached or Gemini fails, automatically falls back to Groq."""
    if GEMINI_API_KEY:
        try:
            return await generate_gemini_text(
                prompt=prompt,
                system_instruction=system_instruction,
                history_messages=history_messages,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                json_mode=json_mode,
                model_name=gemini_model,
            )
        except Exception as gem_err:
            if _is_gemini_limit_or_unavailable(gem_err):
                logger.warning(f"⚠️ Gemini limit reached or unavailable ({gem_err}); continuing with Groq fallback...")
            else:
                logger.warning(f"⚠️ Gemini generation error ({gem_err}); continuing with Groq fallback...")

    if GROQ_API_KEY:
        return await generate_groq_text(
            prompt=prompt,
            system_instruction=system_instruction,
            history_messages=history_messages,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            json_mode=json_mode,
            model_name=groq_model,
        )

    raise RuntimeError("Neither GEMINI_API_KEY nor GROQ_API_KEY is configured")


async def analyze_receipt_vision_gemini_with_groq_fallback(b64_image: str, prompt: str) -> dict:
    """Scans payment receipt images with Gemini Vision first, falling back to Groq Vision if Gemini hits limits."""
    client = http_client
    owns_client = False
    if client is None:
        client = httpx.AsyncClient(timeout=25.0)
        owns_client = True

    try:
        if GEMINI_API_KEY:
            try:
                gem_payload = {
                    "contents": [
                        {
                            "role": "user",
                            "parts": [
                                {"text": prompt},
                                {
                                    "inlineData": {
                                        "mimeType": "image/jpeg",
                                        "data": b64_image,
                                    }
                                },
                            ],
                        }
                    ],
                    "generationConfig": {
                        "temperature": 0.1,
                        "maxOutputTokens": 500,
                        "responseMimeType": "application/json",
                    },
                }
                gem_resp = await client.post(
                    f"{GEMINI_BASE_URL}/models/{GEMINI_VISION_MODEL}:generateContent",
                    params={"key": GEMINI_API_KEY},
                    headers={"Content-Type": "application/json"},
                    json=gem_payload,
                )
                gem_resp.raise_for_status()
                g_data = gem_resp.json()
                g_parts = (g_data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
                g_text = "".join(str(p.get("text") or "") for p in g_parts).strip()
                if g_text:
                    return json.loads(g_text)
            except Exception as gem_vis_err:
                logger.warning(f"⚠️ Gemini Vision limit/error ({gem_vis_err}); falling back to Groq Vision...")

        if GROQ_API_KEY:
            vision_resp = await client.post(
                f"{GROQ_BASE_URL}/chat/completions",
                headers={
                    **_groq_headers(),
                    "Content-Type": "application/json",
                },
                json={
                    "model": GROQ_VISION_MODEL,
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {
                                    "type": "image_url",
                                    "image_url": {"url": f"data:image/jpeg;base64,{b64_image}"},
                                },
                            ],
                        }
                    ],
                    "response_format": {"type": "json_object"},
                    "temperature": 0.1,
                    "max_tokens": 500,
                },
            )
            vision_resp.raise_for_status()
            vision_text = (
                vision_resp.json()
                .get("choices", [{}])[0]
                .get("message", {})
                .get("content", "{}")
            )
            return json.loads(vision_text or "{}")
    except Exception as e:
        logger.error(f"Receipt Vision OCR Error (Gemini & Groq): {e}")
    finally:
        if owns_client:
            await client.aclose()

    return {"valid": False, "reference_id": None, "detected_amount": None, "detected_name": None, "detected_phone": None}


async def transcribe_audio_gemini_with_groq_fallback(
    audio_bytes: bytes,
    filename: str = "audio.ogg",
    mime_type: str = "audio/ogg",
    language: str = "amharic",
) -> tuple[str, str]:
    """Transcribes audio using Gemini multimodal first, automatically falling back to Groq Whisper if limited."""
    if not audio_bytes:
        return "", "none"

    client = http_client
    owns_client = False
    if client is None:
        client = httpx.AsyncClient(timeout=25.0)
        owns_client = True

    try:
        if GEMINI_API_KEY:
            try:
                b64_audio = base64.b64encode(audio_bytes).decode("utf-8")
                gem_payload = {
                    "contents": [
                        {
                            "role": "user",
                            "parts": [
                                {
                                    "text": (
                                        f"Transcribe this audio accurately in {language} (Amharic, English, or Oromo). "
                                        "Return ONLY the exact spoken transcript with no commentary."
                                    )
                                },
                                {
                                    "inlineData": {
                                        "mimeType": mime_type or "audio/ogg",
                                        "data": b64_audio,
                                    }
                                },
                            ],
                        }
                    ],
                    "generationConfig": {
                        "temperature": 0.1,
                        "maxOutputTokens": 500,
                    },
                }
                gem_resp = await client.post(
                    f"{GEMINI_BASE_URL}/models/{GEMINI_AUDIO_MODEL}:generateContent",
                    params={"key": GEMINI_API_KEY},
                    headers={"Content-Type": "application/json"},
                    json=gem_payload,
                )
                gem_resp.raise_for_status()
                g_data = gem_resp.json()
                g_parts = (g_data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
                g_transcript = "".join(str(p.get("text") or "") for p in g_parts).strip()
                if g_transcript:
                    return g_transcript, "gemini"
            except Exception as gem_stt_err:
                logger.warning(f"⚠️ Gemini Audio STT limit/error ({gem_stt_err}); falling back to Groq Whisper...")

        if GROQ_API_KEY:
            groq_transcript = await transcribe_call_audio_groq(
                audio_bytes=audio_bytes,
                filename=filename,
                mime_type=mime_type,
                language=language,
            )
            if groq_transcript:
                return groq_transcript, "groq"
    finally:
        if owns_client:
            await client.aclose()

    return "", "none"


# -------------------------------------------------------------------
# Constant-Time Security, Input Sanitization & Date Helpers
# -------------------------------------------------------------------
def verify_admin_pwd(pwd: str, header_pwd: str | None = None) -> bool:
    """Uses constant-time comparison to prevent timing attacks on the admin dashboard."""
    provided = (pwd or header_pwd or "").strip()
    if not provided or not ADMIN_PANEL_PASSWORD:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), ADMIN_PANEL_PASSWORD.encode("utf-8"))


def parse_dt(dt_str) -> datetime:
    """Safely parses ISO strings or datetime objects into timezone-aware UTC datetimes."""
    if not dt_str:
        return datetime.now(timezone.utc) + timedelta(days=3)
    if isinstance(dt_str, datetime):
        return dt_str if dt_str.tzinfo else dt_str.replace(tzinfo=timezone.utc)
    try:
        clean = str(dt_str).replace("Z", "+00:00")
        parsed = datetime.fromisoformat(clean)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except Exception:
        return datetime.now(timezone.utc) + timedelta(days=3)


async def log_visitor(user_id: int | str):
    """Records a visitor on the master Nexa bot without failing if Supabase or visitors table is absent."""
    if not supabase:
        return
    try:
        uid_str = str(user_id)
        await asyncio.to_thread(
            lambda: supabase.table("visitors").upsert(
                {
                    "user_id": uid_str,
                    "last_seen": datetime.now(timezone.utc).isoformat(),
                },
                on_conflict="user_id",
            ).execute()
        )
    except Exception as e:
        err_str = str(e)
        if "PGRST205" in err_str or "public.visitors" in err_str:
            logger.debug("Optional 'visitors' table not present in schema; skipping visitor table upsert.")
        else:
            logger.debug(f"Visitor log skipped or failed: {e}")


async def get_or_create_user_subscription(user_id: int | str) -> dict:
    """Fetches or initializes a user's subscription record with a 3-day free trial."""
    uid_str = str(user_id)
    now = datetime.now(timezone.utc)
    default_sub = {
        "user_id": uid_str,
        "is_pro": False,
        "plan_tier": 1,
        "credits_remaining": TIER_CONFIG[1]["credits"],
        "trial_expires": (now + timedelta(days=3)).isoformat(),
    }
    if not supabase:
        return default_sub
    try:
        res = await asyncio.to_thread(
            lambda: supabase.table("subscriptions").select("*").eq("user_id", uid_str).limit(1).execute()
        )
        if res.data:
            row = res.data[0]
            return {
                "user_id": uid_str,
                "is_pro": bool(row.get("is_pro", False)),
                "plan_tier": int(row.get("plan_tier") or 1),
                "credits_remaining": int(row.get("credits_remaining") if row.get("credits_remaining") is not None else TIER_CONFIG[1]["credits"]),
                "trial_expires": row.get("trial_expires") or default_sub["trial_expires"],
            }
        await asyncio.to_thread(
            lambda: supabase.table("subscriptions").upsert(default_sub, on_conflict="user_id").execute()
        )
        return default_sub
    except Exception as e:
        logger.error(f"Subscription fetch/create error for {uid_str}: {e}")
        return default_sub


async def verify_active_access(user_id: int | str) -> bool:
    """Returns True if the user has an active pro plan or is still inside their free trial window."""
    sub = await get_or_create_user_subscription(user_id)
    if sub.get("is_pro"):
        return True
    exp = parse_dt(sub.get("trial_expires"))
    return datetime.now(timezone.utc) < exp


async def self_verify_and_polish_reply(
    draft_reply: str,
    user_question: str,
    store_name: str,
    inventory_data: str,
    customer_lang: str = "amharic",
) -> str:
    """AI self-understanding & grammar verifier: ensures replies flow logically, match catalog facts, and have zero grammar/spelling mistakes."""
    cleaned = str(draft_reply or "").strip()
    if not cleaned or not _has_any_llm_key():
        return cleaned

    lang_target = {
        "amharic": "Ethiopian Amharic (natural, fluent, grammatically flawless, zero spelling or awkward machine-translation mistakes)",
        "english": "clear, natural, grammatically flawless English",
        "oromo": "clear, natural, grammatically flawless Afaan Oromo",
    }.get((customer_lang or "amharic").lower(), "Ethiopian Amharic (grammatically flawless, natural, zero spelling errors)")

    verification_prompt = f"""
    You are Nexa AI's internal Self-Understanding & Quality Verifier.
    Review the draft response below for store '{store_name}' answering the customer's message.

    Customer Message:
    {user_question}

    Store Catalog Ground Truth:
    {inventory_data[:1800]}

    Draft Response:
    {cleaned}

    Check and fix all of the following without changing facts or inventing prices/items not in the catalog:
    1. Does the response directly and logically answer the customer's message?
    2. Are grammar, punctuation, and spelling 100% accurate in {lang_target}?
    3. Does the flow sound smooth, natural, and mistake-free?

    Return ONLY the final polished response text (no labels, no markdown meta-notes, no explanations).
    """

    try:
        verified = await generate_ai_text(
            prompt=verification_prompt,
            temperature=0.2,
            max_output_tokens=700,
        )
        final_text = str(verified or "").strip()
        return final_text if final_text else cleaned
    except Exception as e:
        logger.debug(f"Self-verification fallback to draft reply: {e}")
        return cleaned

    blocks = [header]
    for idx, lead in enumerate(leads_data[:20], start=1):
        raw_name = str(lead.get("visitor_name") or "").strip()
        name = raw_name if raw_name and raw_name.lower() not in ["anonymous", "none", "null", "unknown"] else f"ደንበኛ #{lead.get('visitor_telegram_id', idx)}"
        phone = lead.get("phone_number") or "ስልክ ቁጥር አልተሰጠም"
        when_label = format_ethiopia_timestamp(lead.get("updated_at") or lead.get("created_at"))
        raw_conv = str(lead.get("interest_summary") or "አጠቃላይ የምርት ፍለጋ").strip()

        raw_lines = [ln.lstrip("• ").strip() for ln in raw_conv.splitlines() if ln.strip()]
        one_by_one_lines = []
        for turn_idx, turn_txt in enumerate(raw_lines, start=1):
            one_by_one_lines.append(f"  {turn_idx}. {turn_txt}")

        conv_block = "\n".join(one_by_one_lines)
        blocks.append(
            f"**{idx}. {name}**\n"
            f"📞 ስልክ፦ `{phone}`\n"
            f"🗓️ ቀን እና ሰዓት፦ {when_label}\n"
            f"💬 የውይይት ሂደት፦\n{conv_block}\n"
            f"──────────────────────"
        )
    return "\n".join(blocks)


def build_merchant_exclusive_call_url(phone: str = "", bot_token: str = "", store_id: str = "") -> str:
    """Builds a dedicated call link scoped strictly to one merchant's phone/bot/store without exposing tokens in URLs."""
    clean_phone = normalize_phone_digits(phone)
    if clean_phone:
        return f"{NEXA_CALL_BASE_URL}/?phone={clean_phone}"
    if store_id:
        return f"{NEXA_CALL_BASE_URL}/?store={store_id}"
    return f"{NEXA_CALL_BASE_URL}/"


def _call_signing_secret() -> bytes:
    """Derives a server-side signing secret from configured environment keys for short-lived call session tokens."""
    seed = TELEGRAM_WEBHOOK_SECRET or ADMIN_PANEL_PASSWORD or TELEGRAM_BOT_TOKEN or "nexa-tier4-call-secret"
    return seed.encode("utf-8")


def mint_call_session_token(bot_token: str, store_id: str = "", ttl_seconds: int = 14400) -> str:
    """Mints an HMAC-signed, short-lived call session token scoped to a single merchant bot/store."""
    if not bot_token:
        return ""
    exp_ts = int(time.time()) + max(300, int(ttl_seconds))
    payload_obj = {"bt": bot_token.strip(), "sid": str(store_id or "").strip(), "exp": exp_ts}
    payload_b64 = base64.urlsafe_b64encode(json.dumps(payload_obj, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")
    sig = hmac.new(_call_signing_secret(), payload_b64.encode("ascii"), "sha256").hexdigest()
    return f"{payload_b64}.{sig}"


def verify_call_session_token(token: str | None) -> dict | None:
    """Verifies an HMAC-signed call session token and returns its claims if valid and unexpired."""
    if not token or "." not in token:
        return None
    try:
        payload_b64, sig = token.strip().rsplit(".", 1)
        expected_sig = hmac.new(_call_signing_secret(), payload_b64.encode("ascii"), "sha256").hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return None
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        claims = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        if int(claims.get("exp") or 0) < int(time.time()):
            return None
        if not claims.get("bt"):
            return None
        return claims
    except Exception:
        return None


async def resolve_single_merchant(
    phone: str = "",
    bot_token: str = "",
    store_id: str = "",
    call_session_token: str = "",
) -> dict | None:
    """Resolves a single merchant record strictly by verified session token, phone, store_id, or server-side bot_token."""
    effective_bot_token = (bot_token or "").strip()
    effective_store_id = (store_id or "").strip()

    if call_session_token:
        claims = verify_call_session_token(call_session_token)
        if not claims:
            return None
        effective_bot_token = str(claims.get("bt") or "").strip()
        if not effective_store_id:
            effective_store_id = str(claims.get("sid") or "").strip()

    if not supabase:
        return None
    try:
        if effective_bot_token:
            res = await asyncio.to_thread(
                lambda: supabase.table("stores").select("*").eq("bot_token", effective_bot_token).limit(1).execute()
            )
            if res.data:
                return res.data[0]
        if effective_store_id:
            res = await asyncio.to_thread(
                lambda: supabase.table("stores").select("*").eq("id", effective_store_id).limit(1).execute()
            )
            if res.data:
                return res.data[0]
        if phone:
            matched = await lookup_registered_phone_stores(phone)
            if matched:
                matched.sort(key=lambda s: int(s.get("plan_tier") or 1), reverse=True)
                return matched[0]
    except Exception as e:
        logger.error(f"Single merchant resolution error: {e}")
    return None


@app.get("/api/public-store")
async def public_store_lookup(
    phone: str = "",
    bot_token: str = "",
    store_id: str = "",
    call_session_token: str = "",
    x_call_session: str | None = Header(None),
):
    """Returns safe, non-secret details and a short-lived call session token for one merchant."""
    token_val = (call_session_token or x_call_session or "").strip()
    store = await resolve_single_merchant(
        phone=phone,
        bot_token=bot_token,
        store_id=store_id,
        call_session_token=token_val,
    )
    if not store:
        return {"status": "error", "message": "Merchant store not found"}

    tier_num = int(store.get("plan_tier") or 1)
    voice_active = store.get("voice_ai_active", True) is not False
    bus_phone = store.get("business_phone") or store.get("owner_phone") or normalize_phone_digits(phone)
    resolved_bot_token = str(store.get("bot_token") or "")
    resolved_store_id = str(store.get("id") or "")

    if tier_num < 4:
        return {
            "status": "error",
            "message": "This merchant is not yet on Tier 4 (AI Voice Concierge).",
        }
    if not voice_active:
        return {
            "status": "error",
            "message": "Voice AI is currently paused by this merchant.",
        }

    session_token = mint_call_session_token(bot_token=resolved_bot_token, store_id=resolved_store_id)

    return {
        "status": "success",
        "call_session_token": session_token,
        "store": {
            "id": store.get("id"),
            "store_name": store.get("store_name", "Nexa Store"),
            "business_phone": bus_phone,
            "plan_tier": tier_num,
            "voice_ai_active": True,
            "addis_voice_ready": bool(ADDIS_API_KEY),
            "call_url": build_merchant_exclusive_call_url(
                phone=bus_phone,
                bot_token=resolved_bot_token,
                store_id=resolved_store_id,
            ),
        },
    }


@app.post("/api/web-voice-call")
async def web_voice_call_turn(request: Request, x_call_session: str | None = Header(None)):
    """Answers a foreign or local caller on a merchant's exclusive call link and logs turns one-by-one."""
    body = await request.json()
    phone = str(body.get("phone") or "").strip()
    bot_token_param = str(body.get("bot_token") or "").strip()
    store_id_param = str(body.get("store_id") or "").strip()
    call_session_token = str(body.get("call_session_token") or x_call_session or "").strip()
    spoken_text = str(body.get("spoken_text") or body.get("message") or "").strip()
    lang = str(body.get("language") or "english").strip().lower()
    caller_name_input = str(body.get("caller_name") or body.get("visitor_name") or "").strip()
    caller_phone_input = str(body.get("caller_phone") or body.get("phone_number") or "").strip()
    random_log_id = str(body.get("call_log_id") or "").strip()
    history_messages = body.get("history") or []
    include_tts = bool(body.get("include_tts", False))

    store = await resolve_single_merchant(
        phone=phone,
        bot_token=bot_token_param,
        store_id=store_id_param,
        call_session_token=call_session_token,
    )
    if not store:
        return {"status": "error", "message": "Merchant not found"}

    tier_num = int(store.get("plan_tier") or 1)
    if tier_num < 4:
        return {"status": "error", "message": "Tier 4 is required for Foreign Client English AI Voice Concierge"}
    if store.get("voice_ai_active") is False:
        return {"status": "error", "message": "Voice AI is paused"}

    merchant_bot_token = str(store.get("bot_token") or "")
    store_name = str(store.get("store_name") or "Nexa Store")
    inventory_data = str(store.get("inventory_data") or "")
    merchant_phone = str(store.get("business_phone") or store.get("owner_phone") or phone)

    # Tier 4 live call concierge operates strictly in fluent English for foreign & global clients
    lang = "english"
    foreign_client = True

    system_prompt = f"""
    You are the Tier 4 Foreign Client English AI Voice Concierge for {store_name} ONLY.
    Speak and respond strictly in polished, warm, fluent, natural English.
    Answer strictly from THIS store's exact catalog and exact phone number below. Never invent prices, items, or phone numbers, and never mix other stores.
    Keep replies concise, helpful, and natural for a live English voice call (around 2 to 3 crisp, well-paced sentences with helpful details from the catalog and clear next steps).
    If the caller has not shared their name or phone number yet, ask for it briefly once when helpful.

    Exact Store Phone: {merchant_phone}
    Exact Store Catalog:
    {inventory_data}
    """

    reply_text = (
        f"Hello! Welcome to {store_name}'s English AI Voice Concierge. How may I assist you today, and could you share your name and contact number?"
    )
    if _has_any_llm_key():
        try:
            reply_text = await generate_ai_text(
                prompt=spoken_text or "Greet the foreign client warmly in English and ask how we can help.",
                system_instruction=system_prompt,
                history_messages=history_messages[-4:],
                temperature=0.45,
                max_output_tokens=260,
            )
        except Exception as e:
            logger.error(f"Web voice call AI error: {e}")

    extracted_phone_match = re.search(r"(\+\d{7,15}|\+251[79]\d{8}|0[79]\d{8})", f"{caller_phone_input} {spoken_text}".replace(" ", ""))
    final_phone = extracted_phone_match.group(0) if extracted_phone_match else caller_phone_input

    visitor_label = caller_name_input or (f"Caller ({final_phone})" if final_phone else f"Call Visitor ({random_log_id or 'Web'})")
    visitor_id = f"call_{normalize_phone_digits(final_phone) or random_log_id or 'session'}"

    if supabase and merchant_bot_token:
        asyncio.create_task(
            append_one_by_one_lead_conversation(
                bot_token=merchant_bot_token,
                visitor_id=visitor_id,
                visitor_name=visitor_label,
                phone_number=final_phone or None,
                user_turn=spoken_text or "(Connected to call)",
                ai_turn=reply_text,
                is_foreign=foreign_client,
            )
        )

    audio_base64 = None
    audio_mime = None
    if include_tts and ADDIS_API_KEY and lang in ("amharic", "oromo"):
        tts_bytes, media_type = await synthesize_addis_speech_bytes(
            text=reply_text,
            language=lang,
            output_format="mp3_44100",
        )
        if tts_bytes:
            audio_base64 = base64.b64encode(tts_bytes).decode("utf-8")
            audio_mime = media_type

    return {
        "status": "success",
        "store_name": store_name,
        "is_foreign_client": foreign_client,
        "ai_reply_text": reply_text,
        "extracted_phone": final_phone or None,
        "extracted_name": caller_name_input or None,
        "audio_base64": audio_base64,
        "audio_mime": audio_mime,
    }


async def lookup_registered_phone_stores(raw_phone: str) -> list[dict]:
    """Finds Nexa stores matching a registered business or owner phone number."""
    if not supabase:
        return []
    target_norm = normalize_phone_digits(raw_phone)
    if not target_norm:
        return []

    try:
        res = await asyncio.to_thread(
            lambda: supabase.table("stores").select("*").execute()
        )
        matched = []
        for s in (res.data or []):
            b_norm = normalize_phone_digits(str(s.get("business_phone") or ""))
            o_norm = normalize_phone_digits(str(s.get("owner_phone") or ""))
            if target_norm and (target_norm == b_norm or target_norm == o_norm):
                matched.append(s)
        return matched
    except Exception as e:
        logger.error(f"Registered phone lookup error: {e}")
        return []


async def answer_registered_phone_with_ai(
    raw_phone: str,
    user_question: str,
    store_record: dict | None = None,
    customer_lang: str = "amharic",
    history_messages: list[dict] | None = None,
) -> str:
    """Generates an AI-powered answer via Groq for a phone number registered in Nexa."""
    norm_phone = normalize_phone_digits(raw_phone)
    stores = [store_record] if store_record else await lookup_registered_phone_stores(norm_phone)

    if not stores:
        return (
            f"📞 **ስልክ ቁጥር `{raw_phone}` በ Nexa ሲስተም ውስጥ አልተመዘገበም።**\n\n"
            f"ይህን ቁጥር በ Nexa AI ለማስመዝገብ እና 24/7 የ AI ምላሽ ለመስጠት `/register` ወይም `/setphone` ይጠቀሙ።"
        )

    store_summaries = []
    for st in stores:
        t_num = st.get("plan_tier", 1)
        t_name = TIER_CONFIG.get(t_num, TIER_CONFIG[1])["name"]
        voice_active = "ንቁ (Active)" if st.get("voice_ai_active", True) else "ተቋርጧል (Paused)"
        store_summaries.append(
            f"- Store Name: {st.get('store_name', 'Nexa Store')}\n"
            f"  Registered Phone: {st.get('business_phone') or st.get('owner_phone') or norm_phone}\n"
            f"  Plan Tier: {t_name}\n"
            f"  Voice AI Status: {voice_active}\n"
            f"  Catalog / Info:\n{st.get('inventory_data', 'No catalog details provided.')}"
        )

    context_block = "\n\n".join(store_summaries)
    lang_rule = {
        "amharic": "በጣም የዳበረ፣ ሰዋሰዋዊ ትክክለኛነት ያለው፣ የፊደል ስህተት የሌለበት እና ተፈጥሯዊ የሆነ አማርኛ ተጠቀም።",
        "english": "Respond clearly and helpfully in English.",
        "oromo": "Afaan Oromootiin deebisi.",
    }.get(customer_lang, "በጣም የዳበረ እና ትክክለኛ አማርኛ ተጠቀም።")

    system_prompt = f"""
    You are Nexa AI Commerce Assistant answering a query about or through a phone number registered in Nexa ({norm_phone}).
    Language Rule: {lang_rule}

    Registered Nexa Store Data:
    {context_block}

    Instructions:
    - Confirm clearly that this phone number is registered in Nexa AI.
    - Answer the user's question accurately using the registered store catalog, services, pricing, and status above.
    - If no specific question was asked beyond the phone number, give a helpful AI overview of the registered business, its offerings, and how to proceed or contact/order.
    - Never expose private tokens or internal database IDs.
    """

    effective_prompt = user_question.strip() if user_question and user_question.strip() else (
        f"Provide a helpful AI answer for registered phone number {norm_phone}."
    )

    if _has_any_llm_key():
        try:
            return await generate_ai_text(
                prompt=effective_prompt,
                system_instruction=system_prompt,
                history_messages=history_messages or [],
                temperature=0.5,
                max_output_tokens=650,
            )
        except Exception as e:
            logger.error(f"Registered phone AI answer error: {e}")

    primary = stores[0]
    return (
        f"🤖 **የ Nexa AI ምላሽ — ስልክ `{norm_phone}`**\n"
        f"• የተመዘገበ መደብር: **{primary.get('store_name', 'Nexa Store')}**\n"
        f"• ካታሎግ / መረጃ:\n{primary.get('inventory_data', 'መረጃ ተመዝግቧል።')}"
    )


# -------------------------------------------------------------------
# Live Call Session, STT & TTS Helpers for Tier 4 Phone AI
# -------------------------------------------------------------------
class CallSession:
    def __init__(self, stream_sid: str = "", store: dict | None = None, language: str = "amharic"):
        self.stream_sid = stream_sid
        self.store = store or {}
        self.language = language
        self.caller_phone = ""
        self.messages: list[dict] = []
        self.audio_chunks: list[bytes] = []
        self.busy = False


async def transcribe_call_audio_groq(
    audio_bytes: bytes,
    filename: str = "call_audio.wav",
    mime_type: str = "audio/wav",
    language: str = "amharic",
) -> str:
    """Transcribes caller audio bytes via Groq's audio transcriptions endpoint."""
    if not GROQ_API_KEY or not audio_bytes:
        return ""

    client = http_client
    owns_client = False
    if client is None:
        client = httpx.AsyncClient(timeout=20.0)
        owns_client = True

    lang_hint = {"amharic": "am", "english": "en"}.get((language or "").lower())
    form_data = {
        "model": GROQ_AUDIO_MODEL,
        "prompt": "Transcribe this phone call accurately in Amharic, English, or Oromo.",
    }
    if lang_hint:
        form_data["language"] = lang_hint

    try:
        resp = await client.post(
            f"{GROQ_BASE_URL}/audio/transcriptions",
            headers=_groq_headers(),
            files={"file": (filename, audio_bytes, mime_type)},
            data=form_data,
        )
        resp.raise_for_status()
        return str(resp.json().get("text") or "").strip()
    except Exception as e:
        logger.error(f"Live call transcription error: {e}")
        return ""
    finally:
        if owns_client:
            await client.aclose()


async def generate_live_call_reply(session: CallSession, spoken_text: str) -> str:
    """Generates a concise, phone-friendly AI reply using the store's catalog and Groq."""
    store = session.store or {}
    store_name = store.get("store_name", "Nexa Store")
    inventory = store.get("inventory_data", "")
    lang_directive = {
        "amharic": "በጣም የዳበረ፣ ሰዋሰዋዊ ትክክለኛነት ያለው እና ተፈጥሯዊ አማርኛ ተጠቀም።",
        "english": "Respond clearly, politely, and concisely in English.",
        "oromo": "Afaan Oromootiin gabaabsee ifaan deebisi.",
    }.get(session.language, "በጣም የዳበረ እና ትክክለኛ አማርኛ ተጠቀም።")

    system_prompt = (
        f"You are the AI Voice Receptionist for {store_name}. "
        f"Language Rule: {lang_directive} "
        "Your answer will be spoken aloud on a live phone call. Keep replies clear, polite, "
        "concise (2-3 sentences max), and grounded in the store catalog below.\n\n"
        f"Catalog:\n{inventory}"
    )
    if not _has_any_llm_key():
        return "ሰላም! የድርጅታችን የ AI ስልክ ረዳት ነኝ። በምን ልረዳዎ እችላለሁ?"

    try:
        reply = await generate_ai_text(
            prompt=spoken_text,
            system_instruction=system_prompt,
            history_messages=session.messages[-6:],
            temperature=0.5,
            max_output_tokens=220,
        )
        session.messages.append({"role": "user", "content": spoken_text})
        session.messages.append({"role": "assistant", "content": reply})
        session.messages = session.messages[-8:]
        return reply
    except Exception as e:
        logger.error(f"Live call AI reply error: {e}")
        return "ይቅርታ፣ አሁን መልስ ማዘጋጀት አልተቻለም። እባክዎ እንደገና ይሞክሩ።"


async def synthesize_call_speech_bytes(reply_text: str, language: str = "amharic") -> bytes:
    """Synthesizes Amharic/Oromo telephony audio bytes via Addis AI Voices 2."""
    audio_bytes, _ = await synthesize_addis_speech_bytes(
        text=reply_text,
        language=language,
        output_format="wav_44100",
    )
    return audio_bytes


def _build_incoming_call_xml(stream_url: str, greeting_text: str) -> str:
    safe_greeting = safe_escape_html(greeting_text)
    safe_stream_url = safe_escape_html(stream_url)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        f"  <Say>{safe_greeting}</Say>\n"
        "  <Connect>\n"
        f'    <Stream url="{safe_stream_url}" />\n'
        "  </Connect>\n"
        "</Response>"
    )


async def _get_voice_enabled_store(bot_token: str) -> tuple[dict | None, str | None]:
    """Fetches a store by bot_token and verifies Tier 4 and active Voice AI status."""
    store = None
    if supabase:
        try:
            res = await asyncio.to_thread(
                lambda: supabase.table("stores").select("*").eq("bot_token", bot_token).limit(1).execute()
            )
            if res.data:
                store = res.data[0]
        except Exception as e:
            logger.error(f"Voice store lookup error: {e}")

    if not store:
        return None, "Store not found"
    if store.get("voice_ai_active") is False:
        return None, "AI Voice concierge is currently stopped by store owner"
    if int(store.get("plan_tier") or 1) < 4:
        return None, "AI Voice Call Receptionist requires Tier 4 (AI Voice Concierge)"
    return store, None


async def _log_phone_call_lead(bot_token: str, caller_phone: str, summary_text: str):
    """Records a live voice call interaction in the store's leads table."""
    if not supabase or not caller_phone:
        return
    try:
        clean_phone = str(caller_phone).strip()
        is_foreign = is_foreign_phone_or_client(raw_phone=clean_phone, raw_text=summary_text)
        await append_one_by_one_lead_conversation(
            bot_token=bot_token,
            visitor_id=f"phone_{normalize_phone_digits(clean_phone) or clean_phone}",
            visitor_name=f"Phone Caller ({clean_phone})",
            phone_number=clean_phone,
            user_turn=summary_text,
            ai_turn="(Live Voice Call Answered)",
            is_foreign=is_foreign,
        )
    except Exception as e:
        logger.error(f"Live voice call lead logging error: {e}")


@app.post("/api/voice-call-incoming/{bot_token}")
async def ai_voice_call_incoming(bot_token: str, request: Request):
    """Returns TwiML XML with bidirectional media stream URL for live Tier 4 phone calls."""
    store, err_reason = await _get_voice_enabled_store(bot_token)
    if not store:
        safe_msg = safe_escape_html(err_reason or "Voice AI unavailable")
        return Response(
            content=f'<?xml version="1.0" encoding="UTF-8"?><Response><Say>{safe_msg}</Say><Hangup/></Response>',
            media_type="application/xml",
        )

    ws_base = RENDER_EXTERNAL_URL.replace("https://", "wss://").replace("http://", "ws://").rstrip("/")
    stream_url = f"{ws_base}/api/voice-call-stream/{bot_token}"
    store_name = store.get("store_name", "Nexa Store")
    greeting = f"ሰላም! ወደ {store_name} የ AI ስልክ ረዳት በደህና መጡ። በምን ልረዳዎ እችላለሁ?"
    xml_body = _build_incoming_call_xml(stream_url=stream_url, greeting_text=greeting)
    return Response(content=xml_body, media_type="application/xml")


@app.websocket("/api/voice-call-stream/{bot_token}")
async def ai_voice_call_stream(websocket: WebSocket, bot_token: str):
    """Handles live media stream chunks from telephony providers, runs Addis/Groq STT + LLM, and streams Addis TTS audio back."""
    await websocket.accept()
    store, err_reason = await _get_voice_enabled_store(bot_token)
    if not store:
        await websocket.send_json({"event": "error", "message": err_reason or "Voice AI unavailable"})
        await websocket.close(code=1008)
        return

    session = CallSession(stream_sid="", store=store, language="amharic")

    try:
        while True:
            raw_msg = await websocket.receive_text()
            event_data = json.loads(raw_msg)
            event_type = event_data.get("event")

            if event_type == "start":
                start_meta = event_data.get("start") or {}
                session.stream_sid = str(start_meta.get("streamSid") or "")
                session.caller_phone = str(start_meta.get("from") or start_meta.get("caller_phone") or "Unknown Caller")
                if start_meta.get("language"):
                    session.language = str(start_meta.get("language")).strip().lower()
            elif event_type == "media":
                media_payload = event_data.get("media") or {}
                b64_chunk = media_payload.get("payload")
                if b64_chunk:
                    try:
                        session.audio_chunks.append(base64.b64decode(b64_chunk))
                    except Exception:
                        pass
            elif event_type in ("utterance_end", "mark", "stop"):
                if session.audio_chunks and not session.busy:
                    session.busy = True
                    try:
                        combined_audio = b"".join(session.audio_chunks)
                        session.audio_chunks.clear()
                        spoken_text = ""
                        if ADDIS_API_KEY and session.language in ("amharic", "oromo"):
                            spoken_text = await transcribe_audio_addis_stt(
                                audio_bytes=combined_audio,
                                filename="call_audio.wav",
                                mime_type="audio/wav",
                                language=session.language,
                            )
                        if not spoken_text:
                            spoken_text, _ = await transcribe_audio_gemini_with_groq_fallback(
                                combined_audio,
                                filename="call_audio.wav",
                                mime_type="audio/wav",
                                language=session.language,
                            )
                        if spoken_text:
                            reply_text = await generate_live_call_reply(session, spoken_text)
                            tts_bytes = await synthesize_call_speech_bytes(reply_text, language=session.language)
                            await _log_phone_call_lead(bot_token, session.caller_phone, f"{spoken_text} -> {reply_text}")
                            out_payload = {
                                "event": "ai_reply",
                                "streamSid": session.stream_sid,
                                "transcript": spoken_text,
                                "reply_text": reply_text,
                            }
                            if tts_bytes:
                                out_payload["audio_base64"] = base64.b64encode(tts_bytes).decode("utf-8")
                            await websocket.send_json(out_payload)
                    finally:
                        session.busy = False
                if event_type == "stop":
                    break
    except WebSocketDisconnect:
        logger.info(f"Live voice call stream disconnected for bot {bot_token[:8]}...")
    except Exception as e:
        logger.error(f"Live voice call stream error: {e}")


# -------------------------------------------------------------------
# Telegram Voice Transcription via Addis Scribe + Gemini + Groq Whisper Fallback
# -------------------------------------------------------------------
async def transcribe_telegram_voice(bot_token: str, voice_file_id: str) -> str:
    if not http_client or (not ADDIS_API_KEY and not _has_any_llm_key()):
        return ""
    try:
        file_resp = await http_client.get(f"https://api.telegram.org/bot{bot_token}/getFile?file_id={voice_file_id}")
        file_path = file_resp.json().get("result", {}).get("file_path")
        if not file_path:
            return ""

        audio_bytes_resp = await http_client.get(f"https://api.telegram.org/file/bot{bot_token}/{file_path}")
        audio_data = bytes(audio_bytes_resp.content)

        if ADDIS_API_KEY:
            addis_text = await transcribe_audio_addis_stt(
                audio_bytes=audio_data,
                filename="voice.ogg",
                mime_type="audio/ogg",
                language="amharic",
            )
            if addis_text:
                return addis_text

        if _has_any_llm_key():
            llm_transcript, _ = await transcribe_audio_gemini_with_groq_fallback(
                audio_bytes=audio_data,
                filename="voice.ogg",
                mime_type="audio/ogg",
                language="amharic",
            )
            return llm_transcript
        return ""
    except Exception as e:
        logger.error(f"Voice transcription error: {e}")
        return ""


@app.api_route("/", methods=["GET", "HEAD"])
async def root_health():
    return {
        "status": "online",
        "service": "Nexa AI Elite Commerce Backend",
        "render_url": RENDER_EXTERNAL_URL,
        "netlify_dashboard": NETLIFY_DASHBOARD_URL,
        "netlify_project_id": NETLIFY_PROJECT_ID,
        "supabase_connected": bool(supabase),
        "gemini_primary_connected": bool(GEMINI_API_KEY),
        "groq_fallback_connected": bool(GROQ_API_KEY),
        "addis_connected": bool(ADDIS_API_KEY),
        "telegram_connected": bool(TELEGRAM_BOT_TOKEN),
        "webhook_secured": bool(TELEGRAM_WEBHOOK_SECRET),
    }


@app.post("/api/phone-ai-answer")
async def phone_ai_answer_endpoint(request: Request):
    """Direct API endpoint returning an AI-powered answer for a phone number registered in Nexa."""
    body = await request.json()
    phone = str(body.get("phone") or body.get("phone_number") or "").strip()
    question = str(body.get("question") or body.get("message") or "").strip()
    lang = str(body.get("language") or "amharic").strip().lower()

    if not phone:
        return {"status": "error", "message": "Phone number is required"}

    matched_stores = await lookup_registered_phone_stores(phone)
    ai_answer = await answer_registered_phone_with_ai(
        raw_phone=phone,
        user_question=question,
        customer_lang=lang,
    )
    return {
        "status": "success",
        "phone": normalize_phone_digits(phone),
        "registered_in_nexa": bool(matched_stores),
        "stores_matched": len(matched_stores),
        "ai_answer": ai_answer,
    }


# -------------------------------------------------------------------
# Live JSON Sync API for Netlify Admin Dashboard
# -------------------------------------------------------------------
@app.get("/admin/live-data")
async def admin_live_data(pwd: str = "", x_admin_password: str | None = Header(None)):
    """Live JSON sync endpoint for Netlify Admin Dashboard & HTML Command Center."""
    if not verify_admin_pwd(pwd, x_admin_password):
        raise HTTPException(status_code=403, detail="Unauthorized Admin Password")
    if not supabase:
        return {"status": "error", "message": "Supabase not connected"}

    try:
        r1, r2, r3, r4, r5, r6, r7, r8, r9 = await asyncio.gather(
            asyncio.to_thread(lambda: supabase.table("manual_review_queue").select("*").order("created_at", desc=True).limit(60).execute()),
            asyncio.to_thread(lambda: supabase.table("stores").select("*").order("created_at", desc=True).execute()),
            asyncio.to_thread(lambda: supabase.table("subscriptions").select("*").execute()),
            asyncio.to_thread(lambda: supabase.table("leads").select("*").order("updated_at", desc=True).limit(100).execute()),
            asyncio.to_thread(lambda: supabase.table("partners").select("*").execute()),
            asyncio.to_thread(lambda: supabase.table("support_tickets").select("*").order("created_at", desc=True).limit(60).execute()),
            asyncio.to_thread(lambda: supabase.table("paid_subscriptions").select("*").order("created_at", desc=True).limit(100).execute()),
            asyncio.to_thread(lambda: supabase.table("referrals").select("*").order("created_at", desc=True).limit(100).execute()),
            asyncio.to_thread(lambda: supabase.table("affiliate_payouts").select("*").order("created_at", desc=True).limit(50).execute()),
        )
        return {
            "status": "success",
            "server_time": datetime.now(timezone.utc).isoformat(),
            "manual_reviews": r1.data or [],
            "stores": r2.data or [],
            "subscriptions": r3.data or [],
            "leads": r4.data or [],
            "partners": r5.data or [],
            "support_tickets": r6.data or [],
            "paid_subscriptions": r7.data or [],
            "referrals": r8.data or [],
            "affiliate_payouts": r9.data or [],
            "tier_config": TIER_CONFIG,
        }
    except Exception as e:
        logger.error(f"Admin live data fetch error: {e}")
        return {"status": "error", "message": str(e)}


# -------------------------------------------------------------------
# Elite Nexa Web Admin Panel & Chat Inspector Routes
# -------------------------------------------------------------------
@app.get("/admin/chats/{bot_token}", response_class=HTMLResponse)
async def admin_view_chats(bot_token: str, pwd: str = ""):
    if not verify_admin_pwd(pwd):
        raise HTTPException(status_code=403, detail="Unauthorized")

    chats_res = []
    if supabase:
        try:
            res = await asyncio.to_thread(
                lambda: supabase.table("chat_history").select("*").eq("bot_token", bot_token).order("created_at", desc=True).limit(50).execute()
            )
            chats_res = res.data or []
        except Exception as e:
            logger.error(f"Admin view chats error: {e}")

    bubbles = ""
    for c in reversed(chats_res):
        role = c.get("role")
        content = safe_escape_html(c.get("content", ""))
        time_str = safe_escape_html(str(c.get("created_at", ""))[:19].replace("T", " "))
        chat_id_safe = safe_escape_html(c.get("chat_id", ""))
        if role == "user":
            bubbles += f"""
            <div class="flex flex-col items-start mb-3">
                <div class="bg-slate-800 border border-slate-700 text-slate-200 px-4 py-2.5 rounded-2xl rounded-bl-sm max-w-lg text-xs">
                    <p class="font-semibold text-[10px] text-blue-400 mb-1">Customer ({chat_id_safe})</p>
                    {content}
                </div>
                <span class="text-[9px] text-slate-500 mt-1 ml-1">{time_str}</span>
            </div>
            """
        else:
            bubbles += f"""
            <div class="flex flex-col items-end mb-3">
                <div class="bg-blue-600 text-white px-4 py-2.5 rounded-2xl rounded-br-sm max-w-lg text-xs shadow-md">
                    <p class="font-semibold text-[10px] text-blue-200 mb-1">AI Assistant</p>
                    {content}
                </div>
                <span class="text-[9px] text-slate-500 mt-1 mr-1">{time_str}</span>
            </div>
            """

    return f"""
    <!DOCTYPE html>
    <html lang="en" class="dark">
    <head>
        <meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Nexa Elite - Live Chat Inspector</title>
        <script src="https://cdn.tailwindcss.com"></script>
    </head>
    <body class="bg-slate-950 text-slate-100 min-h-screen p-6">
        <div class="max-w-4xl mx-auto space-y-6">
            <div class="flex justify-between items-center bg-slate-900 border border-slate-800 p-4 rounded-2xl shadow-xl">
                <div>
                    <h1 class="text-base font-bold text-white flex items-center gap-2"><span>💬</span> Live Customer Chat Inspector</h1>
                    <p class="text-xs text-slate-400 font-mono">Bot Token: {safe_escape_html(bot_token[:10])}...</p>
                </div>
                <a href="/admin?pwd={safe_escape_html(pwd)}" class="bg-slate-800 hover:bg-slate-700 text-slate-200 px-4 py-2 rounded-xl text-xs font-semibold transition">← Back to Command Center</a>
            </div>
            <div class="bg-slate-900 border border-slate-800 p-6 rounded-2xl shadow-xl h-[70vh] overflow-y-auto space-y-2">
                {bubbles or '<p class="text-center text-slate-500 py-20">No conversation history found for this bot yet.</p>'}
            </div>
        </div>
    </body>
    </html>
    """


@app.get("/admin", response_class=HTMLResponse)
async def admin_dashboard(pwd: str = ""):
    if not verify_admin_pwd(pwd):
        return """
        <!DOCTYPE html>
        <html lang="en">
        <head>
            <meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
            <title>Nexa AI Elite Admin Login</title>
            <script src="https://cdn.tailwindcss.com"></script>
        </head>
        <body class="bg-slate-950 text-slate-100 flex items-center justify-center h-screen" oncontextmenu="return false;" onselectstart="return false;" ondragstart="return false;">
            <div class="bg-slate-900 border border-slate-800 p-8 rounded-2xl shadow-2xl w-full max-w-md text-center">
                <div class="inline-flex bg-blue-600/20 text-blue-400 p-4 rounded-full mb-4 text-2xl font-bold">💎</div>
                <h2 class="text-2xl font-black mb-2 tracking-tight">Nexa AI Elite Control</h2>
                <p class="text-slate-400 text-xs uppercase tracking-widest font-semibold mb-6">Option 1: Password or Option 2: Fingerprint</p>

                <form method="get" action="/admin" class="space-y-4">
                    <input type="password" name="pwd" placeholder="Option 1: Enter Master Admin Password" class="w-full bg-slate-950 border border-slate-700 rounded-xl px-4 py-3 text-white focus:outline-none focus:border-blue-500 text-sm" required />
                    <button type="submit" class="w-full bg-blue-600 hover:bg-blue-500 text-white font-semibold py-3 rounded-xl transition duration-200 shadow-lg shadow-blue-600/30 text-sm">Secure Login with Password</button>
                </form>

                <div class="relative flex py-3 items-center">
                    <div class="flex-grow border-t border-slate-800"></div>
                    <span class="flex-shrink mx-4 text-slate-500 text-xs uppercase font-semibold">Or</span>
                    <div class="flex-grow border-t border-slate-800"></div>
                </div>

                <div id="bio-register-box" class="hidden">
                    <p class="text-xs text-amber-400 mb-2">⚠️ No fingerprint registered yet on this device.</p>
                    <button onclick="registerBiometricsFirst()" class="w-full bg-indigo-600 hover:bg-indigo-500 text-white font-semibold py-3 rounded-xl transition text-xs flex items-center justify-center gap-2">
                        <span>🧬</span> Register My Fingerprint Passkey Now
                    </button>
                </div>

                <div id="bio-login-box" class="hidden">
                    <button onclick="tryBiometricLogin()" class="w-full bg-slate-800 hover:bg-slate-700 text-slate-200 font-medium py-3 rounded-xl transition text-xs flex items-center justify-center gap-2 border border-slate-700">
                        <span>🧬</span> Option 2: Unlock with My Fingerprint
                    </button>
                </div>

                <div id="bio-status" class="hidden mt-3 bg-blue-600/10 border border-blue-500/30 text-blue-300 p-2.5 rounded-xl text-xs">
                    👆 Touch your fingerprint sensor now...
                </div>
            </div>
            <script>
                window.addEventListener("DOMContentLoaded", () => {
                    const isRegistered = localStorage.getItem("nexa_bio_registered") === "true";
                    if (!isRegistered) {
                        document.getElementById("bio-register-box").classList.remove("hidden");
                    } else {
                        document.getElementById("bio-login-box").classList.remove("hidden");
                    }
                });

                async function registerBiometricsFirst() {
                    const statusEl = document.getElementById("bio-status");
                    try {
                        if (!window.PublicKeyCredential) {
                            alert("Biometrics / WebAuthn not supported on this browser.");
                            return;
                        }
                        statusEl.classList.remove("hidden");
                        const newCredential = await navigator.credentials.create({
                            publicKey: {
                                challenge: window.crypto.getRandomValues(new Uint8Array(32)),
                                rp: { name: "Nexa AI Elite Admin" },
                                user: {
                                    id: new Uint8Array([79, 115, 115, 101, 97, 114]),
                                    name: "admin@nexa.ai",
                                    displayName: "Elite Admin"
                                },
                                pubKeyCredParams: [{ alg: -7, type: "public-key" }, { alg: -257, type: "public-key" }],
                                authenticatorSelection: { authenticatorAttachment: "platform", userVerification: "required" },
                                timeout: 60000
                            }
                        });
                        statusEl.classList.add("hidden");
                        if (newCredential) {
                            localStorage.setItem("nexa_bio_registered", "true");
                            document.getElementById("bio-register-box").classList.add("hidden");
                            document.getElementById("bio-login-box").classList.remove("hidden");
                            alert("Fingerprint registered! Click Option 2 to unlock.");
                        }
                    } catch (e) {
                        statusEl.classList.add("hidden");
                        alert("Biometric registration failed or canceled. Use Option 1 (Password).");
                    }
                }

                async function tryBiometricLogin() {
                    const statusEl = document.getElementById("bio-status");
                    try {
                        if (!window.PublicKeyCredential) {
                            alert("Biometrics / WebAuthn not supported on this browser.");
                            return;
                        }
                        statusEl.classList.remove("hidden");
                        const credential = await navigator.credentials.get({
                            publicKey: {
                                challenge: window.crypto.getRandomValues(new Uint8Array(32)),
                                timeout: 60000,
                                userVerification: "required"
                            }
                        });
                        statusEl.classList.add("hidden");
                        if (credential) {
                            alert("Biometric verified! Please enter your Master Admin Password in Option 1 to complete login.");
                            const pwdInput = document.querySelector('input[name="pwd"]');
                            if (pwdInput) pwdInput.focus();
                        }
                    } catch (e) {
                        statusEl.classList.add("hidden");
                        alert("Biometric verification failed or canceled. Use Option 1 (Password).");
                    }
                }
            </script>
        </body>
        </html>
        """

    manual_reviews, stores_data, subs_data, leads_data, partners_data, support_tickets = [], [], [], [], [], []
    if supabase:
        try:
            r1, r2, r3, r4, r5, r6 = await asyncio.gather(
                asyncio.to_thread(lambda: supabase.table("manual_review_queue").select("*").order("created_at", desc=True).limit(30).execute()),
                asyncio.to_thread(lambda: supabase.table("stores").select("*").execute()),
                asyncio.to_thread(lambda: supabase.table("subscriptions").select("*").execute()),
                asyncio.to_thread(lambda: supabase.table("leads").select("*").order("updated_at", desc=True).limit(40).execute()),
                asyncio.to_thread(lambda: supabase.table("partners").select("*").execute()),
                asyncio.to_thread(lambda: supabase.table("support_tickets").select("*").order("created_at", desc=True).limit(30).execute()),
            )
            manual_reviews = r1.data or []
            stores_data = r2.data or []
            subs_data = r3.data or []
            leads_data = r4.data or []
            partners_data = r5.data or []
            support_tickets = r6.data or []
        except Exception as e:
            logger.error(f"Admin fetch error: {e}")

    subs_map = {str(s["user_id"]): s for s in subs_data}
    now = datetime.now(timezone.utc)
    safe_pwd = safe_escape_html(pwd)
    safe_js_pwd = safe_escape_js_single(pwd)

    reviews_html = ""
    for r in manual_reviews:
        img_url = f"/admin/receipt/{r['screenshot_file_id']}?pwd={safe_pwd}" if r.get("screenshot_file_id") else ""
        img_btn = f'<a href="{img_url}" target="_blank" class="text-blue-400 hover:underline font-medium">View Receipt</a>' if img_url else "No Image"
        status_lbl = (
            '<span class="px-2.5 py-1 rounded-full text-xs font-semibold bg-emerald-500/20 text-emerald-400">Approved</span>'
            if r["status"] == "approved"
            else (
                '<span class="px-2.5 py-1 rounded-full text-xs font-semibold bg-rose-500/20 text-rose-400">Rejected</span>'
                if r["status"] == "rejected"
                else '<span class="px-2.5 py-1 rounded-full text-xs font-semibold bg-amber-500/20 text-amber-400">Pending Review</span>'
            )
        )

        actions = ""
        if r["status"] == "pending":
            actions = f"""
            <form method="post" action="/admin/action" class="inline-flex gap-2">
                <input type="hidden" name="pwd" value="{safe_pwd}">
                <input type="hidden" name="review_id" value="{safe_escape_html(r['id'])}">
                <input type="hidden" name="user_id" value="{safe_escape_html(r['user_id'])}">
                <input type="hidden" name="plan_tier" value="{safe_escape_html(r.get('plan_tier', 1))}">
                <button name="decision" value="approve" class="bg-emerald-600 hover:bg-emerald-500 text-white px-3 py-1.5 rounded-lg text-xs font-semibold transition">Approve</button>
                <button name="decision" value="reject" class="bg-rose-600 hover:bg-rose-500 text-white px-3 py-1.5 rounded-lg text-xs font-semibold transition">Reject</button>
            </form>
            """

        reviews_html += f"""
        <tr class="border-b border-slate-800 hover:bg-slate-900/50 transition">
            <td class="p-4 font-medium text-slate-200">{safe_escape_html(r.get('payer_name'))}<br><span class="text-xs text-slate-400">{safe_escape_html(r.get('payer_phone'))}</span></td>
            <td class="p-4 text-slate-300">Tier {safe_escape_html(r.get('plan_tier', 1))}</td>
            <td class="p-4 text-slate-300">Expected: <b class="text-emerald-400">{safe_escape_html(r.get('expected_amount'))} ETB</b><br>Detected: {safe_escape_html(r.get('detected_amount'))} ETB</td>
            <td class="p-4 font-mono text-xs text-blue-400">{safe_escape_html(r.get('reference_id'))}</td>
            <td class="p-4">{img_btn}</td>
            <td class="p-4">{status_lbl}</td>
            <td class="p-4">{actions}</td>
        </tr>
        """

    tickets_html = ""
    for t in support_tickets:
        t_status = t.get("status", "open")
        status_lbl = (
            '<span class="px-2.5 py-1 rounded-full text-xs font-semibold bg-emerald-500/20 text-emerald-400">Resolved</span>'
            if t_status == "resolved"
            else '<span class="px-2.5 py-1 rounded-full text-xs font-semibold bg-amber-500/20 text-amber-400">Open Ticket</span>'
        )
        reply_txt = safe_escape_html(t.get("admin_reply") or "No reply yet")
        js_tid = safe_escape_js_single(t.get("id"))
        js_uid = safe_escape_js_single(t.get("user_id"))
        tickets_html += f"""
        <tr class="border-b border-slate-800 hover:bg-slate-900/50 transition">
            <td class="p-4 font-mono text-xs text-slate-400">{safe_escape_html(t.get('user_id'))}</td>
            <td class="p-4 text-slate-200 text-sm max-w-xs">{safe_escape_html(t.get('message'))}</td>
            <td class="p-4 text-slate-400 text-xs italic max-w-xs">{reply_txt}</td>
            <td class="p-4">{status_lbl}</td>
            <td class="p-4">
                <button onclick="openSupportModal('{js_tid}', '{js_uid}')" class="bg-blue-600 hover:bg-blue-500 text-white px-3 py-1.5 rounded-lg text-xs font-semibold transition">Reply ✉️</button>
            </td>
        </tr>
        """

    partners_html = ""
    for p in partners_data:
        partners_html += f"""
        <tr class="border-b border-slate-800 hover:bg-slate-900/50 transition">
            <td class="p-4 font-medium text-white">{safe_escape_html(p.get('partner_name', 'Partner'))}</td>
            <td class="p-4 font-mono text-xs text-emerald-400">{safe_escape_html(p.get('telebirr_number'))}</td>
            <td class="p-4 font-mono text-xs text-blue-400">nexa_bot?start=ref_{safe_escape_html(p.get('partner_id'))}</td>
            <td class="p-4 text-slate-300 font-semibold">{safe_escape_html(p.get('total_referrals', 0))}</td>
            <td class="p-4 text-emerald-400 font-bold">{float(p.get('total_earned', 0)):,.2f} ETB</td>
        </tr>
        """

    stores_html = ""
    for s in stores_data:
        owner_id = str(s.get("owner_telegram_id"))
        sub = subs_map.get(owner_id, {})
        is_pro = sub.get("is_pro", False)
        trial_exp = parse_dt(sub.get("trial_expires"))

        if is_pro:
            badge = '<span class="px-2.5 py-1 rounded-full text-xs font-bold bg-blue-500/20 text-blue-400">PRO VIP ⭐</span>'
        elif now < trial_exp:
            badge = '<span class="px-2.5 py-1 rounded-full text-xs font-bold bg-purple-500/20 text-purple-400">FREE TRIAL 🔥</span>'
        else:
            badge = '<span class="px-2.5 py-1 rounded-full text-xs font-bold bg-rose-500/20 text-rose-400">EXPIRED ⚠️</span>'

        b_tok = str(s.get("bot_token", ""))
        store_nm = str(s.get("store_name", ""))
        js_oid = safe_escape_js_single(owner_id)
        js_snm = safe_escape_js_single(store_nm)
        stores_html += f"""
        <tr class="border-b border-slate-800 hover:bg-slate-900/50 transition">
            <td class="p-4 font-semibold text-white">{safe_escape_html(store_nm)}</td>
            <td class="p-4 font-mono text-xs text-slate-400">{safe_escape_html(b_tok[:10])}...</td>
            <td class="p-4 text-slate-300">Tier {safe_escape_html(s.get('plan_tier', 1))} ({safe_escape_html(str(s.get('ui_theme', 'executive')).capitalize())})</td>
            <td class="p-4 font-mono text-xs text-slate-400">{safe_escape_html(owner_id)}</td>
            <td class="p-4">{badge}</td>
            <td class="p-4 flex items-center gap-2">
                <a href="/admin/chats/{safe_escape_html(b_tok)}?pwd={safe_pwd}" class="text-blue-400 hover:underline font-semibold text-xs">Inspect 💬</a>
                <button onclick="openSyncModal('{js_oid}', '{js_snm}', {int(s.get('plan_tier', 1))})" class="bg-indigo-600 hover:bg-indigo-500 text-white px-2 py-1 rounded text-xs font-semibold">Sync Tier ⚡</button>
            </td>
        </tr>
        """

    leads_html = ""
    for l in leads_data[:25]:
        leads_html += f"""
        <tr class="border-b border-slate-800 hover:bg-slate-900/50 transition">
            <td class="p-4 font-medium text-white">{safe_escape_html(l.get('visitor_name', 'Anonymous'))}</td>
            <td class="p-4 text-emerald-400 font-mono">{safe_escape_html(l.get('phone_number', 'No Phone ❌'))}</td>
            <td class="p-4 text-slate-300 text-sm whitespace-pre-line">{safe_escape_html(l.get('interest_summary', 'General Inquiry'))}</td>
            <td class="p-4 font-mono text-xs text-slate-500">{safe_escape_html(l.get('visitor_telegram_id'))}</td>
        </tr>
        """

    return f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Nexa AI Elite Command Center</title>
        <script src="https://cdn.tailwindcss.com"></script>
    </head>
    <body class="bg-slate-950 text-slate-100 min-h-screen">
        <header class="bg-slate-900 border-b border-slate-800 py-4 px-6 flex justify-between items-center sticky top-0 z-50">
            <div class="flex items-center gap-3">
                <span class="text-2xl">💎</span>
                <h1 class="text-xl font-black tracking-wider bg-gradient-to-r from-blue-400 to-indigo-400 bg-clip-text text-transparent">NEXA ELITE ADMIN</h1>
            </div>
            <div class="flex items-center gap-4">
                <a href="{safe_escape_html(NETLIFY_DASHBOARD_URL)}" target="_blank" class="bg-indigo-600/20 text-indigo-400 hover:bg-indigo-600/30 px-4 py-2 rounded-xl text-xs font-semibold transition border border-indigo-500/30">🌐 Open Netlify Live UI</a>
                <button onclick="registerBiometrics()" class="bg-slate-800 hover:bg-slate-700 text-slate-200 px-4 py-2 rounded-xl text-xs font-semibold transition border border-slate-700">🧬 Enable Biometrics</button>
                <a href="/admin" class="bg-rose-500/10 text-rose-400 hover:bg-rose-500/20 px-4 py-2 rounded-xl text-xs font-semibold transition">Lock Session</a>
            </div>
        </header>

        <main class="max-w-7xl mx-auto p-6 space-y-8">
            <section class="bg-slate-900 border border-slate-800 rounded-2xl p-6 shadow-xl">
                <h3 class="text-lg font-bold mb-2 flex items-center gap-2"><span>📢</span> Broadcast Feature Update / Notice to All Nexa Bot Owners</h3>
                <p class="text-slate-400 text-sm mb-4">Send instant direct telegram notifications to all active store owners on your platform.</p>
                <div class="space-y-4">
                    <textarea id="broadcast-msg" placeholder="Write your platform announcement or new feature update here..." rows="3" class="w-full bg-slate-950 border border-slate-800 rounded-xl p-4 text-white focus:outline-none focus:border-blue-500 text-sm" required></textarea>
                    <button type="button" onclick="sendBroadcast()" class="bg-blue-600 hover:bg-blue-500 text-white px-6 py-2.5 rounded-xl text-sm font-semibold transition shadow-lg shadow-blue-600/30">Broadcast Message Now</button>
                </div>
            </section>

            <section class="bg-slate-900 border border-slate-800 rounded-2xl p-6 shadow-xl">
                <h3 class="text-lg font-bold mb-4 flex items-center gap-2"><span>🎧</span> Customer Support & Helpdesk Tickets ({len(support_tickets)})</h3>
                <div class="overflow-x-auto">
                    <table class="w-full text-left border-collapse">
                        <tr class="bg-slate-950 text-slate-400 text-xs font-bold uppercase tracking-wider border-b border-slate-800">
                            <th class="p-4">User Telegram ID</th><th class="p-4">User Inquiry / Ticket</th><th class="p-4">Admin Reply</th><th class="p-4">Status</th><th class="p-4">Action</th>
                        </tr>
                        {tickets_html or '<tr><td colspan="5" class="p-8 text-center text-slate-500">No support tickets submitted yet.</td></tr>'}
                    </table>
                </div>
            </section>

            <section class="bg-slate-900 border border-slate-800 rounded-2xl p-6 shadow-xl">
                <h3 class="text-lg font-bold mb-4 flex items-center gap-2"><span>🤝</span> Nexa Partners / Affiliates Program ({len(partners_data)})</h3>
                <div class="overflow-x-auto">
                    <table class="w-full text-left border-collapse">
                        <tr class="bg-slate-950 text-slate-400 text-xs font-bold uppercase tracking-wider border-b border-slate-800">
                            <th class="p-4">Partner Name</th><th class="p-4">Telebirr Account</th><th class="p-4">Referral Link Code</th><th class="p-4">Total Subscriptions</th><th class="p-4">Commission Earned (1/4)</th>
                        </tr>
                        {partners_html or '<tr><td colspan="5" class="p-8 text-center text-slate-500">No registered partners yet.</td></tr>'}
                    </table>
                </div>
            </section>

            <section class="bg-slate-900 border border-slate-800 rounded-2xl p-6 shadow-xl">
                <h3 class="text-lg font-bold mb-4 flex items-center gap-2"><span>💳</span> Telebirr Payment Review & Mismatch Queue</h3>
                <div class="overflow-x-auto">
                    <table class="w-full text-left border-collapse">
                        <tr class="bg-slate-950 text-slate-400 text-xs font-bold uppercase tracking-wider border-b border-slate-800">
                            <th class="p-4">Customer</th><th class="p-4">Tier</th><th class="p-4">Amount Comparison</th><th class="p-4">Reference ID</th><th class="p-4">Screenshot</th><th class="p-4">Status</th><th class="p-4">Action</th>
                        </tr>
                        {reviews_html or '<tr><td colspan="7" class="p-8 text-center text-slate-500">No pending payment reviews.</td></tr>'}
                    </table>
                </div>
            </section>

            <section class="bg-slate-900 border border-slate-800 rounded-2xl p-6 shadow-xl">
                <h3 class="text-lg font-bold mb-4 flex items-center gap-2"><span>🤖</span> Connected Nexa Bot Owners & Stores ({len(stores_data)})</h3>
                <div class="overflow-x-auto">
                    <table class="w-full text-left border-collapse">
                        <tr class="bg-slate-950 text-slate-400 text-xs font-bold uppercase tracking-wider border-b border-slate-800">
                            <th class="p-4">Store Name</th><th class="p-4">Bot Token Snippet</th><th class="p-4">Tier & Theme</th><th class="p-4">Owner Telegram ID</th><th class="p-4">Subscription Status</th><th class="p-4">Action</th>
                        </tr>
                        {stores_html or '<tr><td colspan="6" class="p-8 text-center text-slate-500">No connected stores found.</td></tr>'}
                    </table>
                </div>
            </section>

            <section class="bg-slate-900 border border-slate-800 rounded-2xl p-6 shadow-xl">
                <h3 class="text-lg font-bold mb-4 flex items-center gap-2"><span>💬</span> Live Customer Questions & Leads ({len(leads_data)})</h3>
                <div class="overflow-x-auto">
                    <table class="w-full text-left border-collapse">
                        <tr class="bg-slate-950 text-slate-400 text-xs font-bold uppercase tracking-wider border-b border-slate-800">
                            <th class="p-4">Customer Name</th><th class="p-4">Phone Number</th><th class="p-4">One-by-One Conversation Log</th><th class="p-4">Telegram Chat ID</th>
                        </tr>
                        {leads_html or '<tr><td colspan="4" class="p-8 text-center text-slate-500">No customer questions recorded yet.</td></tr>'}
                    </table>
                </div>
            </section>
        </main>

        <!-- Support Ticket Modal -->
        <div id="supportModal" class="fixed inset-0 bg-black/80 flex items-center justify-center hidden z-50 p-4">
            <div class="bg-slate-900 border border-slate-800 p-6 rounded-2xl max-w-md w-full space-y-4">
                <h3 class="text-lg font-bold text-white flex items-center gap-2"><span>✉️</span> Reply to Customer Support Ticket</h3>
                <p id="supportModalSub" class="text-xs text-slate-400">Send direct response to user.</p>
                <form id="supportForm" onsubmit="submitSupportReply(event)" class="space-y-4">
                    <input type="hidden" id="supportTicketId">
                    <input type="hidden" id="supportUserId">
                    <div>
                        <label class="block text-xs font-semibold text-slate-300 mb-1">Your Reply Message:</label>
                        <textarea id="supportReplyText" rows="4" class="w-full bg-slate-950 border border-slate-700 rounded-xl p-3 text-white text-xs focus:outline-none focus:border-blue-500" placeholder="Type your support reply here..." required></textarea>
                    </div>
                    <div class="flex gap-3 pt-2">
                        <button type="button" onclick="closeSupportModal()" class="flex-1 bg-slate-800 hover:bg-slate-700 text-slate-300 py-2.5 rounded-xl text-xs font-semibold transition">Cancel</button>
                        <button type="submit" class="flex-1 bg-blue-600 hover:bg-blue-500 text-white py-2.5 rounded-xl text-xs font-semibold transition shadow-lg shadow-blue-600/30">Send Reply 🚀</button>
                    </div>
                </form>
            </div>
        </div>

        <!-- Sync Tier Modal -->
        <div id="syncModal" class="fixed inset-0 bg-black/80 flex items-center justify-center hidden z-50 p-4">
            <div class="bg-slate-900 border border-slate-800 p-6 rounded-2xl max-w-md w-full space-y-4">
                <h3 class="text-lg font-bold text-white flex items-center gap-2"><span>⚡</span> Sync Store Tier & Duration</h3>
                <p id="syncModalSub" class="text-xs text-slate-400">Configure custom tier level and duration for store owner.</p>
                <form id="syncForm" onsubmit="submitSyncTier(event)" class="space-y-4">
                    <input type="hidden" id="syncUserId">
                    <div>
                        <label class="block text-xs font-semibold text-slate-300 mb-1">Select Tier Level:</label>
                        <select id="syncTierNum" class="w-full bg-slate-950 border border-slate-700 rounded-xl px-4 py-2.5 text-white text-xs">
                            <option value="1">Tier 1 (Starter - 1,000 ETB/mo)</option>
                            <option value="2">Tier 2 (Business Pro - 2,500 ETB/mo)</option>
                            <option value="3">Tier 3 (Enterprise VIP - 5,000 ETB/mo)</option>
                            <option value="4">Tier 4 (AI Voice & Foreign Client Concierge - 7,000 ETB/mo)</option>
                        </select>
                    </div>
                    <div>
                        <label class="block text-xs font-semibold text-slate-300 mb-1">Duration (Months):</label>
                        <input type="number" id="syncMonths" value="1" min="1" max="36" class="w-full bg-slate-950 border border-slate-700 rounded-xl px-4 py-2.5 text-white text-xs" required />
                    </div>
                    <div class="flex gap-3 pt-2">
                        <button type="button" onclick="closeSyncModal()" class="flex-1 bg-slate-800 hover:bg-slate-700 text-slate-300 py-2.5 rounded-xl text-xs font-semibold transition">Cancel</button>
                        <button type="submit" class="flex-1 bg-blue-600 hover:bg-blue-500 text-white py-2.5 rounded-xl text-xs font-semibold transition shadow-lg shadow-blue-600/30">Save & Sync Level</button>
                    </div>
                </form>
            </div>
        </div>

        <script>
            const ADMIN_PWD = "{safe_js_pwd}";

            function openSupportModal(ticketId, userId) {{
                document.getElementById("supportTicketId").value = ticketId;
                document.getElementById("supportUserId").value = userId;
                document.getElementById("supportModalSub").innerText = "Replying to User Telegram ID: " + userId;
                document.getElementById("supportModal").classList.remove("hidden");
            }}

            function closeSupportModal() {{
                document.getElementById("supportModal").classList.add("hidden");
            }}

            async function submitSupportReply(e) {{
                e.preventDefault();
                const ticketId = document.getElementById("supportTicketId").value;
                const userId = document.getElementById("supportUserId").value;
                const replyText = document.getElementById("supportReplyText").value;

                try {{
                    const resp = await fetch("/admin/support-reply", {{
                        method: "POST",
                        headers: {{ "Content-Type": "application/json" }},
                        body: JSON.stringify({{ ticket_id: ticketId, user_id: userId, reply: replyText, pwd: ADMIN_PWD }})
                    }});
                    const data = await resp.json();
                    if (data.status === "success") {{
                        alert("Support reply sent successfully to customer!");
                        closeSupportModal();
                        window.location.reload();
                    }} else {{
                        alert("Error: " + (data.message || "Failed to send reply"));
                    }}
                }} catch (err) {{
                    alert("Network error: " + err);
                }}
            }}

            function openSyncModal(userId, storeName, currentTier) {{
                document.getElementById("syncUserId").value = userId;
                document.getElementById("syncTierNum").value = currentTier;
                document.getElementById("syncModalSub").innerText = "Store: " + storeName + " (Owner ID: " + userId + ")";
                document.getElementById("syncModal").classList.remove("hidden");
            }}

            function closeSyncModal() {{
                document.getElementById("syncModal").classList.add("hidden");
            }}

            async function submitSyncTier(e) {{
                e.preventDefault();
                const userId = document.getElementById("syncUserId").value;
                const tier = parseInt(document.getElementById("syncTierNum").value);
                const months = parseInt(document.getElementById("syncMonths").value);

                try {{
                    const resp = await fetch("/admin/sync-tier", {{
                        method: "POST",
                        headers: {{ "Content-Type": "application/json" }},
                        body: JSON.stringify({{ user_id: userId, plan_tier: tier, months: months, pwd: ADMIN_PWD }})
                    }});
                    const data = await resp.json();
                    if (data.status === "success") {{
                        alert("Successfully synced tier to Tier " + tier + " for " + months + " month(s)! Notification sent to owner.");
                        closeSyncModal();
                        window.location.reload();
                    }} else {{
                        alert("Error: " + (data.message || "Failed to sync"));
                    }}
                }} catch (err) {{
                    alert("Network error: " + err);
                }}
            }}

            async function sendBroadcast() {{
                const msg = document.getElementById("broadcast-msg").value;
                if (!msg) {{
                    alert("Please write a message first.");
                    return;
                }}
                try {{
                    const resp = await fetch("/admin/broadcast", {{
                        method: "POST",
                        headers: {{ "Content-Type": "application/json" }},
                        body: JSON.stringify({{ message: msg, pwd: ADMIN_PWD }})
                    }});
                    const data = await resp.json();
                    if (data.status === "success") {{
                        alert("Broadcast successfully sent to " + data.sent + " store owners!");
                        document.getElementById("broadcast-msg").value = "";
                    }} else {{
                        alert("Error: " + (data.message || "Failed to broadcast"));
                    }}
                }} catch (e) {{
                    alert("Network error sending broadcast: " + e);
                }}
            }}

            async function registerBiometrics() {{
                try {{
                    if (!window.PublicKeyCredential) {{
                        alert("Biometrics not supported on this device.");
                        return;
                    }}
                    const newCredential = await navigator.credentials.create({{
                        publicKey: {{
                            challenge: new Uint8Array([8,22,50,90,12,33,44,11]),
                            rp: {{ name: "Nexa AI Elite Admin" }},
                            user: {{
                                id: new Uint8Array([1, 2, 3, 4]),
                                name: "admin@nexa.ai",
                                displayName: "Elite Admin"
                            }},
                            pubKeyCredParams: [ {{ alg: -7, type: "public-key" }} ],
                            timeout: 60000,
                            attestation: "direct"
                        }}
                    }});
                    if (newCredential) {{
                        localStorage.setItem("nexa_bio_unlocked", "true");
                        alert("Biometric passkey registered successfully on this browser!");
                    }}
                }} catch (e) {{
                    alert("Biometric registration failed or canceled.");
                }}
            }}
        </script>
    </body>
    </html>
    """


@app.get("/admin/receipt/{file_id}")
async def view_telegram_receipt(file_id: str, pwd: str = "", x_admin_password: str | None = Header(None)):
    if not verify_admin_pwd(pwd, x_admin_password):
        raise HTTPException(status_code=403, detail="Unauthorized")
    if not http_client or not TELEGRAM_BOT_TOKEN:
        raise HTTPException(status_code=503, detail="Telegram client unavailable")
    file_resp = await http_client.get(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getFile?file_id={file_id}")
    file_path = file_resp.json().get("result", {}).get("file_path")
    if not file_path:
        raise HTTPException(status_code=404, detail="Receipt not found")
    return RedirectResponse(f"https://api.telegram.org/file/bot{TELEGRAM_BOT_TOKEN}/{file_path}")


class ReviewActionJSONModel(BaseModel):
    review_id: int
    user_id: str | int
    plan_tier: int = 1
    decision: str
    pwd: str = ""


@app.post("/admin/review-action-json")
async def admin_payment_action_json(data: ReviewActionJSONModel, x_admin_password: str | None = Header(None)):
    """JSON API endpoint for approving/rejecting payment reviews directly from Netlify HTML Admin Dashboard."""
    if not verify_admin_pwd(data.pwd, x_admin_password):
        return {"status": "error", "message": "Unauthorized password"}
    if not supabase:
        return {"status": "error", "message": "Supabase not connected"}

    user_id = str(data.user_id)
    plan_tier = int(data.plan_tier or 1)
    review_id = int(data.review_id)

    try:
        if data.decision == "approve":
            credits = TIER_CONFIG.get(plan_tier, TIER_CONFIG[1])["credits"]
            tier_price = float(TIER_CONFIG.get(plan_tier, TIER_CONFIG[1])["price"])
            expires_at = datetime.now(timezone.utc) + timedelta(days=30)
            await asyncio.gather(
                asyncio.to_thread(lambda: supabase.table("subscriptions").upsert({
                    "user_id": user_id,
                    "is_pro": True,
                    "plan_tier": plan_tier,
                    "credits_remaining": credits,
                    "trial_expires": expires_at.isoformat(),
                }).execute()),
                asyncio.to_thread(lambda: supabase.table("stores").update({"plan_tier": plan_tier}).eq("owner_telegram_id", user_id).execute()),
                asyncio.to_thread(lambda: supabase.table("manual_review_queue").update({"status": "approved"}).eq("id", review_id).execute()),
            )
            await record_affiliate_commission_and_revenue(
                user_id=user_id,
                amount_etb=tier_price,
                plan_tier=plan_tier,
                order_id=f"MANUAL-{review_id}",
                channel="MANUAL_APPROVED",
                reference_id=f"REV-{review_id}",
            )
            if http_client and TELEGRAM_BOT_TOKEN:
                tier4_msg = ""
                if plan_tier >= 4:
                    st_phone = ""
                    st_tok = ""
                    try:
                        st_q = await asyncio.to_thread(
                            lambda: supabase.table("stores").select("business_phone, owner_phone, bot_token").eq("owner_telegram_id", user_id).limit(1).execute()
                        )
                        if st_q.data:
                            st_phone = st_q.data[0].get("business_phone") or st_q.data[0].get("owner_phone") or ""
                            st_tok = st_q.data[0].get("bot_token") or ""
                    except Exception:
                        pass
                    exclusive_url = build_merchant_exclusive_call_url(phone=st_phone, bot_token=st_tok)
                    tier4_msg = f"\n\n🔗 **የእርስዎ ብቻ የ Tier 4 Call Link:**\n`{exclusive_url}`"
                await http_client.post(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage", json={
                    "chat_id": int(user_id),
                    "text": f"🎉 ክፍያዎ ተረጋግጧል! አሁን ወደ Tier {plan_tier} ሙሉ በሙሉ አድገዋል።{tier4_msg}",
                    "parse_mode": "Markdown",
                })
        else:
            await asyncio.to_thread(lambda: supabase.table("manual_review_queue").update({"status": "rejected"}).eq("id", review_id).execute())
            if http_client and TELEGRAM_BOT_TOKEN:
                await http_client.post(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage", json={
                    "chat_id": int(user_id),
                    "text": "⚠️ የላኩት የክፍያ ደረሰኝ ትክክለኛ ሆኖ አልተገኘም። እባክዎ ትክክለኛውን ደረሰኝ በድጋሚ ይላኩ።",
                })
        return {"status": "success", "decision": data.decision}
    except Exception as e:
        logger.error(f"JSON review action error: {e}")
        return {"status": "error", "message": str(e)}


@app.post("/admin/action")
async def admin_payment_action(
    pwd: str = Form(...),
    review_id: int = Form(...),
    user_id: str = Form(...),
    plan_tier: int = Form(1),
    decision: str = Form(...),
):
    if not verify_admin_pwd(pwd):
        raise HTTPException(status_code=403, detail="Unauthorized")

    if supabase:
        if decision == "approve":
            credits = TIER_CONFIG.get(plan_tier, TIER_CONFIG[1])["credits"]
            tier_price = float(TIER_CONFIG.get(plan_tier, TIER_CONFIG[1])["price"])
            expires_at = datetime.now(timezone.utc) + timedelta(days=30)
            await asyncio.gather(
                asyncio.to_thread(lambda: supabase.table("subscriptions").upsert({
                    "user_id": user_id,
                    "is_pro": True,
                    "plan_tier": plan_tier,
                    "credits_remaining": credits,
                    "trial_expires": expires_at.isoformat(),
                }).execute()),
                asyncio.to_thread(lambda: supabase.table("stores").update({"plan_tier": plan_tier}).eq("owner_telegram_id", user_id).execute()),
                asyncio.to_thread(lambda: supabase.table("manual_review_queue").update({"status": "approved"}).eq("id", review_id).execute()),
            )
            await record_affiliate_commission_and_revenue(
                user_id=str(user_id),
                amount_etb=tier_price,
                plan_tier=plan_tier,
                order_id=f"MANUAL-{review_id}",
                channel="MANUAL_APPROVED",
                reference_id=f"REV-{review_id}",
            )
            if http_client and TELEGRAM_BOT_TOKEN:
                tier4_msg = ""
                if plan_tier >= 4:
                    st_phone = ""
                    st_tok = ""
                    try:
                        st_q = await asyncio.to_thread(
                            lambda: supabase.table("stores").select("business_phone, owner_phone, bot_token").eq("owner_telegram_id", str(user_id)).limit(1).execute()
                        )
                        if st_q.data:
                            st_phone = st_q.data[0].get("business_phone") or st_q.data[0].get("owner_phone") or ""
                            st_tok = st_q.data[0].get("bot_token") or ""
                    except Exception:
                        pass
                    exclusive_url = build_merchant_exclusive_call_url(phone=st_phone, bot_token=st_tok)
                    tier4_msg = f"\n\n🔗 **የእርስዎ ብቻ የ Tier 4 Call Link:**\n`{exclusive_url}`"
                await http_client.post(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage", json={
                    "chat_id": int(user_id),
                    "text": f"🎉 ክፍያዎ ተረጋግጧል! አሁን ወደ Tier {plan_tier} ሙሉ በሙሉ አድገዋል።{tier4_msg}",
                    "parse_mode": "Markdown",
                })
        else:
            await asyncio.to_thread(lambda: supabase.table("manual_review_queue").update({"status": "rejected"}).eq("id", review_id).execute())
            if http_client and TELEGRAM_BOT_TOKEN:
                await http_client.post(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage", json={
                    "chat_id": int(user_id),
                    "text": "⚠️ የላኩት የክፍያ ደረሰኝ ትክክለኛ ሆኖ አልተገኘም። እባክዎ ትክክለኛውን ደረሰኝ በድጋሚ ይላኩ።",
                })

    return RedirectResponse(url=f"/admin?pwd={pwd}", status_code=303)


# -------------------------------------------------------------------
# Centralized Revenue & Affiliate 25% / 75% Split Recorder
# -------------------------------------------------------------------
async def record_affiliate_commission_and_revenue(
    user_id: str,
    amount_etb: float,
    plan_tier: int,
    order_id: str,
    channel: str,
    reference_id: str,
    bot_instance=None,
):
    if not supabase:
        return

    try:
        await asyncio.to_thread(lambda: supabase.table("paid_subscriptions").insert({
            "user_id": str(user_id),
            "order_id": order_id,
            "amount_etb": float(amount_etb),
            "channel": channel,
            "reference_id": reference_id,
        }).execute())

        ref_res = await asyncio.to_thread(
            lambda: supabase.table("referrals").select("*").eq("referred_user_id", str(user_id)).execute()
        )
        if ref_res.data:
            ref_row = ref_res.data[0]
            partner_id = str(ref_row["partner_id"])
            commission = round(float(amount_etb) * 0.25, 2)
            owner_net = round(float(amount_etb) - commission, 2)

            prev_paid = float(ref_row.get("amount_paid") or 0)
            prev_comm = float(ref_row.get("commission_amount") or 0)
            prev_net = float(ref_row.get("owner_net_amount") or 0)

            await asyncio.to_thread(
                lambda: supabase.table("referrals").update({
                    "plan_tier": plan_tier,
                    "amount_paid": prev_paid + float(amount_etb),
                    "commission_amount": prev_comm + commission,
                    "owner_net_amount": prev_net + owner_net,
                    "payout_status": "pending",
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }).eq("referred_user_id", str(user_id)).execute()
            )

            p_info = await asyncio.to_thread(
                lambda: supabase.table("partners").select("total_earned, total_referrals").eq("partner_id", partner_id).execute()
            )
            if p_info.data:
                current_earned = float(p_info.data[0].get("total_earned") or 0)
                current_refs = int(p_info.data[0].get("total_referrals") or 0)
                is_first_payment = prev_paid == 0
                await asyncio.to_thread(
                    lambda: supabase.table("partners").update({
                        "total_earned": current_earned + commission,
                        "total_referrals": current_refs + (1 if is_first_payment else 0),
                    }).eq("partner_id", partner_id).execute()
                )

            notify_text = (
                f"🎉 **አዲስ የኮሚሽን ገቢ ተመዝግቧል! (Affiliate Commission)**\n\n"
                f"• የተመዘገበው ደረጃ: **Tier {plan_tier}**\n"
                f"• የተከፈለው ጠቅላላ መጠን: **{amount_etb:,.2f} ብር**\n"
                f"• የእርስዎ 1/4 (25%) ኮሚሽን ድርሻ: **{commission:,.2f} ብር**\n"
                f"• ሁኔታ: በአስተዳዳሪው በኩል ወደ ቴሌብር ቁጥርዎ ለመላክ ተመዝግቧል!"
            )
            if bot_instance:
                await bot_instance.send_message(chat_id=int(partner_id), text=notify_text, parse_mode="Markdown")
            elif http_client and TELEGRAM_BOT_TOKEN:
                await http_client.post(
                    f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                    json={"chat_id": int(partner_id), "text": notify_text, "parse_mode": "Markdown"},
                )
    except Exception as e:
        logger.error(f"Affiliate revenue split calculation error: {e}")


# -------------------------------------------------------------------
# Dynamic Payout Load Balancer
# -------------------------------------------------------------------
async def select_optimal_payout_destination(amount_etb: int, partner_id: str | None = None) -> tuple[str, str, int, str]:
    if partner_id and supabase:
        try:
            p_res = await asyncio.to_thread(
                lambda: supabase.table("partners").select("*").eq("partner_id", partner_id).execute()
            )
            if p_res.data:
                partner = p_res.data[0]
                partner_phone = partner.get("telebirr_number")
                if partner_phone:
                    commission_amount = int(amount_etb * 0.25)
                    return (f"Partner Telebirr ({partner.get('partner_name', 'Affiliate')})", partner_phone, commission_amount, "PARTNER_TELEBIRR")
        except Exception as e:
            logger.error(f"Partner payout routing error: {e}")

    now = datetime.now(timezone.utc)
    twenty_four_hours_ago = now - timedelta(hours=24)

    telebirr_24h_total = 0.0
    if supabase:
        try:
            rev_res = await asyncio.to_thread(
                lambda: supabase.table("paid_subscriptions").select("amount_etb, channel, created_at").execute()
            )
            if rev_res.data:
                for tx in rev_res.data:
                    if tx.get("channel") == "TELEBIRR" and tx.get("created_at"):
                        tx_date = parse_dt(tx["created_at"])
                        if tx_date >= twenty_four_hours_ago:
                            telebirr_24h_total += float(tx["amount_etb"])
        except Exception as e:
            logger.error(f"Telebirr 24h cap check error: {e}")

    safe_telebirr_cap = 20000.0

    if telebirr_24h_total + amount_etb <= safe_telebirr_cap:
        return ("Telebirr Secure Gateway", TELEBIRR_ACCOUNT_MASKED, amount_etb, "TELEBIRR")
    else:
        return ("Awash Bank Secure Corporate Account", AWASH_ACCOUNT_MASKED, amount_etb, "AWASH")


# -------------------------------------------------------------------
# Telegram Master Bot Handlers & Nexa Elite Business Advisor Chat
# -------------------------------------------------------------------
async def business_advice_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Starts an open, continuous chat session with Nexa Elite Business Advisor."""
    context.user_data["advice_step"] = "mentoring_active"
    context.user_data.setdefault("advice_history", [])
    context.user_data.setdefault("advice_business_type", "ሁሉም የንግድ ዘርፎች (General & All Sectors)")

    recent_announcements = ""
    if supabase:
        try:
            t_res = await asyncio.to_thread(
                lambda: supabase.table("support_tickets").select("message, created_at").order("created_at", desc=True).limit(2).execute()
            )
            if t_res.data:
                recent_announcements = "\n".join([f"• {str(item.get('message', ''))[:90]}" for item in t_res.data])
        except Exception:
            pass

    announcement_block = (
        f"\n📢 **ወቅታዊ ማሳሰቢያ እና የመድረክ ዜና:**\n{recent_announcements}\n"
        if recent_announcements
        else "\n📢 **ወቅታዊ ማሳሰቢያ:** ሕጋዊ ንግድን፣ የንግድ ፈቃድ/ግብር ስርዓትን እና የዲጂታል ሽያጭ (Telebirr & AI Automation) ዕድሎችን በማቀናጀት ንግድዎን እንዲያሳድጉ እናግዝዎታለን።\n"
    )

    intro_text = (
        "⚡ **ኔክሳ ኤላይት — የንግድ እና የስትራቴጂ ቻት አማካሪ (Nexa Elite Business Advisor)**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "ሰላም! የቻት አማካሪዎ ነኝ — ስለ **ማንኛውም የንግድ ዘርፍ** (ሱቅ፣ ኦንላይን ሽያጭ፣ ሪል እስቴት፣ ካፌ፣ አገልግሎት፣ አስመጪ/ላኪ፣ ቴክኖሎጂ ወይም አዲስ ጀማሪ ሐሳብ) "
        "በቀጥታ እያወራን መፍትሔ እንሰጣለን።\n\n"
        "💬 **አሁን በቀጥታ ማውራት ጀምረናል!** ዘርፍ ሳይጠበቅ ወይም ካስፈለገዎ ከታች ዘርፍ በመምረጥ ጥያቄዎን በጽሑፍ ወይም በድምጽ (Voice Note) ይጻፉልኝ — "
        "ስለ ደንበኛ ማፍራት፣ ዋጋ አወሳሰን፣ ካፒታል አጠቃቀም፣ ሕጋዊ ንግድ (ፈቃድ፣ ግብር፣ ደረሰኝ) ወይም ስለ አዳዲስ የንግድ ዕድሎች በተከታታይ እንወያያለን።"
        f"{announcement_block}\n"
        "👇 **ጥያቄዎን በቀጥታ ይጻፉልኝ ወይም ልዩ ትኩረት ለማድረግ ዘርፍ ይምረጡ:**"
    )

    keyboard = [
        [InlineKeyboardButton("🛍️ ችርቻሮ / ሱቅ / ኢ-ኮሜርስ", callback_data="adv_type_retail"),
         InlineKeyboardButton("🏡 ሪል እስቴት / ኮንስትራክሽን", callback_data="adv_type_realestate")],
        [InlineKeyboardButton("🍽️ ካፌ / ሬስቶራንት / ሆቴል", callback_data="adv_type_hospitality"),
         InlineKeyboardButton("💼 አገልግሎት / ኤጀንሲ / ቴክ", callback_data="adv_type_services")],
        [InlineKeyboardButton("⚖️ የንግድ ሕጋዊነት (ፈቃድ/ግብር)", callback_data="adv_type_legal"),
         InlineKeyboardButton("💡 ሐሳብ እና ካፒታል አጠቃቀም", callback_data="adv_type_investor")],
        [InlineKeyboardButton("🧹 አዲስ ቻት ጀምር (Reset Chat)", callback_data="reset_advice_chat"),
         InlineKeyboardButton("🔙 ወደ ዋና ገጽ", callback_data="start_menu")],
    ]

    if update.callback_query:
        try:
            await update.callback_query.message.edit_text(intro_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
        except Exception:
            await update.callback_query.message.reply_text(intro_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
    else:
        await update.effective_message.reply_text(intro_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")


async def ask_business_situation(update: Update, context: ContextTypes.DEFAULT_TYPE, business_type_label: str):
    """Focuses the active chat session on a chosen sector while keeping continuous multi-turn chat open."""
    context.user_data["advice_business_type"] = business_type_label
    context.user_data["advice_step"] = "mentoring_active"
    context.user_data.setdefault("advice_history", [])

    prompt_text = (
        f"🔥 **አሪፍ ነው! በ {business_type_label} ቻት ላይ ነን።**\n\n"
        "ጥያቄዎን ወይም ያሉበትን ሁኔታ በቀጥታ ይጻፉልኝ — "
        "ገበያ ለማግኘት፣ ሽያጭ ለመጨመር፣ ሕጋዊ የንግድ አሰራርን ለማስተካከል ወይም ካፒታልን በብልሃት ለመጠቀም በቻት እየተመላለስን እንረዳዳለን።\n\n"
        "💬 *አሁን ጥያቄዎን ይጻፉ ወይም የድምጽ መልዕክት (Voice Note) ይላኩ...*"
    )

    keyboard = [
        [InlineKeyboardButton("🔙 ዘርፍ ቀይር", callback_data="business_advice_menu"),
         InlineKeyboardButton("🔙 ወደ ዋና ገጽ", callback_data="start_menu")],
    ]
    if update.callback_query:
        try:
            await update.callback_query.message.edit_text(prompt_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
        except Exception:
            await update.callback_query.message.reply_text(prompt_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
    else:
        await update.effective_message.reply_text(prompt_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")


async def generate_professor_economic_advice(update: Update, context: ContextTypes.DEFAULT_TYPE, user_situation: str):
    """Multi-turn conversational business advisor chat aware of all sectors, legal compliance, and announcements."""
    user_id = str(update.effective_user.id)
    business_type = context.user_data.get("advice_business_type", "ሁሉም የንግድ ዘርፎች (All Businesses)")
    advice_history = list(context.user_data.get("advice_history", []))

    await update.effective_message.reply_chat_action("typing")

    existing_store_info = ""
    announcements_context = ""
    if supabase:
        try:
            s_res, ann_res = await asyncio.gather(
                asyncio.to_thread(
                    lambda: supabase.table("stores").select("store_name, plan_tier, inventory_data").eq("owner_telegram_id", user_id).execute()
                ),
                asyncio.to_thread(
                    lambda: supabase.table("support_tickets").select("message, status").order("created_at", desc=True).limit(3).execute()
                ),
            )
            if s_res.data:
                s = s_res.data[0]
                existing_store_info = (
                    f"Existing Nexa Store: {s.get('store_name', 'Store')} "
                    f"(Tier {s.get('plan_tier', 1)})\n"
                    f"Catalog Snippet: {str(s.get('inventory_data') or '')[:400]}"
                )
            if ann_res.data:
                ann_lines = [f"- {str(item.get('message', '')).strip()}" for item in ann_res.data if item.get("message")]
                if ann_lines:
                    announcements_context = "\n".join(ann_lines)
        except Exception as e:
            logger.error(f"Advisor context fetch error: {e}")

    advisor_prompt = f"""
    You are 'Nexa Elite Business Advisor' (ኔክሳ የንግድ ስትራቴጂ አማካሪ) — an executive, insightful, warm, and highly persuasive Ethiopian business advisor having a natural, continuous conversation with a business owner or entrepreneur. You master every business sector in Ethiopia (Addis Ababa & regional markets, ETB pricing, Telebirr, retail, real estate, hospitality, import/export, services, and digital automation), legal compliance, and practical growth strategy.

    CRITICAL AMHARIC & PERSUASION STANDARDS:
    - Write strictly in refined, fluent, natural, grammatically flawless, and spelling-accurate Ethiopian Amharic (በጣም የተስተካከለ፣ ተፈጥሯዊ፣ ሰዋሰዋዊ ትክክለኛነት ያለው እና የፊደል ስህተት የሌለበት ሙያዊ አማርኛ).
    - NEVER use awkward machine-translated phrases (such as "የነግድ ማስተዳደርአ"), broken grammar, or random English filler words.
    - NEVER expose your rhetorical techniques or announce what you are doing (NEVER say things like "hook እያደረግኩ ነው", "subliminal እየተጠቀምኩ ነው", or "እንደ AI አማካሪ..."). Speak directly with authentic authority, warmth, and executive presence.
    - Use subtle, high-trust business psychology naturally: highlight the real cost of missed customers, the quiet advantage of speed and 24/7 availability, and clear, achievable next steps that build momentum and confidence.
    - Keep the conversation genuinely interactive: build directly on what the user said previously, give concrete actionable advice tailored to their exact situation, address licensing/tax/receipt professionalism smoothly where relevant, and end with a natural, thought-provoking question that moves their business decision forward.
    - Mention Nexa capabilities (`/register` for a 24/7 automated sales bot, `/partner` for the 25% referral commission) only when genuinely helpful and seamless.

    Selected Focus Area: {business_type}
    {existing_store_info}
    """

    advice_reply = (
        "⚡ **ኔክሳ የንግድ ቻት አማካሪ**\n\n"
        "ይቅርታ፣ አሁን ምላሽ ማዘጋጀት አልተቻለም። ጥያቄዎን በድጋሚ ይጻፉልኝ — በቻታችን እንቀጥላለን!"
    )
    if _has_any_llm_key():
        try:
            advice_reply = await generate_ai_text(
                prompt=user_situation,
                system_instruction=advisor_prompt,
                history_messages=advice_history[-10:],
                temperature=0.7,
                max_output_tokens=900,
            )
        except Exception as e:
            logger.error(f"Nexa Elite Advisor AI generation error: {e}")
            advice_reply = f"⚠️ የAI ምላሽ ስህተት አጋጥሟል: {str(e)}"

    advice_history.append({"role": "user", "content": user_situation})
    advice_history.append({"role": "assistant", "content": advice_reply})
    context.user_data["advice_history"] = advice_history[-12:]
    context.user_data["advice_step"] = "mentoring_active"

    keyboard = [
        [InlineKeyboardButton("🤖 የ AI ሻጭ ቦት ፍጠር (/register)", callback_data="start_register"),
         InlineKeyboardButton("🤝 25% ኮሚሽን (/partner)", callback_data="partner_menu")],
        [InlineKeyboardButton("🧹 አዲስ ቻት ጀምር", callback_data="reset_advice_chat"),
         InlineKeyboardButton("📊 ዋና ገጽ ይመለሱ", callback_data="start_menu")],
    ]
    await update.effective_message.reply_text(advice_reply, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("advice_step", None)
    context.user_data.pop("advice_history", None)
    context.user_data.pop("support_ticket_step", None)
    context.user_data.pop("partner_setup_step", None)
    context.user_data.pop("payment_step", None)

    user = update.effective_user
    user_id = user.id
    await log_visitor(user_id)

    args = context.args
    if args and args[0].startswith("ref_"):
        partner_id = args[0].replace("ref_", "")
        referred_username = f"@{user.username}" if user.username else "No Username"
        referred_full_name = f"{user.first_name or ''} {user.last_name or ''}".strip() or f"User {user_id}"
        if supabase and partner_id != str(user_id):
            try:
                await asyncio.to_thread(
                    lambda: supabase.table("referrals").upsert({
                        "referred_user_id": str(user_id),
                        "referred_username": referred_username,
                        "referred_full_name": referred_full_name,
                        "partner_id": partner_id,
                        "created_at": datetime.now(timezone.utc).isoformat(),
                    }, on_conflict="referred_user_id").execute()
                )
            except Exception as e:
                logger.error(f"Referral record error: {e}")

    sub_data = await get_or_create_user_subscription(user_id)
    has_access = await verify_active_access(user_id)
    trial_exp = parse_dt(sub_data["trial_expires"])
    now = datetime.now(timezone.utc)
    remaining_days = max(0, (trial_exp - now).days)

    store_tier_name = "Starter"
    if supabase:
        try:
            store_res = await asyncio.to_thread(
                lambda: supabase.table("stores").select("plan_tier").eq("owner_telegram_id", str(user_id)).execute()
            )
            if store_res.data:
                tier_num = store_res.data[0].get("plan_tier", 1)
                store_tier_name = TIER_CONFIG.get(tier_num, TIER_CONFIG[1])["name"]
        except Exception as e:
            logger.error(f"Store tier check error: {e}")

    if sub_data["is_pro"] and has_access:
        status_text = f"⭐ ንቁ አባልነት (VIP Enterprise — {store_tier_name}) — የንግድ አውቶሜሽን ስርዓትዎ በሥራ ላይ አለ።"
    elif has_access:
        status_text = (
            f"📋 የሙከራ ጊዜ በሥራ ላይ አለ (3 ቀናት)\n"
            f"• የቀረው ጊዜ: {remaining_days} ቀናት\n"
            f"• የሚያበቃበት ጊዜ: {trial_exp.strftime('%Y-%m-%d %H:%M UTC')}\n"
            f"• የቀሩ የAI አጠቃቀም ገደቦች: {sub_data['credits_remaining']}"
        )
    else:
        status_text = "⚠️ የሙከራ ጊዜዎ አልቋል — አገልግሎቱ እንዳይቋረጥ አባልነትዎን ያሻሽሉ።"

    welcome_text = (
        f"🌟 **NEXA AI COMMERCE PLATFORM** 🤖\n"
        f"🇪🇹 እንኳን ደህና መጡ፣ {user.first_name}! ንግድዎን በዘመናዊ ቴክኖሎጂ የሚያሳድጉበት፣ ደንበኞችዎን በፍጥነት የሚያስተናግዱበት እና ሽያጭዎን በ24/7 የሚያሳልጡበት ሙያዊ የንግድ መድረክ ነው።\n\n"
        f"📊 **የመለያዎ ወቅታዊ ሁኔታ፦**\n{status_text}\n\n"
        "🎯 **ፈጣን መመሪያ፦**\n"
        "1️⃣ /advice — የንግድ እና የስትራቴጂ ቻት አማካሪ\n"
        "2️⃣ /register — አዲስ የ AI የንግድ ቦት ይፍጠሩ\n"
        "3️⃣ /partner — የ Nexa አጋር በመሆን 25% ኮሚሽን ያግኙ\n"
        "4️⃣ /mybots — ቦቶችዎን ያስተዳድሩ\n"
        "5️⃣ /leads — የደንበኞችዎን መረጃ፣ ስልክ እና ሰዓት ይመልከቱ\n"
        "6️⃣ /summary — የገቢ እና የጎብኚዎች ማጠቃለያ\n"
        "7️⃣ /setphone — የንግድ ስልክ ቁጥርዎን ያስገቡ ወይም ይቀይሩ\n"
        "8️⃣ /support — የደንበኞች ድጋፍ\n"
        "9️⃣ /pay — አባልነትዎን ያሻሽሉ"
    )

    keyboard = [
        [InlineKeyboardButton("⚡ የንግድ ቻት አማካሪ — አሁኑኑ ያውሩ (/advice)", callback_data="business_advice_menu")],
        [InlineKeyboardButton("💎 አዲስ የ AI ቦት ፍጠር (/register)", callback_data="start_register")],
        [InlineKeyboardButton("🚀 አባልነት ያሻሽሉ (ክፍያ ይፈጽሙ)", callback_data="buy_pro")],
        [InlineKeyboardButton("🤝 Nexa Partnership (25% ኮሚሽን ፕሮግራም)", callback_data="partner_menu")],
        [InlineKeyboardButton("🤖 ቦቶቼን አስተዳድር (/mybots)", callback_data="view_my_bots")],
        [InlineKeyboardButton("📋 የደንበኞች Leads (/leads)", callback_data="view_leads")],
        [InlineKeyboardButton("📊 የገቢ ማጠቃለያ (/summary)", callback_data="view_summary")],
        [InlineKeyboardButton("📞 ስልክ ቁጥር ማስተካከያ (/setphone)", callback_data="change_partner_phone"),
         InlineKeyboardButton("🎧 ድጋፍ / Support", callback_data="support_menu")],
    ]
    await update.effective_message.reply_text(welcome_text, reply_markup=InlineKeyboardMarkup(keyboard))


async def support_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("advice_step", None)
    text = (
        f"🎧 **የ Nexa AI የደንበኞች ድጋፍ ማዕከል (Customer Support Helpdesk)**\n\n"
        f"ማንኛውም ጥያቄ፣ የቴክኒክ እገዛ ወይም የክፍያ ማስተካከያ ከፈለጉ እባክዎ ጥያቄዎን ወይም ችግርዎን ከታች ይጻፉ። "
        f"የእኛ የድጋፍ ቡድን እና AI ረዳት ወዲያውኑ ምላሽ ይሰጡዎታል!"
    )
    context.user_data["support_ticket_step"] = "awaiting_ticket_message"

    keyboard = [[InlineKeyboardButton("📊 ዋና ገጽ ይመለሱ", callback_data="start_menu")]]

    if update.callback_query:
        await update.callback_query.message.edit_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
    else:
        await update.effective_message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")


async def partner_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("advice_step", None)
    user_id = str(update.effective_user.id)
    partner = None
    if supabase:
        try:
            res = await asyncio.to_thread(
                lambda: supabase.table("partners").select("*").eq("partner_id", user_id).execute()
            )
            if res.data:
                partner = res.data[0]
        except Exception as e:
            logger.error(f"Partner fetch error: {e}")

    bot_username = context.bot.username or "nexa_bot"
    ref_link = f"https://t.me/{bot_username}?start=ref_{user_id}"

    if partner:
        p_name = partner.get("partner_name", "Partner")
        p_phone = partner.get("telebirr_number", "Not set")
        earned = partner.get("total_earned", 0)
        referrals = partner.get("total_referrals", 0)

        text = (
            f"🤝 **የ Nexa Partnership (Affiliate Program) ዳሽቦርድ**\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"👤 ስም: {p_name}\n"
            f"📞 የቴሌብር ቁጥርዎ: `{p_phone}`\n"
            f"👥 ያመጡዋቸው አባላት: {referrals} ሰዎች\n"
            f"💰 ያገኙት ጠቅላላ ኮሚሽን (1/4): **{earned:,.2f} ብር**\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"🔗 **የእርስዎ ልዩ የማስታወቂያ ሊንክ (ለመቅዳት በሊንኩ ላይ ይጫኑ):**\n"
            f"`{ref_link}`\n\n"
            f"💡 ማሳሰቢያ፡ ማንኛውም ደንበኛ በዚህ ሊንክ ገብቶ Nexa አባልነት ሲገዛ፣ ከክፍያው **1/4 (25%)** ኮሚሽን በአስተማማኝ ሁኔታ ይመዘገብልዎታል።"
        )
        copy_alert_key = f"copy_url_alert_{abs(hash(ref_link)) % 100000000}"
        keyboard = [
            [InlineKeyboardButton("📋 ሊንኩን ለመቅዳት ይጫኑ (Copy Link)", callback_data=copy_alert_key)],
            [InlineKeyboardButton("✏️ የቴሌብር ቁጥር መቀየሪያ", callback_data="change_partner_phone")],
            [InlineKeyboardButton("📊 ዋና ገጽ ይመለሱ", callback_data="start_menu")],
        ]
        if update.callback_query:
            await update.callback_query.message.edit_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
        else:
            await update.effective_message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
    else:
        text = (
            f"🤝 **ወደ Nexa Partnership (Affiliate) ፕሮግራም እንኳን ደህና መጡ!**\n\n"
            f"Nexa AIን ለሌሎች ሰዎች በማስተዋወቅ ከሚገቡት ክፍያዎች **1/4 (25%) ኮሚሽን** በቋሚነት ማግኘት ይችላሉ።\n\n"
            f"ለመጀመር እባክዎ ክፍያ የሚቀበሉበትን **ትክክለኛ የቴሌብር ስልክ ቁጥርዎን (Telebirr Phone Number)** ከታች ይጻፉ (ለምሳሌ: 09... ወይም 07...):"
        )
        context.user_data["partner_setup_step"] = "awaiting_telebirr"
        if update.callback_query:
            await update.callback_query.message.edit_text(text, parse_mode="Markdown")
        else:
            await update.effective_message.reply_text(text, parse_mode="Markdown")


async def my_bots_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    owner_id = str(update.effective_user.id)
    if not supabase:
        await update.effective_message.reply_text("የዳታቤዝ ግንኙነት የለም።")
        return

    try:
        res = await asyncio.to_thread(
            lambda: supabase.table("stores").select("id, store_name, bot_token, ui_theme, plan_tier, business_phone, owner_phone, voice_ai_active").eq("owner_telegram_id", owner_id).execute()
        )
        if not res.data:
            await update.effective_message.reply_text("⚠️ እስካሁን የተፈጠረ ንቁ ቦት የለዎትም። የመጀመሪያውን የ AI ቦት ለመፍጠር /register ይጠቀሙ!")
            return

        bots_list_text = "🤖 የእርስዎ የ AI ቦቶች ዳሽቦርድ\n━━━━━━━━━━━━━━━━━━━━━━\n\n"
        exclusive_buttons = []
        for _, store in enumerate(res.data, 1):
            token_val = store.get("bot_token", "")
            masked_token = token_val[:8] + "..." + token_val[-4:] if len(token_val) > 12 else "***"
            tier_num = store.get("plan_tier", 1)
            tier_name = TIER_CONFIG.get(tier_num, TIER_CONFIG[1])["name"]
            bus_phone = store.get("business_phone") or store.get("owner_phone") or "አልተመዘገበም ❌"
            voice_status = "🟢 በሥራ ላይ (Active)" if store.get("voice_ai_active", True) else "🛑 ቆሟል (Paused)"
            exclusive_link_line = ""
            if int(tier_num) >= 4:
                exclusive_url = build_merchant_exclusive_call_url(
                    phone=bus_phone if bus_phone != "አልተመዘገበም ❌" else "",
                    bot_token=token_val,
                    store_id=str(store.get("id") or ""),
                )
                exclusive_link_line = f"• 🔗 **የእርስዎ ብቻ የ Tier 4 Call Link (ለመቅዳት ይጫኑ):** `{exclusive_url}`\n"
                exclusive_buttons.append([InlineKeyboardButton(f"📋 ሊንክ ይቅዱ ({store['store_name']})", callback_data=f"copy_url_alert_{abs(hash(exclusive_url)) % 100000000}")])
            bots_list_text += (
                f"🤖 **{store['store_name']}**\n"
                f"• ዕቅድ / ፕላን: {tier_name}\n"
                f"• የንግድ ስልክ ቁጥር: `{bus_phone}`\n"
                f"{exclusive_link_line}"
                f"• የድምጽ ስልክ ረዳት: {voice_status}\n"
                f"• ቶከን ቁልፍ: `{masked_token}`\n"
                f"• የቦት ዘይቤ: {store.get('ui_theme', 'executive').capitalize()}\n\n"
            )
        reply_mk = InlineKeyboardMarkup(exclusive_buttons) if exclusive_buttons else None
        await update.effective_message.reply_text(bots_list_text, reply_markup=reply_mk, parse_mode="Markdown")
    except Exception as e:
        await update.effective_message.reply_text(f"ቦቶችን ማምጣት አልተቻለም: {str(e)}")


async def upgrade_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("advice_step", None)
    user_id = update.effective_user.id
    owner_id = str(user_id)

    store_name = "Nexa Store"
    if supabase:
        try:
            store_res = await asyncio.to_thread(
                lambda: supabase.table("stores").select("store_name").eq("owner_telegram_id", owner_id).order("created_at", desc=True).limit(1).execute()
            )
            if store_res.data:
                store_name = store_res.data[0].get("store_name", "Nexa Store")
        except Exception as e:
            logger.error(f"Store fetch error: {e}")

    tier_select_text = (
        f"⭐ **የፕሮ አባልነት ዕቅድ ይምረጡ ({store_name})**\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"• **Tier 1 (Starter)**: 1,000 ብር / ወር\n"
        f"  _(Core AI Sales, Text Catalog, Photo Support)_\n\n"
        f"• **Tier 2 (Business Pro)**: 2,500 ብር / ወር\n"
        f"  _(Advanced AI, Photo Catalogs, Priority Leads)_\n\n"
        f"• **Tier 3 (Enterprise VIP)**: 5,000 ብር / ወር\n"
        f"  _(Unlimited AI, Full Photo & Video Streaming, VIP Concierge)_\n\n"
        f"• **Tier 4 (Foreign Client English AI Voice Concierge)**: 7,000 ብር / ወር\n"
        f"  _(Contact Your Foreign Clients Globally — Fluent English AI Voice Calls & Automated Receptionist, English Only)_\n\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"✨ **ለምን ወደ Tier 4 Foreign Client English Voice ያሻሽላሉ?**\n"
        f"የውጭ አገር ደንበኞችዎን (Foreign Clients) በቀጥታ ያግኙ! AI ድምጽ ረዳቱ በጣም በጠራ እና ተፈጥሯዊ **እንግሊዝኛ (Fluent English)** በንግድዎ ካታሎግ መሰረት በስልክ ያነጋግሯቸዋል!\n\n"
        f"እባክዎ ክፍያ ለመፈጸም ከታች ካሉት ዕቅዶች አንዱን ይምረጡ:"
    )

    keyboard = [
        [InlineKeyboardButton("🥉 Tier 1: Starter (1,000 ብር / ወር)", callback_data="tier_pay_1")],
        [InlineKeyboardButton("🥈 Tier 2: Business Pro (2,500 ብር / ወር)", callback_data="tier_pay_2")],
        [InlineKeyboardButton("🥇 Tier 3: Enterprise VIP (5,000 ብር / ወር)", callback_data="tier_pay_3")],
        [InlineKeyboardButton("💎 Tier 4: Foreign Client English Voice (7,000 ብር / ወር)", callback_data="tier_pay_4")],
    ]

    if update.callback_query:
        try:
            await update.callback_query.message.edit_text(tier_select_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
        except Exception:
            await update.callback_query.message.reply_text(tier_select_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
    else:
        await update.effective_message.reply_text(tier_select_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")


async def start_tier_upgrade_flow(update: Update, context: ContextTypes.DEFAULT_TYPE, tier_num: int):
    context.user_data["selected_tier"] = tier_num
    context.user_data["payment_step"] = "awaiting_payer_name"

    target_msg = update.callback_query.message if update.callback_query else update.effective_message
    if update.callback_query:
        await update.callback_query.answer()

    await target_msg.reply_text(
        "📝 **የክፍያ ማረጋገጫ መረጃ (Verification Details)**\n\n"
        "እባክዎ ትክክለኛ ስምዎን (Full Name) ይጻፉ (ይህ በ AI-OCR ደረሰኝ ማረጋገጫ ወቅት ይረዳል):",
        parse_mode="Markdown",
    )


async def leads_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    owner_id = str(update.effective_user.id)
    if not supabase:
        await update.effective_message.reply_text("የዳታቤዝ ግንኙነት የለም።")
        return

    try:
        stores_res = await asyncio.to_thread(
            lambda: supabase.table("stores").select("bot_token, store_name").eq("owner_telegram_id", owner_id).execute()
        )
        if not stores_res.data:
            await update.effective_message.reply_text("❌ እስካሁን የተመዘገበ ቦት የለዎትም። ለመፍጠር /register ይጠቀሙ።")
            return

        if len(stores_res.data) == 1:
            await show_store_leads_and_analytics(update.effective_message, stores_res.data[0]["bot_token"], stores_res.data[0]["store_name"])
        else:
            keyboard = []
            for store in stores_res.data:
                keyboard.append([InlineKeyboardButton(f"🤖 {store['store_name']}", callback_data=f"select_lead_bot_{store['bot_token']}")])

            target_msg = update.callback_query.message if update.callback_query else update.effective_message
            text_prompt = "📋 **የሊድስ እና ስታቲስቲክስ መቆጣጠሪያ**\n\nእባክዎ መረጃውን ማየት የሚፈልጉትን ቦት/መደብር ይምረጡ:"

            if update.callback_query:
                await target_msg.edit_text(text_prompt, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
            else:
                await target_msg.reply_text(text_prompt, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
    except Exception as e:
        await update.effective_message.reply_text(f"Leads ማምጣት አልተቻለም: {str(e)}")


async def show_store_leads_and_analytics(message_target, bot_token: str, store_name: str):
    if not supabase:
        return
    try:
        vis_res, leads_res = await asyncio.gather(
            asyncio.to_thread(
                lambda: supabase.table("tenant_visitors").select("chat_id", count="exact").eq("bot_token", bot_token).execute()
            ),
            asyncio.to_thread(
                lambda: supabase.table("leads").select("*").eq("bot_token", bot_token).order("updated_at", desc=True).limit(35).execute()
            ),
        )
        total_bot_visitors = vis_res.count if vis_res.count is not None else len(vis_res.data or [])
        leads_data = leads_res.data or []
        full_text = format_simplified_one_by_one_panel(leads_data, store_name, total_bot_visitors)

        if hasattr(message_target, "edit_text"):
            try:
                await message_target.edit_text(full_text, parse_mode="Markdown")
            except Exception as edit_err:
                if "Message is not modified" in str(edit_err):
                    return
                raise edit_err
        else:
            await message_target.reply_text(full_text, parse_mode="Markdown")
    except Exception as e:
        if "Message is not modified" in str(e):
            return
        logger.error(f"Analytics display error: {e}")
        err_msg = f"ስታቲስቲክስ ማምጣት አልተቻለም: {str(e)}"
        if hasattr(message_target, "edit_text"):
            try:
                await message_target.edit_text(err_msg)
            except Exception:
                pass
        else:
            await message_target.reply_text(err_msg)


async def summary_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    total_revenue, total_subscribers, total_visitors = 0.0, 0, 0
    bot_names_summary = []

    if supabase:
        try:
            stores_res = await asyncio.to_thread(
                lambda: supabase.table("stores").select("bot_token, store_name").eq("owner_telegram_id", user_id).execute()
            )
            bot_tokens = [s["bot_token"] for s in stores_res.data] if stores_res.data else []

            if bot_tokens:
                vis_res = await asyncio.to_thread(
                    lambda: supabase.table("tenant_visitors").select("chat_id", count="exact").in_("bot_token", bot_tokens).execute()
                )
                total_visitors = vis_res.count if vis_res.count is not None else len(vis_res.data or [])

                for store in stores_res.data:
                    b_token = store["bot_token"]
                    s_name = store["store_name"]
                    v_res = await asyncio.to_thread(
                        lambda bt=b_token: supabase.table("tenant_visitors").select("chat_id", count="exact").eq("bot_token", bt).execute()
                    )
                    b_count = v_res.count if v_res.count is not None else len(v_res.data or [])
                    bot_names_summary.append(f"• የቦት ስም ({s_name}): {b_count} ጎብኚዎች")

            rev_res = await asyncio.to_thread(
                lambda: supabase.table("paid_subscriptions").select("user_id, amount_etb").eq("user_id", user_id).execute()
            )
            if rev_res.data:
                total_revenue = sum(float(tx["amount_etb"]) for tx in rev_res.data)
                total_subscribers = len(rev_res.data)
        except Exception as e:
            logger.error(f"Summary fetch error: {e}")

    bots_breakdown = "\n".join(bot_names_summary) or "እስካሁን የተፈጠረ ቦት የለም።"
    summary_text = (
        f"📊 **የእርስዎ ቦቶች እና የጎብኚዎች ማጠቃለያ**\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"• የሁሉም ቦቶችዎ ጠቅላላ ጎብኚዎች (Total Visitors): {total_visitors} ተጠቃሚዎች\n"
        f"• የከፈሉባቸው የደንበኝነት ክፍያዎች: {total_subscribers}\n"
        f"• ያወጡት ጠቅላላ ወጪ / ክፍያ: {total_revenue:,.2f} ብር\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🤖 **በእርስዎ ቦቶች የተመዘገቡ ጎብኚዎች ዝርዝር:**\n"
        f"{bots_breakdown}"
    )
    await update.effective_message.reply_text(summary_text, parse_mode="Markdown")


async def weekly_summary_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    weekly_revenue, tenant_visitors_count, leads_this_week = 0.0, 0, 0

    if supabase:
        try:
            stores_res = await asyncio.to_thread(
                lambda: supabase.table("stores").select("bot_token").eq("owner_telegram_id", user_id).execute()
            )
            bot_tokens = [s["bot_token"] for s in stores_res.data] if stores_res.data else []

            if bot_tokens:
                vis_res = await asyncio.to_thread(
                    lambda: supabase.table("tenant_visitors").select("chat_id, created_at").in_("bot_token", bot_tokens).execute()
                )
                if vis_res.data:
                    for v in vis_res.data:
                        if parse_dt(v.get("created_at")) >= week_ago:
                            tenant_visitors_count += 1

                leads_res = await asyncio.to_thread(
                    lambda: supabase.table("leads").select("updated_at").in_("bot_token", bot_tokens).execute()
                )
                if leads_res.data:
                    for l in leads_res.data:
                        if parse_dt(l.get("updated_at")) >= week_ago:
                            leads_this_week += 1

            rev_res = await asyncio.to_thread(
                lambda: supabase.table("paid_subscriptions").select("amount_etb, created_at").eq("user_id", user_id).execute()
            )
            if rev_res.data:
                for tx in rev_res.data:
                    if tx.get("created_at") and parse_dt(tx["created_at"]) >= week_ago:
                        weekly_revenue += float(tx["amount_etb"])
        except Exception as e:
            logger.error(f"Weekly summary error: {e}")

    weekly_text = (
        f"📈 **የእርስዎ ቦቶች ሳምንታዊ ሪፖርት (Weekly Summary)**\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"• ባለፉት 7 ቀናት ቦቶችዎን የጎበኙ ሰዎች: {tenant_visitors_count} ተጠቃሚዎች\n"
        f"• ባለፉት 7 ቀናት የተመዘገቡ አዳዲስ ሊድስ/ስልክ ቁጥሮች: {leads_this_week}\n"
        f"• የሳምንቱ የክፍያ እንቅስቃሴ: {weekly_revenue:,.2f} ብር\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"💡 ደንበኞችዎን በዝርዝር ለማየት `/leads` የሚለውን ትዕዛዝ ይጠቀሙ!"
    )
    await update.effective_message.reply_text(weekly_text, parse_mode="Markdown")


async def update_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    owner_id = str(update.effective_user.id)
    if not supabase:
        await update.effective_message.reply_text("የዳታቤዝ ግንኙነት የለም።")
        return

    text_content = (update.effective_message.text or "").replace("/update", "", 1).strip()
    if not text_content:
        await update.effective_message.reply_text(
            "⚠️ እባክዎ ማሻሻል የሚፈልጉትን አዲስ የዕቃ ዝርዝር ወይም ካታሎግ ከ `/update` ትዕዛዝ ጋር አብረው ይጻፉ።\n\n"
            "ምሳሌ: `/update 1. የቤት እቃዎች - 5000 ብር`"
        )
        return

    try:
        res = await asyncio.to_thread(
            lambda: supabase.table("stores").update({"inventory_data": text_content}).eq("owner_telegram_id", owner_id).execute()
        )
        if res.data:
            await update.effective_message.reply_text("✅ የዕቃ ዝርዝርዎ እና ካታሎግዎ በተሳካ ሁኔታ ተሻሽሏል!")
            return
    except Exception as e:
        logger.error(f"Update error: {e}")
    await update.effective_message.reply_text("⚠️ ምንም ንቁ መደብር አልተገኘም ወይም ስህተት አጋጥሟል።")


# -------------------------------------------------------------------
# AI Self-Healing & Auto-Correction Auditor
# -------------------------------------------------------------------
async def run_ai_system_audit_and_heal(target_owner_id: str | None = None) -> str:
    if not supabase:
        return "⚠️ Supabase connection missing."

    repaired_webhooks = 0
    healed_stores = 0

    try:
        if TELEGRAM_BOT_TOKEN and http_client:
            expected_master_wh = f"{RENDER_EXTERNAL_URL}/webhook"
            try:
                wh_info = await http_client.get(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getWebhookInfo", timeout=5.0)
                if wh_info.status_code == 200:
                    current_wh_url = wh_info.json().get("result", {}).get("url", "")
                    if current_wh_url != expected_master_wh:
                        await http_client.post(
                            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/setWebhook",
                            json={"url": expected_master_wh, "secret_token": TELEGRAM_WEBHOOK_SECRET or None},
                            timeout=5.0,
                        )
                        repaired_webhooks += 1
            except Exception as master_wh_err:
                logger.error(f"Master webhook audit error: {master_wh_err}")

        query = supabase.table("stores").select("*")
        if target_owner_id:
            query = query.eq("owner_telegram_id", target_owner_id)
        stores_res = await asyncio.to_thread(lambda: query.execute())
        stores = stores_res.data or []

        for store in stores:
            bot_token = store.get("bot_token")
            if not bot_token:
                continue

            expected_tenant_wh = f"{RENDER_EXTERNAL_URL}/tenant-webhook/{bot_token}"
            if http_client:
                try:
                    t_info = await http_client.get(f"https://api.telegram.org/bot{bot_token}/getWebhookInfo", timeout=3.0)
                    if t_info.status_code == 200:
                        current_t_wh = t_info.json().get("result", {}).get("url", "")
                        if current_t_wh != expected_tenant_wh:
                            await http_client.post(f"https://api.telegram.org/bot{bot_token}/setWebhook", json={"url": expected_tenant_wh}, timeout=3.0)
                            repaired_webhooks += 1
                    elif t_info.status_code == 401:
                        logger.info(f"Skipping revoked/unauthorized tenant bot token {bot_token[:8]}...")
                except Exception:
                    pass

            updates_needed = {}
            valid_themes = ["executive", "sales", "friendly", "minimalist", "energetic"]
            if store.get("ui_theme") not in valid_themes:
                updates_needed["ui_theme"] = "executive"
            if store.get("plan_tier") not in [1, 2, 3, 4]:
                updates_needed["plan_tier"] = 1

            if updates_needed:
                await asyncio.to_thread(
                    lambda u=updates_needed, bt=bot_token: supabase.table("stores").update(u).eq("bot_token", bt).execute()
                )
                healed_stores += 1

        return (
            f"🛡️ **የAI ሲስተም ፍተሻ እና ራስ-ሰር እርማት ተጠናቋል!**\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"• የተስተካከሉ ዌብሁኮች: {repaired_webhooks}\n"
            f"• የተስተካከሉ ቦቶች: {healed_stores}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"✅ Nexa እና ሁሉም የተገናኙ ቦቶች በትክክል እየሰሩ መሆናቸው ተረጋግጧል።"
        )
    except Exception as e:
        logger.error(f"System audit error: {e}")
        return f"⚠️ Audit failed: {str(e)}"


async def audit_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    owner_id = str(update.effective_user.id)
    await update.effective_message.reply_text("🛡️ AI system audit and self-healing started...")
    result_text = await run_ai_system_audit_and_heal(target_owner_id=owner_id)
    await update.effective_message.reply_text(result_text, parse_mode="Markdown")


# -------------------------------------------------------------------
# Conversation Handler Steps for Bot Creation
# -------------------------------------------------------------------
async def register_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("advice_step", None)
    target_msg = update.callback_query.message if update.callback_query else update.effective_message
    if update.callback_query:
        await update.callback_query.answer()

    await target_msg.reply_text(
        "🤖 **አዲስ የ AI ቦት ምዝገባ (Step 1 from 6)**\n\n"
        "እባክዎ ለንግድዎ ወይም ለመደብርዎ የሚሆን ስም (Store/Business Name) ይጻፉ:",
        parse_mode="Markdown",
    )
    return STORE_NAME


async def receive_store_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    store_name = (update.effective_message.text or "").strip()
    context.user_data["store_name"] = store_name

    keyboard = [
        [InlineKeyboardButton("🛍️ ችርቻሮ እና ግብይት (Retail & E-Commerce)", callback_data="ind_retail")],
        [InlineKeyboardButton("🏡 ሪል እስቴት እና ቤቶች (Real Estate)", callback_data="ind_realestate")],
        [InlineKeyboardButton("🍽️ ሆቴል እና ካፌ (Hospitality & Food)", callback_data="ind_hospitality")],
        [InlineKeyboardButton("⚙️ አገልግሎት እና ቴክኖሎጂ (Services & Tech)", callback_data="ind_services")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.effective_message.reply_text(
        "እርምጃ 2 ከ 6: የንግድ ዘርፍዎን (Industry) ይምረጡ:",
        reply_markup=reply_markup,
    )
    return INDUSTRY


async def receive_industry(update: Update, context: ContextTypes.DEFAULT_TYPE):
    industry = "retail"
    if update.callback_query:
        query = update.callback_query
        await query.answer()
        industry = query.data.replace("ind_", "")
        target_message = query.edit_message_text
    else:
        industry = "retail"
        target_message = update.effective_message.reply_text

    context.user_data["industry"] = industry

    keyboard = [
        [InlineKeyboardButton("💼 Executive VIP", callback_data="theme_executive")],
        [InlineKeyboardButton("🎯 Sales Conversion", callback_data="theme_sales")],
        [InlineKeyboardButton("👋 Friendly & Warm", callback_data="theme_friendly")],
        [InlineKeyboardButton("⚡ Energetic", callback_data="theme_energetic")],
        [InlineKeyboardButton("🎯 Minimalist", callback_data="theme_minimalist")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await target_message(
        "እርምጃ 3 ከ 6: የቦትዎን የውይይት ዘይቤ (UI/UX Theme) ይምረጡ:",
        reply_markup=reply_markup,
    )
    return UI_THEME


async def receive_ui_theme(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chosen_theme = "executive"
    if update.callback_query:
        query = update.callback_query
        await query.answer()
        chosen_theme = query.data.replace("theme_", "")
        target_message = query.edit_message_text
    else:
        chosen_theme = "executive"
        target_message = update.effective_message.reply_text

    context.user_data["ui_theme"] = chosen_theme

    keyboard = [
        [InlineKeyboardButton("🥉 Tier 1: Starter (1,000 ብር / ወር)", callback_data="tier_1")],
        [InlineKeyboardButton("🥈 Tier 2: Business Pro (2,500 ብር / ወር)", callback_data="tier_2")],
        [InlineKeyboardButton("🥇 Tier 3: Enterprise VIP (5,000 ብር / ወር)", callback_data="tier_3")],
        [InlineKeyboardButton("💎 Tier 4: Foreign Client English Voice (7,000 ብር / ወር)", callback_data="tier_4")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await target_message(
        "እርምጃ 4 ከ 6: የሚፈልጉትን የአገልግሎት ደረጃ (Tier) ይምረጡ:\n"
        "• **Tier 1:** የላቀ AI + የጽሁፍ ካታሎግ + የፎቶ ድጋፍ\n"
        "• **Tier 2:** የላቀ AI + የፎቶ ካታሎግ + የላቀ የደንበኛ ክትትል\n"
        "• **Tier 3:** ያልተወሰነ AI + ሙሉ የፎቶ እና ቪዲዮ ስትሪሚንግ ድጋፍ\n"
        "• **Tier 4:** የውጭ አገር ደንበኞችዎን ያግኙ (Contact Foreign Clients) — በጠራ እንግሊዝኛ (Fluent English) የሚሰራ የ AI ድምጽ ስልክ ረዳት",
        reply_markup=reply_markup,
        parse_mode="Markdown",
    )
    return PLAN_TIER


async def receive_plan_tier(update: Update, context: ContextTypes.DEFAULT_TYPE):
    tier_num = 1
    if update.callback_query:
        query = update.callback_query
        await query.answer()
        tier_num = int(query.data.replace("tier_", ""))
        target_message = query.edit_message_text
    else:
        tier_num = 1
        target_message = update.effective_message.reply_text

    context.user_data["plan_tier"] = tier_num
    tier_info = TIER_CONFIG.get(tier_num, TIER_CONFIG[1])

    await target_message(
        f"የተመረጠው ዕቅድ: {tier_info['name']} ({tier_info['price']:,} ብር / ወር)\n\n"
        "እርምጃ 5 ከ 6: እባክዎ ሙሉ ዕቃዎችዎን፣ አገልግሎቶችዎን፣ የሪል እስቴት መረጃዎን ወይም ካታሎግ ጽሑፍ ከታች ይለጥፉ:"
    )
    return INVENTORY


async def receive_inventory(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw_input = update.effective_message.text or ""

    await update.effective_message.reply_text("🔄 Nexa AI (Gemini + Groq) is analyzing, sorting, and formatting your catalog data for Supabase...")

    structured_inventory = raw_input
    if _has_any_llm_key():
        try:
            prompt = (
                f"You are an expert database and catalog structurer. Clean up, re-organize, and simplify the following raw store inventory or catalog text "
                f"into a clean, professional markdown format. Remove messy columns or broken syntax. Ensure clear item names, prices in ETB, and concise descriptions:\n\n{raw_input}"
            )
            structured_inventory = await generate_ai_text(
                prompt=prompt,
                temperature=0.2,
                max_output_tokens=1000,
            )
        except Exception as e:
            logger.error(f"AI catalog structuring error: {e}")

    context.user_data["inventory_data"] = structured_inventory
    await update.effective_message.reply_text(
        "✅ Catalog successfully sorted and structured by Nexa AI!\n\n"
        "እርምጃ 6 ከ 6: እባክዎ ከ @BotFather የወሰዱትን ልዩ የቦት ቶከን (Bot Token) እዚህ ይለጥፉ:"
    )
    return BOT_TOKEN


async def receive_bot_token(update: Update, context: ContextTypes.DEFAULT_TYPE):
    bot_token = (update.effective_message.text or "").strip()

    if not re.match(r"^\d+:[A-Za-z0-9_-]{35}$", bot_token):
        await update.effective_message.reply_text("⚠️ ያስገቡት የቦት ቶከን ቅርጸት ልክ አይደለም። እባክዎ ከ @BotFather ትክክለኛውን ቶከን ኮፒ አድርገው ይላኩ:")
        return BOT_TOKEN

    context.user_data["bot_token"] = bot_token

    await update.effective_message.reply_text(
        "📱 **የስልክ ቁጥር ምዝገባ (Ethiopian Phone Number)**\n\n"
        "እባክዎ የንግድዎን ወይም የባለቤቱን ስልክ ቁጥር ያስገቡ (`09...` ወይም `07...`):",
        parse_mode="Markdown",
    )
    return STORE_PHONE


async def receive_store_phone(update: Update, context: ContextTypes.DEFAULT_TYPE):
    phone_input = (update.effective_message.text or "").strip()

    if not re.match(r"^0[79]\d{8}$", phone_input.replace(" ", "")):
        await update.effective_message.reply_text("⚠️ ትክክለኛ የኢትዮጵያ ስልክ ቁጥር አይደለም። እባክዎ በ 09 ወይም በ 07 የሚጀምር 10 አሃዝ ቁጥር ይጻፉ (ለምሳሌ: 0911223344):")
        return STORE_PHONE

    owner_telegram_id = str(update.effective_user.id)
    store_name = context.user_data.get("store_name", "My Store")
    inventory_data = context.user_data.get("inventory_data", "No inventory specified")
    ui_theme = context.user_data.get("ui_theme", "executive")
    plan_tier = context.user_data.get("plan_tier", 1)
    bot_token = context.user_data.get("bot_token")

    tenant_webhook_url = f"{RENDER_EXTERNAL_URL}/tenant-webhook/{bot_token}"

    client = http_client
    owns_client = False
    if client is None:
        client = httpx.AsyncClient(timeout=15.0)
        owns_client = True

    try:
        resp = await client.post(
            f"https://api.telegram.org/bot{bot_token}/setWebhook",
            json={"url": tenant_webhook_url},
        )
        if not resp.json().get("ok"):
            await update.effective_message.reply_text("⚠️ የቦቱ ዌብሁክ ሊመዘገብ አልቻለም። እባክዎ /register በመጠቀም እንደገና ይሞክሩ።")
            return ConversationHandler.END
    except Exception as e:
        logger.error(f"SetWebhook error: {e}")
        await update.effective_message.reply_text("⚠️ ቶከኑን ማረጋገጥ አልተቻለም።")
        return ConversationHandler.END
    finally:
        if owns_client:
            await client.aclose()

    if supabase:
        try:
            store_payload = {
                "bot_token": bot_token,
                "owner_telegram_id": owner_telegram_id,
                "store_name": store_name,
                "inventory_data": inventory_data,
                "ui_theme": ui_theme,
                "plan_tier": plan_tier,
                "owner_phone": phone_input,
                "business_phone": phone_input,
                "voice_ai_active": True,
            }
            await asyncio.to_thread(
                lambda: supabase.table("stores").upsert(store_payload, on_conflict="bot_token").execute()
            )
        except Exception as e:
            logger.error(f"Supabase upsert error with phone: {e}")
            try:
                fallback_payload = {
                    "bot_token": bot_token,
                    "owner_telegram_id": owner_telegram_id,
                    "store_name": store_name,
                    "inventory_data": inventory_data,
                    "ui_theme": ui_theme,
                    "plan_tier": plan_tier,
                }
                await asyncio.to_thread(
                    lambda: supabase.table("stores").upsert(fallback_payload, on_conflict="bot_token").execute()
                )
            except Exception as inner_e:
                await update.effective_message.reply_text(f"⚠️ ዳታቤዝ ላይ ማስቀመጥ አልተቻለም: {str(inner_e)}")
                return ConversationHandler.END

    tier_info = TIER_CONFIG.get(plan_tier, TIER_CONFIG[1])
    tier4_link_section = ""
    extra_buttons = [
        [InlineKeyboardButton("🚀 አባልነት ማሻሻያ (Upgrade / Pay)", callback_data="buy_pro")],
        [InlineKeyboardButton("⚡ የንግድ ቻት አማካሪ (/advice)", callback_data="business_advice_menu")],
        [InlineKeyboardButton("📊 የጎብኚዎች ማጠቃለያ (/summary)", callback_data="view_summary")],
    ]
    if int(plan_tier) >= 4:
        personal_call_url = build_merchant_exclusive_call_url(
            phone=phone_input,
            bot_token=bot_token or "",
            store_id=store_name,
        )
        tier4_link_section = (
            f"\n🔗 **ለእርስዎ ብቻ የተዘጋጀ የ Tier 4 Call Link (ለመቅዳት በሊንኩ ላይ ይጫኑ):**\n"
            f"`{personal_call_url}`\n"
            f"_(ደንበኞችዎ ይህን ሊንክ ሲጠቀሙ የእርስዎን መደብር ካታሎግ ብቻ ያገኛሉ — ከሌሎች መደብሮች ጋር አይቀላቀልም።)_\n"
        )
        extra_buttons.insert(0, [InlineKeyboardButton("📋 የ Tier 4 ሊንክ ለመቅዳት ይጫኑ", callback_data=f"copy_url_alert_{abs(hash(personal_call_url)) % 100000000}")])

    cool_advert_text = (
        f"🤖 **የንግድ መደብር ቦትዎ በተሳካ ሁኔታ ተፈጥሯል!**\n\n"
        f"እንኳን ደስ አለዎት! የንግድ መደብርዎ **{store_name}** (ስልክ: `{phone_input}`) በዘመናዊ የ AI ሻጭ ረዳት ተዋቅሯል።\n"
        f"• የነጻ ሙከራ ጊዜ: **3 ቀናት** በሥራ ላይ ውሏል\n"
        f"• የተመረጠው ዕቅድ: {tier_info['name']}\n"
        f"• የድምጽ ስልክ ረዳት: `{phone_input}` ከ ሲስተሙ ጋር ተገናኝቷል!\n"
        f"{tier4_link_section}\n"
        f"💡 አሁን `/pay` በመጫን ወይም ከታች ባለው ሊንክ አባልነትዎን ማሻሻል ይችላሉ!"
    )

    await update.effective_message.reply_text(cool_advert_text, reply_markup=InlineKeyboardMarkup(extra_buttons), parse_mode="Markdown")
    return ConversationHandler.END


# -------------------------------------------------------------------
# Phone Number & AI Voice Control Commands
# -------------------------------------------------------------------
async def select_phone_bot_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query:
        return CHANGE_PHONE
    await query.answer()
    bot_token = query.data.replace("change_phone_bot_", "", 1)
    context.user_data["target_bot_token_for_phone"] = bot_token
    store_label = "Selected Store"
    if supabase:
        try:
            res = await asyncio.to_thread(
                lambda: supabase.table("stores").select("store_name").eq("bot_token", bot_token).limit(1).execute()
            )
            if res.data:
                store_label = res.data[0].get("store_name", store_label)
        except Exception as e:
            logger.error(f"Store lookup for phone change error: {e}")
    await query.message.reply_text(
        f"📞 እባክዎ ለ **{store_label}** አዲስ የንግድ ስልክ ቁጥር (`09...` ወይም `07...`) ያስገቡ:",
        parse_mode="Markdown",
    )
    return CHANGE_PHONE


async def setphone_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("advice_step", None)
    owner_id = str(update.effective_user.id)
    if not supabase:
        await update.effective_message.reply_text("የዳታቤዝ ግንኙነት የለም።")
        return ConversationHandler.END

    try:
        res = await asyncio.to_thread(
            lambda: supabase.table("stores").select("bot_token, store_name, business_phone").eq("owner_telegram_id", owner_id).execute()
        )
        if not res.data:
            await update.effective_message.reply_text("❌ እስካሁን የተመዘገበ ቦት የለዎትም። ለመፍጠር /register ይጠቀሙ።")
            return ConversationHandler.END

        if len(res.data) == 1:
            context.user_data["target_bot_token_for_phone"] = res.data[0]["bot_token"]
            await update.effective_message.reply_text(
                f"📞 ለ **{res.data[0]['store_name']}** አዲስ የንግድ ስልክ ቁጥር (Business Phone) ያስገቡ (`09...` ወይም `07...`):",
                parse_mode="Markdown",
            )
            return CHANGE_PHONE
        else:
            keyboard = []
            for store in res.data:
                keyboard.append([InlineKeyboardButton(f"🤖 {store['store_name']} ({store.get('business_phone', 'No Phone')})", callback_data=f"change_phone_bot_{store['bot_token']}")])

            await update.effective_message.reply_text(
                "📱 **ስልክ ቁጥር መቀየሪያ (Change Phone)**\n\nእባክዎ ስልክ ቁጥሩን ማሻሻል የሚፈልጉትን መደብር/ቦት ይምረጡ:",
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode="Markdown",
            )
            return CHANGE_PHONE
    except Exception as e:
        await update.effective_message.reply_text(f"ስልክ ቁጥር ማምጣት አልተቻለም: {str(e)}")
        return ConversationHandler.END


async def receive_updated_phone(update: Update, context: ContextTypes.DEFAULT_TYPE):
    phone_input = (update.effective_message.text or "").strip()

    if not re.match(r"^0[79]\d{8}$", phone_input.replace(" ", "")):
        await update.effective_message.reply_text("⚠️ ትክክለኛ የኢትዮጵያ ስልክ ቁጥር አይደለም። እባክዎ በ 09 ወይም በ 07 የሚጀምር 10 አሃዝ ቁጥር ይጻፉ:")
        return CHANGE_PHONE

    bot_token = context.user_data.get("target_bot_token_for_phone")
    if not bot_token and supabase:
        owner_id = str(update.effective_user.id)
        res = await asyncio.to_thread(
            lambda: supabase.table("stores").select("bot_token").eq("owner_telegram_id", owner_id).order("created_at", desc=True).limit(1).execute()
        )
        if res.data:
            bot_token = res.data[0]["bot_token"]

    if not bot_token:
        await update.effective_message.reply_text("❌ የተሳሳተ ሂደት። እባክዎ /setphone በመጠቀም እንደገና ይሞክሩ።")
        return ConversationHandler.END

    if supabase:
        try:
            await asyncio.to_thread(
                lambda: supabase.table("stores").update({
                    "business_phone": phone_input,
                    "owner_phone": phone_input,
                }).eq("bot_token", bot_token).execute()
            )
            ai_confirm = await answer_registered_phone_with_ai(
                raw_phone=phone_input,
                user_question="Briefly welcome this newly registered phone number in Nexa AI and explain how it gives AI-powered answers.",
                customer_lang="amharic",
            )
            await update.effective_message.reply_text(
                f"✅ የስልክ ቁጥርዎ በተሳካ ሁኔታ ወደ **`{phone_input}`** ተቀይሯል!\n\n{ai_confirm}",
                parse_mode="Markdown",
            )
        except Exception as e:
            await update.effective_message.reply_text(f"⚠️ ስልክ ቁጥሩን ማሻሻል አልተቻለም: {str(e)}")

    context.user_data.pop("target_bot_token_for_phone", None)
    return ConversationHandler.END


async def stop_voice_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    owner_id = str(update.effective_user.id)
    if not supabase:
        await update.effective_message.reply_text("የዳታቤዝ ግንኙነት የለም።")
        return

    try:
        await asyncio.to_thread(
            lambda: supabase.table("stores").update({"voice_ai_active": False}).eq("owner_telegram_id", owner_id).execute()
        )
        await update.effective_message.reply_text(
            "🛑 **የ AI ድምጽ ስልክ ረዳት (AI Voice Concierge) አገልግሎት በጊዜያዊነት ቆሟል።**\n\n"
            "ደንበኞችዎ ሲደውሉ AI ድምጽ ረዳቱ አያነጋግራቸውም። እንደገና ለማስጀመር `/startvoice` የሚለውን ይጠቀሙ።",
            parse_mode="Markdown",
        )
    except Exception as e:
        await update.effective_message.reply_text(f"ስራውን ማቆም አልተቻለም: {str(e)}")


async def start_voice_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    owner_id = str(update.effective_user.id)
    if not supabase:
        await update.effective_message.reply_text("የዳታቤዝ ግንኙነት የለም።")
        return

    try:
        await asyncio.to_thread(
            lambda: supabase.table("stores").update({"voice_ai_active": True}).eq("owner_telegram_id", owner_id).execute()
        )
        await update.effective_message.reply_text(
            "🟢 **የ AI ድምጽ ስልክ ረዳት (AI Voice Concierge) አገልግሎት በድጋሚ በሥራ ላይ ውሏል!**\n\n"
            "አሁን ደንበኞችዎ ወደ ንግድ ስልክ ቁጥርዎ ሲደውሉ Nexa AI በሰዓቱ በስልክ ይመልስላቸዋል።",
            parse_mode="Markdown",
        )
    except Exception as e:
        await update.effective_message.reply_text(f"አገልግሎቱን ማስጀመር አልተቻለም: {str(e)}")


async def cancel_registration(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text("❌ ምዝገባው ተሰርዟል። ዝግጁ ሲሆኑ /register ይጠቀሙ።")
    return ConversationHandler.END


# -------------------------------------------------------------------
# Media Upload Handler (/addmedia tag)
# -------------------------------------------------------------------
async def handle_media_upload(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    caption = update.message.caption or ""
    match = re.search(r"/addmedia\s+([a-zA-Z0-9_\-]+)", caption)

    if not match:
        return

    item_tag = match.group(1).lower()

    if supabase:
        try:
            stores_res = await asyncio.to_thread(
                lambda: supabase.table("stores").select("bot_token").eq("owner_telegram_id", user_id).execute()
            )
            if not stores_res.data:
                await update.effective_message.reply_text("❌ ምንም ንቁ መደብር አልተገኘም።")
                return

            bot_token = stores_res.data[0]["bot_token"]

            file_id = ""
            media_type = "photo"
            if update.message.photo:
                file_id = update.message.photo[-1].file_id
                media_type = "photo"
            elif update.message.video:
                file_id = update.message.video.file_id
                media_type = "video"

            clean_caption = re.sub(r"/addmedia\s+[a-zA-Z0-9_\-]+", "", caption).strip()

            await asyncio.to_thread(
                lambda: supabase.table("property_media").insert({
                    "bot_token": bot_token,
                    "item_tag": item_tag,
                    "file_id": file_id,
                    "media_type": media_type,
                    "caption": clean_caption,
                }).execute()
            )
            await update.effective_message.reply_text(f"✅ ሚዲያ በተሳካ ሁኔታ ተመዝግቧል! (Tag: `{item_tag}`)", parse_mode="Markdown")
        except Exception as e:
            logger.error(f"Media upload error: {e}")
            await update.effective_message.reply_text("⚠️ ሚዲያ ማስቀመጥ አልተቻለም።")


# -------------------------------------------------------------------
# Tier 4 AI Voice Call Receptionist Endpoint
# -------------------------------------------------------------------
@app.post("/api/voice-call-webhook/{bot_token}")
async def ai_voice_call_webhook(bot_token: str, request: Request):
    data = await request.json()
    caller_phone = data.get("caller_phone") or data.get("From", "Unknown Caller")
    spoken_text = data.get("spoken_text") or data.get("SpeechResult", "")
    lang = str(data.get("language") or "amharic").strip().lower()

    store, err_reason = await _get_voice_enabled_store(bot_token)
    if not store:
        status_code = "not_found" if err_reason == "Store not found" else ("paused" if "stopped" in (err_reason or "") else "unauthorized")
        return {"status": status_code, "message": err_reason}

    inventory = store.get("inventory_data", "")
    store_name = store.get("store_name", "Nexa Store")

    system_prompt = (
        "You are Nexa AI Master Assistant and Business Advisor. Analyze the user's intent from their Amharic or English message. "
        "If they ask about business growth, sales, pricing, profit, licensing/tax compliance, or strategy, classify as 'advice'. "
        "Otherwise guide them smoothly to the right command (/advice, /mybots, /leads, /summary, /support, /register, /upgrade, /partner, /setphone). "
        "CRITICAL AMHARIC RULE: Write 'reply' strictly in polished, natural, fluent, grammatically flawless, and spelling-accurate Ethiopian Amharic. "
        "Never use awkward spelling (like 'የነግድ ማስተዳደርአ'), English filler, or meta-commentary about AI or persuasion techniques. "
        "Classify into: 'advice', 'mybots', 'leads', 'summary', 'weekly', 'support', 'register', 'upgrade', 'partner', 'setphone', 'general'. "
        'Return strictly valid JSON: {"intent": "category", "reply": "polished, natural Amharic response guiding them clearly"}'
    )

    ai_response = "ሰላም! የድርጅታችን የ AI ስልክ ረዳት ነኝ። በምን ልረዳዎ እችላለሁ?"
    if _has_any_llm_key() and spoken_text:
        try:
            ai_response = await generate_ai_text(
                prompt=spoken_text,
                system_instruction=system_prompt,
                temperature=0.5,
                max_output_tokens=250,
            )
        except Exception as e:
            logger.error(f"Voice AI generation error: {e}")

    await _log_phone_call_lead(bot_token, caller_phone, f"{spoken_text} -> {ai_response}")

    audio_base64 = None
    if ADDIS_API_KEY and lang in ("amharic", "oromo"):
        tts_bytes, _ = await synthesize_addis_speech_bytes(text=ai_response, language=lang, output_format="mp3_44100")
        if tts_bytes:
            audio_base64 = base64.b64encode(tts_bytes).decode("utf-8")

    return {
        "status": "success",
        "store_name": store_name,
        "caller_phone": caller_phone,
        "ai_reply_text": ai_response,
        "tts_ready": True,
        "addis_tts_ready": bool(ADDIS_API_KEY),
        "audio_base64": audio_base64,
    }


# -------------------------------------------------------------------
# Admin Sync Tier, Support Reply, Payouts & Broadcast Endpoints
# -------------------------------------------------------------------
class TierSyncModel(BaseModel):
    user_id: str | int
    plan_tier: int
    months: int = 1
    pwd: str = ""


class BroadcastModel(BaseModel):
    message: str
    target: str = "all"
    pwd: str = ""


class StatusUpdateModel(BaseModel):
    user_id: str | int | None = None
    bot_token: str | None = None
    status: str | None = None
    is_pro: bool | None = None
    plan_tier: int | None = None
    months: int = 1
    voice_ai_active: bool | None = None
    pwd: str = ""
@app.post("/admin/update-status")
@app.post("/admin/status")
async def admin_update_status(data: StatusUpdateModel, x_admin_password: str | None = Header(None)):
    """Powerful status endpoint for Netlify Admin Dashboard to change user/store/subscription/voice status seamlessly."""
    if not verify_admin_pwd(data.pwd, x_admin_password):
        return {"status": "error", "message": "Unauthorized password"}
    if not supabase:
        return {"status": "error", "message": "Supabase not connected"}

    target_uid = str(data.user_id).strip() if data.user_id is not None else ""
    target_bot = str(data.bot_token or "").strip()

    if not target_uid and target_bot:
        try:
            st_lookup = await asyncio.to_thread(
                lambda: supabase.table("stores").select("owner_telegram_id").eq("bot_token", target_bot).limit(1).execute()
            )
            if st_lookup.data:
                target_uid = str(st_lookup.data[0].get("owner_telegram_id") or "")
        except Exception as e:
            logger.error(f"Status owner lookup error: {e}")

    if not target_uid and not target_bot:
        return {"status": "error", "message": "user_id or bot_token is required"}

    status_norm = (data.status or "").strip().lower()
    now = datetime.now(timezone.utc)
    tier_val = int(data.plan_tier) if data.plan_tier is not None else None
    months_val = max(1, int(data.months or 1))
    is_pro_val = data.is_pro

    if status_norm in ("pro", "vip", "active", "approved", "paid"):
        if is_pro_val is None:
            is_pro_val = True
        if tier_val is None:
            tier_val = 2
    elif status_norm in ("trial", "free_trial"):
        is_pro_val = False
        if tier_val is None:
            tier_val = 1
    elif status_norm in ("expired", "suspended", "paused", "inactive", "blocked", "stop"):
        is_pro_val = False

    try:
        if target_uid:
            existing_sub = await get_or_create_user_subscription(target_uid)
            effective_tier = tier_val if tier_val is not None else int(existing_sub.get("plan_tier") or 1)
            credits_val = TIER_CONFIG.get(effective_tier, TIER_CONFIG[1])["credits"]

            if status_norm in ("expired", "suspended", "inactive", "blocked"):
                expires_dt = now - timedelta(days=1)
                credits_val = 0
            elif is_pro_val:
                expires_dt = now + timedelta(days=30 * months_val)
            else:
                expires_dt = now + timedelta(days=3 * months_val)

            await asyncio.to_thread(
                lambda: supabase.table("subscriptions").upsert({
                    "user_id": target_uid,
                    "is_pro": bool(is_pro_val),
                    "plan_tier": effective_tier,
                    "credits_remaining": credits_val,
                    "trial_expires": expires_dt.isoformat(),
                }, on_conflict="user_id").execute()
            )

            store_updates: dict = {}
            if tier_val is not None:
                store_updates["plan_tier"] = effective_tier
            if data.voice_ai_active is not None:
                store_updates["voice_ai_active"] = bool(data.voice_ai_active)
            elif status_norm in ("paused", "stop", "suspended", "inactive", "expired"):
                store_updates["voice_ai_active"] = False
            elif status_norm in ("active", "resume", "start", "pro", "vip", "trial"):
                store_updates["voice_ai_active"] = True

            if store_updates:
                if target_bot:
                    await asyncio.to_thread(
                        lambda: supabase.table("stores").update(store_updates).eq("bot_token", target_bot).execute()
                    )
                else:
                    await asyncio.to_thread(
                        lambda: supabase.table("stores").update(store_updates).eq("owner_telegram_id", target_uid).execute()
                    )

            if http_client and TELEGRAM_BOT_TOKEN:
                try:
                    await http_client.post(
                        f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                        json={
                            "chat_id": int(target_uid),
                            "text": (
                                f"🎉 **Your level is upgraded!**\n"
                                f"🔄 **የመለያዎ ወይም የቦትዎ ሁኔታ በአስተዳዳሪው ተቀይሯል!**\n"
                                f"• Upgraded Level / Tier: **Tier {effective_tier}**\n"
                                f"• Status: **{status_norm or ('PRO VIP' if is_pro_val else 'Updated')}**"
                            ),
                            "parse_mode": "Markdown",
                        },
                    )
                except Exception as tg_err:
                    logger.debug(f"Status change DM skipped: {tg_err}")

        elif target_bot and data.voice_ai_active is not None:
            await asyncio.to_thread(
                lambda: supabase.table("stores").update({"voice_ai_active": bool(data.voice_ai_active)}).eq("bot_token", target_bot).execute()
            )

        return {
            "status": "success",
            "message": f"Your level is upgraded to Tier {tier_val if tier_val is not None else 'updated'}.",
            "level_upgraded_message": f"Your level is upgraded to Tier {tier_val if tier_val is not None else 'updated'}.",
            "user_id": target_uid,
            "bot_token": target_bot,
            "updated_status": status_norm or ("pro" if is_pro_val else "updated"),
            "plan_tier": tier_val,
        }
    except Exception as e:
        logger.error(f"Admin update status error: {e}")
        return {"status": "error", "message": str(e)}


@app.post("/admin/broadcast")
async def admin_broadcast(data: BroadcastModel, x_admin_password: str | None = Header(None)):
    """Broadcasts announcements to all store owners and known visitors/subscribers seamlessly from the web admin."""
    if not verify_admin_pwd(data.pwd, x_admin_password):
        return {"status": "error", "message": "Unauthorized password"}
    if not supabase:
        return {"status": "error", "message": "Supabase not connected"}
    if not http_client or not TELEGRAM_BOT_TOKEN:
        return {"status": "error", "message": "Telegram bot token or HTTP client unavailable"}

    try:
        target_mode = (data.target or "all").strip().lower()
        recipient_ids: set[str] = set()

        stores_res, subs_res = await asyncio.gather(
            asyncio.to_thread(lambda: supabase.table("stores").select("owner_telegram_id").execute()),
            asyncio.to_thread(lambda: supabase.table("subscriptions").select("user_id, is_pro").execute()),
        )

        # Safely query optional 'visitors' table so missing PGRST205 table never blocks broadcasts
        visitors_data: list[dict] = []
        try:
            vis_res = await asyncio.to_thread(lambda: supabase.table("visitors").select("user_id").execute())
            visitors_data = vis_res.data or []
        except Exception as vis_err:
            err_msg = str(vis_err)
            if "PGRST205" in err_msg or "public.visitors" in err_msg:
                logger.info("ℹ️ Optional 'visitors' table not found in schema cache; collecting recipients from stores, subscriptions, leads & partners.")
            else:
                logger.warning(f"⚠️ Visitors table query warning during broadcast: {vis_err}")

        # Also gather known Telegram user IDs from leads/partners when available as additional reach
        if target_mode in ("all", "visitors", "users"):
            for table_name, col_name in (("leads", "visitor_telegram_id"), ("partners", "partner_id")):
                try:
                    extra_res = await asyncio.to_thread(lambda tbl=table_name, col=col_name: supabase.table(tbl).select(col).execute())
                    for row in (extra_res.data or []):
                        val = str(row.get(col_name) or "").strip()
                        if val.isdigit():
                            recipient_ids.add(val)
                except Exception:
                    pass

        if target_mode in ("all", "owners", "stores"):
            for s in (stores_res.data or []):
                uid_val = str(s.get("owner_telegram_id") or "").strip()
                if uid_val.isdigit():
                    recipient_ids.add(uid_val)

        if target_mode in ("all", "pro", "vip"):
            for sub in (subs_res.data or []):
                if target_mode == "all" or bool(sub.get("is_pro")):
                    uid_val = str(sub.get("user_id") or "").strip()
                    if uid_val.isdigit():
                        recipient_ids.add(uid_val)

        if target_mode in ("all", "visitors", "users"):
            for v in visitors_data:
                uid_val = str(v.get("user_id") or "").strip()
                if uid_val.isdigit():
                    recipient_ids.add(uid_val)

        sent_count = 0
        broadcast_text = (
            f"📢 **NEXA AI OFFICIAL ANNOUNCEMENT**\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{data.message}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"💎 Nexa AI Elite Team"
        )
        for uid in recipient_ids:
            try:
                resp = await http_client.post(
                    f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                    json={
                        "chat_id": int(uid),
                        "text": broadcast_text,
                        "parse_mode": "Markdown",
                    },
                )
                if resp.status_code == 200:
                    sent_count += 1
            except Exception as send_err:
                logger.error(f"Broadcast failed for user {uid}: {send_err}")

        return {"status": "success", "sent": sent_count, "total_targets": len(recipient_ids)}
    except Exception as e:
        logger.error(f"Admin broadcast error: {e}")
        return {"status": "error", "message": str(e)}


@app.post("/admin/record-payout")
async def admin_record_affiliate_payout(data: AffiliatePayoutModel, x_admin_password: str | None = Header(None)):
    if not verify_admin_pwd(data.pwd, x_admin_password):
        return {"status": "error", "message": "Unauthorized password"}
    if not supabase:
        return {"status": "error", "message": "Supabase not connected"}

    try:
        p_res = await asyncio.to_thread(
            lambda: supabase.table("partners").select("*").eq("partner_id", str(data.partner_id)).execute()
        )
        if not p_res.data:
            return {"status": "error", "message": "Partner not found"}

        partner = p_res.data[0]
        prev_paid_out = float(partner.get("paid_out") or 0)
        new_paid_out = prev_paid_out + float(data.amount_paid)

        await asyncio.gather(
            asyncio.to_thread(lambda: supabase.table("partners").update({
                "paid_out": new_paid_out,
            }).eq("partner_id", str(data.partner_id)).execute()),
            asyncio.to_thread(lambda: supabase.table("affiliate_payouts").insert({
                "partner_id": str(data.partner_id),
                "partner_name": partner.get("partner_name", "Partner"),
                "telebirr_number": partner.get("telebirr_number", ""),
                "amount_paid": float(data.amount_paid),
                "reference_note": data.reference_note or "Manual Telebirr Transfer",
            }).execute()),
            asyncio.to_thread(lambda: supabase.table("referrals").update({
                "payout_status": "paid",
            }).eq("partner_id", str(data.partner_id)).eq("payout_status", "pending").execute()),
        )

        if http_client and TELEGRAM_BOT_TOKEN:
            try:
                await http_client.post(
                    f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                    json={
                        "chat_id": int(data.partner_id),
                        "text": (
                            f"💸 **የኮሚሽን ክፍያ ተልኳል! (Affiliate Payout Sent)**\n"
                            f"━━━━━━━━━━━━━━━━━━━━━━\n"
                            f"• የተላከው መጠን: **{float(data.amount_paid):,.2f} ብር**\n"
                            f"• መቀበያ ቴሌብር: `{partner.get('telebirr_number', 'N/A')}`\n"
                            f"• ማስታወሻ / Ref: `{data.reference_note or 'Telebirr Payout'}`\n"
                            f"━━━━━━━━━━━━━━━━━━━━━━\n"
                            f"✨ ከ Nexa AI ጋር አብረው ስለሚሰሩ እናመሰግናለን!"
                        ),
                        "parse_mode": "Markdown",
                    },
                )
            except Exception as tg_err:
                logger.error(f"Payout Telegram notification error: {tg_err}")

        return {"status": "success", "new_paid_out": new_paid_out}
    except Exception as e:
        logger.error(f"Record payout error: {e}")
        return {"status": "error", "message": str(e)}


@app.post("/admin/support-reply")
async def admin_support_reply(data: SupportReplyModel, x_admin_password: str | None = Header(None)):
    """Sends a direct Telegram reply to a support ticket user and marks the ticket resolved without failing on schema/ID quirks."""
    if not verify_admin_pwd(data.pwd, x_admin_password):
        return {"status": "error", "message": "Unauthorized password"}

    clean_reply = (data.reply or "").strip()
    if not clean_reply:
        return {"status": "error", "message": "Reply message cannot be empty"}

    if supabase and data.ticket_id is not None and str(data.ticket_id).strip():
        try:
            await asyncio.to_thread(
                lambda: supabase.table("support_tickets").update({
                    "admin_reply": clean_reply,
                    "status": "resolved",
                }).eq("id", data.ticket_id).execute()
            )
        except Exception as e:
            logger.warning(f"Support reply DB update warning (continuing to send Telegram reply): {e}")

    if not TELEGRAM_BOT_TOKEN:
        return {"status": "error", "message": "Telegram bot token is not configured"}

    client = http_client
    owns_client = False
    if client is None:
        client = httpx.AsyncClient(timeout=15.0)
        owns_client = True

    try:
        reply_msg = (
            f"🎧 **NEXA CUSTOMER SUPPORT REPLY**\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{clean_reply}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"✨ አስተያየትዎ ወይም ጥያቄዎ ተመልሷል። እናመሰግናለን!"
        )
        tg_resp = await client.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            json={
                "chat_id": int(str(data.user_id).strip()),
                "text": reply_msg,
                "parse_mode": "Markdown",
            },
        )
        tg_data = tg_resp.json() if tg_resp.content else {}
        if tg_resp.status_code != 200 or not tg_data.get("ok", True):
            err_desc = tg_data.get("description") or f"Telegram HTTP {tg_resp.status_code}"
            logger.error(f"Support Telegram API error: {err_desc}")
            return {"status": "error", "message": f"Telegram delivery failed: {err_desc}"}
    except Exception as e:
        logger.error(f"Support Telegram notification error: {e}")
        return {"status": "error", "message": str(e)}
    finally:
        if owns_client:
            await client.aclose()

    return {"status": "success", "message": "Support reply sent successfully"}


@app.post("/admin/sync-tier")
async def sync_tier(data: TierSyncModel, x_admin_password: str | None = Header(None)):
    """Upgrades a user's/store's tier, notifies them with 'Your level is upgraded', and returns the upgraded tier details."""
    if not verify_admin_pwd(data.pwd, x_admin_password):
        return {"status": "error", "message": "Unauthorized password"}

    user_id_str = str(data.user_id)
    tier = int(data.plan_tier)
    months = int(data.months or 1)

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(days=30 * months)
    credits = TIER_CONFIG.get(tier, TIER_CONFIG[1])["credits"]

    if supabase:
        try:
            await asyncio.to_thread(
                lambda: supabase.table("stores").update({"plan_tier": tier}).eq("owner_telegram_id", user_id_str).execute()
            )
            await asyncio.to_thread(
                lambda: supabase.table("subscriptions").upsert({
                    "user_id": user_id_str,
                    "is_pro": True,
                    "plan_tier": tier,
                    "trial_expires": expires_at.isoformat(),
                    "credits_remaining": credits,
                }).execute()
            )
        except Exception as e:
            logger.error(f"Sync tier DB error: {e}")
            return {"status": "error", "message": str(e)}

    tier_name = TIER_CONFIG.get(tier, TIER_CONFIG[1])["name"] if tier > 0 else f"Tier {tier}"
    level_upgraded_text = f"Your level is upgraded to {tier_name} (Tier {tier}) for {months} month(s)."

    if TELEGRAM_BOT_TOKEN:
        try:
            tier4_url_block = ""
            if tier >= 4 and supabase:
                try:
                    st_q = await asyncio.to_thread(
                        lambda: supabase.table("stores").select("business_phone, owner_phone, bot_token").eq("owner_telegram_id", user_id_str).limit(1).execute()
                    )
                    if st_q.data:
                        p_val = st_q.data[0].get("business_phone") or st_q.data[0].get("owner_phone") or ""
                        t_val = st_q.data[0].get("bot_token") or ""
                        ex_url = build_merchant_exclusive_call_url(phone=p_val, bot_token=t_val)
                        tier4_url_block = f"\n🔗 **የእርስዎ ብቻ የ Tier 4 Call Link:**\n`{ex_url}`\n"
                except Exception:
                    pass
            alert_text = (
                f"⚡ **Your level is upgraded!**\n"
                f"• Upgraded Tier: **{tier_name} (Tier {tier})**\n"
                f"• Duration: **{months} month(s)**\n"
                f"• Expires: `{expires_at.strftime('%Y-%m-%d %H:%M UTC')}`\n"
                f"{tier4_url_block}\n"
                f"🚀 የ Nexa AI አገልግሎቶች በአዲሱ ደረጃ በሥራ ላይ ውለዋል!"
            )
            async with httpx.AsyncClient(timeout=10.0) as client:
                await client.post(
                    f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                    json={
                        "chat_id": int(user_id_str),
                        "text": alert_text,
                        "parse_mode": "Markdown",
                    },
                )
        except Exception as tg_err:
            logger.error(f"Tier sync Telegram notification error: {tg_err}")

    return {
        "status": "success",
        "message": level_upgraded_text,
        "level_upgraded_message": level_upgraded_text,
        "user_id": user_id_str,
        "plan_tier": tier,
        "tier_name": tier_name,
        "months": months,
    }


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles inline keyboard button callbacks across the Nexa Master Bot."""
    query = update.callback_query
    if not query:
        return
    try:
        await query.answer()
    except Exception:
        pass

    data = query.data or ""

    type_map = {
        "adv_type_retail": "🛍️ ችርቻሮ / ሱቅ / ኢ-ኮሜርስ",
        "adv_type_realestate": "🏡 ሪል እስቴት / ኮንስትራክሽን",
        "adv_type_hospitality": "🍽️ ካፌ / ሬስቶራንት / ሆቴል",
        "adv_type_services": "💼 አገልግሎት / ኤጀንሲ / ቴክ",
        "adv_type_legal": "⚖️ የንግድ ሕጋዊነት (ፈቃድ/ግብር)",
        "adv_type_investor": "💡 ሐሳብ እና ካፒታል አጠቃቀም",
    }

    if data == "business_advice_menu":
        await business_advice_command(update, context)
    elif data == "reset_advice_chat":
        context.user_data.pop("advice_history", None)
        context.user_data["advice_step"] = "mentoring_active"
        await business_advice_command(update, context)
    elif data in type_map:
        chosen_label = type_map.get(data, "ሁሉም የንግድ ዘርፎች")
        await ask_business_situation(update, context, chosen_label)
    elif data in ["buy_pro", "upgrade", "pay"]:
        await upgrade_command(update, context)
    elif data in ["upgrade_tier_1", "tier_pay_1", "tier_1"]:
        await start_tier_upgrade_flow(update, context, 1)
    elif data in ["upgrade_tier_2", "tier_pay_2", "tier_2"]:
        await start_tier_upgrade_flow(update, context, 2)
    elif data in ["upgrade_tier_3", "tier_pay_3", "tier_3"]:
        await start_tier_upgrade_flow(update, context, 3)
    elif data in ["upgrade_tier_4", "tier_pay_4", "tier_4"]:
        await start_tier_upgrade_flow(update, context, 4)
    elif data == "partner_menu":
        await partner_command(update, context)
    elif data == "support_menu":
        await support_command(update, context)
    elif data == "change_partner_phone":
        context.user_data["partner_setup_step"] = "awaiting_telebirr"
        await query.message.reply_text("📞 አዲስ የቴሌብር ስልክ ቁጥርዎን (Telebirr Phone Number) ይጻፉ:")
    elif data.startswith("change_phone_bot_"):
        bot_token = data.replace("change_phone_bot_", "", 1)
        context.user_data["target_bot_token_for_phone"] = bot_token
        await query.message.reply_text("📞 እባክዎ ለአዲሱ መደብር አዲስ የንግድ ስልክ ቁጥር (`09...` ወይም `07...`) ያስገቡ:", parse_mode="Markdown")
    elif data == "start_menu":
        await start_command(update, context)
    elif data == "view_summary":
        await summary_command(update, context)
    elif data == "view_weekly":
        await weekly_summary_command(update, context)
    elif data == "view_my_bots":
        await my_bots_command(update, context)
    elif data == "view_leads":
        await leads_command(update, context)
    elif data == "start_register":
        await register_start(update, context)
    elif data == "upload_receipt":
        await query.message.reply_text("📸 እባክዎ የክፍያ ደረሰኝ ፎቶ (Screenshot) ይላኩ።")
    elif data.startswith("copy_acc_"):
        acc_num = data.replace("copy_acc_", "", 1)
        try:
            await query.answer(text=f"የሂሳብ ቁጥር ተገልብጧል: {acc_num}", show_alert=True)
        except Exception:
            await query.message.reply_text(f"📋 የሂሳብ ቁጥር: `{acc_num}`", parse_mode="Markdown")
    elif data.startswith("copy_url_alert_"):
        msg_text = (query.message.text or "") if query.message else ""
        url_match = re.search(r"https?://\S+", msg_text)
        target_url = url_match.group(0).strip("`*") if url_match else ""
        alert_msg = f"📋 ሊንክ: {target_url}" if target_url else "📋 ሊንኩን በመልዕክቱ ውስጥ በመጫን ይቅዱ።"
        try:
            await query.answer(text=alert_msg[:200], show_alert=True)
        except Exception:
            if query.message:
                await query.message.reply_text(alert_msg)
    elif data.startswith("select_lead_bot_"):
        bot_token = data.replace("select_lead_bot_", "", 1)
        store_name = "Selected Store"
        if supabase:
            try:
                res = await asyncio.to_thread(
                    lambda bt=bot_token: supabase.table("stores").select("store_name").eq("bot_token", bt).execute()
                )
                if res.data:
                    store_name = res.data[0].get("store_name", "Selected Store")
            except Exception:
                pass
        await show_store_leads_and_analytics(query.message, bot_token, store_name)


async def handle_receipt_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    order = None

    if supabase:
        try:
            res = await asyncio.to_thread(
                lambda: supabase.table("pending_orders").select("*").eq("user_id", str(user_id)).execute()
            )
            if res.data:
                order = res.data[0]
        except Exception as e:
            logger.error(f"Fetch pending order error: {e}")

    if not order:
        await update.effective_message.reply_text("❌ ምንም ንቁ ትዕዛዝ አልተገኘም። መጀመሪያ /upgrade ወይም /pay ይጠቀሙ።")
        return

    photo_file = await update.message.photo[-1].get_file()
    image_bytes = await photo_file.download_as_bytearray()
    b64_image = base64.b64encode(bytes(image_bytes)).decode("utf-8")

    expected_amount_str = order["amount"]
    expected_payer_name = order.get("payer_name", "")
    expected_payer_phone = order.get("payer_phone", "")

    parsed_result = {"valid": False, "reference_id": None, "detected_amount": None, "detected_name": None, "detected_phone": None}

    if _has_any_llm_key():
        prompt = (
            "Analyze this Ethiopian bank or Telebirr payment receipt image with 100% strict accuracy. Extract:\n"
            "1. Transaction Reference ID or Confirmation Code (string)\n"
            "2. Total Amount in ETB transferred (number or string without commas)\n"
            "3. Sender or Payer Name if visible (string or null)\n"
            "4. Sender Phone Number if visible (string or null)\n"
            "Return strictly valid JSON format: "
            '{"valid": true/false, "reference_id": "string", "detected_amount": "string", "detected_name": "string", "detected_phone": "string"}'
        )
        parsed_result = await analyze_receipt_vision_gemini_with_groq_fallback(b64_image=b64_image, prompt=prompt)

    ref_id = parsed_result.get("reference_id")
    detected_amount_str = str(parsed_result.get("detected_amount", ""))

    if ref_id and supabase:
        try:
            dup_check = await asyncio.to_thread(
                lambda: supabase.table("processed_receipts").select("*").eq("reference_id", ref_id).execute()
            )
            if dup_check.data:
                await update.effective_message.reply_text(
                    "⚠️ **ይህ የክፍያ ደረሰኝ (Screenshot / Reference ID) ከዚህ በፊት ጥቅም ላይ ውሏል!**\n\n"
                    "እባክዎ አዲስ እና ትክክለኛ የክፍያ ደረሰኝ Screenshot በድጋሚ ይላኩ።"
                )
                return
        except Exception as dup_err:
            logger.error(f"Duplicate receipt check error: {dup_err}")

    try:
        clean_expected = float(expected_amount_str.replace(",", "").replace("ብር", "").strip())
        clean_detected = float(detected_amount_str.replace(",", "").replace("ብር", "").strip())
        amount_matches = abs(clean_expected - clean_detected) < 1.0
    except Exception:
        amount_matches = False

    if parsed_result.get("valid") and amount_matches and ref_id:
        if supabase:
            try:
                store_tier = 1
                s_res = await asyncio.to_thread(lambda: supabase.table("stores").select("plan_tier").eq("owner_telegram_id", str(user_id)).limit(1).execute())
                if s_res.data:
                    store_tier = int(s_res.data[0].get("plan_tier") or 1)

                expires_at = datetime.now(timezone.utc) + timedelta(days=30)
                await asyncio.to_thread(lambda: supabase.table("processed_receipts").insert({
                    "user_id": str(user_id),
                    "order_id": order["order_id"],
                    "reference_id": ref_id,
                    "amount": expected_amount_str,
                    "channel": order["channel"],
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }).execute())
                await asyncio.to_thread(lambda: supabase.table("subscriptions").upsert({
                    "user_id": str(user_id),
                    "is_pro": True,
                    "plan_tier": store_tier,
                    "credits_remaining": 999999,
                    "trial_expires": expires_at.isoformat(),
                }).execute())
                await asyncio.to_thread(lambda: supabase.table("pending_orders").delete().eq("user_id", str(user_id)).execute())

                await record_affiliate_commission_and_revenue(
                    user_id=str(user_id),
                    amount_etb=float(expected_amount_str),
                    plan_tier=store_tier,
                    order_id=order["order_id"],
                    channel=order.get("destination_code", "TELEBIRR"),
                    reference_id=ref_id,
                    bot_instance=context.bot,
                )
            except Exception as e:
                logger.error(f"DB Error: {e}")

        appreciation_msg = (
            f"🎉 **ክፍያዎ በተሳካ ሁኔታ ተረጋግጧል! እናመሰግናለን!** ⭐🇪🇹\n\n"
            f"✨ ሠላም **{expected_payer_name}**! ንግድዎ በብቃት እንዲቀጥል Nexa AI ከጎንዎ አብሮለታል። "
            f"አሁን ሁሉም ፕሪሚየም አገልግሎቶች ሙሉ በሙሉ ተከፍተዋል!\n\n"
            f"• የግብይት ማረጋገጫ ቁጥር: `{ref_id}`\n"
            f"🚀 ቦቶችዎ ያለ ምንም ገደብ በሥራ ላይ ይገኛሉ!"
        )
        await update.effective_message.reply_text(appreciation_msg, parse_mode="Markdown")
    else:
        if supabase:
            try:
                store_tier = 1
                s_res = await asyncio.to_thread(lambda: supabase.table("stores").select("plan_tier").eq("owner_telegram_id", str(user_id)).limit(1).execute())
                if s_res.data:
                    store_tier = int(s_res.data[0].get("plan_tier") or 1)

                await asyncio.to_thread(lambda: supabase.table("manual_review_queue").insert({
                    "user_id": str(user_id),
                    "order_id": order["order_id"],
                    "payer_name": expected_payer_name,
                    "payer_phone": expected_payer_phone,
                    "expected_amount": float(expected_amount_str),
                    "detected_amount": float(detected_amount_str) if detected_amount_str else 0,
                    "reference_id": ref_id or "MISMATCH",
                    "screenshot_file_id": update.message.photo[-1].file_id,
                    "plan_tier": store_tier,
                    "status": "pending",
                }).execute())
            except Exception as q_err:
                logger.error(f"Manual queue insert error: {q_err}")

        if ADMIN_TELEGRAM_ID:
            try:
                await context.bot.forward_message(chat_id=ADMIN_TELEGRAM_ID, from_chat_id=update.effective_chat.id, message_id=update.message.message_id)
            except Exception:
                pass
        frustration_fix_text = (
            "⚠️ **የክፍያ ማረጋገጫው በራስ-ሰር ሊመሳሰል አልቻለም።**\n\n"
            "💡 ደረሰኝዎ ወደ Nexa Web Admin Dashboard ተልቋል። አስተዳዳሪው በአጭር ጊዜ ውስጥ አረጋግጦ አካውንትዎን ያጸድቅልዎታል!"
        )
        await update.effective_message.reply_text(frustration_fix_text, parse_mode="Markdown")


async def handle_master_voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    voice = update.effective_message.voice
    if not voice or not TELEGRAM_BOT_TOKEN:
        return
    await update.effective_message.reply_chat_action("typing")
    transcribed_text = await transcribe_telegram_voice(TELEGRAM_BOT_TOKEN, voice.file_id)
    if not transcribed_text:
        await update.effective_message.reply_text("⚠️ የድምጽ መልዕክትዎን መተርጎም አልተቻለም። እባክዎ በጽሑፍ ይጻፉ ወይም እንደገና ይሞክሩ።")
        return
    await update.effective_message.reply_text(f"🎙️ *የተተረጎመ ድምጽ:* _{transcribed_text}_", parse_mode="Markdown")
    await handle_master_message(update, context, override_text=transcribed_text)


async def handle_master_message(update: Update, context: ContextTypes.DEFAULT_TYPE, override_text: str | None = None):
    user_text = override_text if override_text is not None else (update.effective_message.text if update.effective_message else "")
    if not user_text:
        return

    # 1. Nexa Elite Business Advisor Continuous Chat Flow
    advice_step = context.user_data.get("advice_step")
    if advice_step == "awaiting_business_type":
        await ask_business_situation(update, context, user_text.strip())
        return
    elif advice_step in ["awaiting_situation", "mentoring_active"] and not user_text.startswith("/"):
        await generate_professor_economic_advice(update, context, user_text.strip())
        return

    # 2. Support Ticket Flow
    support_step = context.user_data.get("support_ticket_step")
    if support_step == "awaiting_ticket_message":
        ticket_msg = user_text.strip()
        context.user_data.pop("support_ticket_step", None)
        user_obj = update.effective_user
        user_id = user_obj.id
        username_str = f"@{user_obj.username}" if user_obj.username else "No Username"
        full_name_str = f"{user_obj.first_name or ''} {user_obj.last_name or ''}".strip() or f"User {user_id}"

        if supabase:
            try:
                await asyncio.to_thread(
                    lambda: supabase.table("support_tickets").insert({
                        "user_id": str(user_id),
                        "username": username_str,
                        "full_name": full_name_str,
                        "message": ticket_msg,
                        "status": "open",
                        "created_at": datetime.now(timezone.utc).isoformat(),
                    }).execute()
                )
            except Exception as e:
                logger.error(f"Support ticket insert error: {e}")

        if ADMIN_TELEGRAM_ID:
            try:
                await context.bot.send_message(
                    chat_id=int(ADMIN_TELEGRAM_ID),
                    text=(
                        f"🎧 **NEW SUPPORT TICKET**\n\n"
                        f"• Sender: **{full_name_str}** ({username_str})\n"
                        f"• Telegram ID: `{user_id}`\n"
                        f"• Question: {ticket_msg}"
                    ),
                    parse_mode="Markdown",
                )
            except Exception:
                pass

        await update.effective_message.reply_text(
            "✅ **የድጋፍ ቲኬትዎ (Support Ticket) በተሳካ ሁኔታ ተልኳል!**\n\n"
            "የአስተዳደር ቡድናችን መልእክትዎን ተቀብሏል። በአጭር ጊዜ ውስጥ ምላሽ እንሰጥዎታለን። እናመሰግናለን!"
        )
        return

    # 3. Partner Setup Flow
    partner_setup_step = context.user_data.get("partner_setup_step")
    if partner_setup_step == "awaiting_telebirr":
        telebirr_phone = user_text.strip()
        context.user_data.pop("partner_setup_step", None)
        user_obj = update.effective_user
        user_id = user_obj.id
        user_name = f"{user_obj.first_name or ''} {user_obj.last_name or ''}".strip() or "Partner"
        tg_username = f"@{user_obj.username}" if user_obj.username else "No Username"

        if supabase:
            try:
                await asyncio.to_thread(
                    lambda: supabase.table("partners").upsert({
                        "partner_id": str(user_id),
                        "partner_name": user_name,
                        "telegram_username": tg_username,
                        "telebirr_number": telebirr_phone,
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    }, on_conflict="partner_id").execute()
                )
            except Exception as e:
                logger.error(f"Partner upsert error: {e}")

        bot_username = context.bot.username or "nexa_bot"
        ref_link = f"https://t.me/{bot_username}?start=ref_{user_id}"

        success_msg = (
            f"✅ **እንኳን ደስ አለዎት! አሁን ኦፊሴላዊ የ Nexa Partner (Affiliate) ነዎት!**\n\n"
            f"📞 የተመዘገበ የቴሌብር ቁጥር: `{telebirr_phone}`\n"
            f"💰 ኮሚሽን: ማንኛውም ሰው በእርስዎ ሊንክ ገብቶ ሲመዝገብ ከክፍያው **1/4 (25%)** በቀጥታ ወደ እርስዎ ይገባል።\n\n"
            f"🔗 **የእርስዎ ልዩ የማስታወቂያ ማገናኛ (Referral Link — ለመቅዳት ይጫኑ):**\n"
            f"`{ref_link}`"
        )
        await update.effective_message.reply_text(success_msg, reply_markup=build_copy_url_keyboard(ref_link), parse_mode="Markdown")
        return

    # 4. Payment Verification Flow
    payment_step = context.user_data.get("payment_step")
    if payment_step == "awaiting_payer_name":
        context.user_data["payer_name"] = user_text.strip()
        context.user_data["payment_step"] = "awaiting_payer_phone"
        await update.effective_message.reply_text(
            "📞 አሁን ደግሞ የቴሌብር ስልክ ቁጥርዎን (Telebirr Phone Number) ያስገቡ (ለምሳሌ: 09... ወይም 07...):",
            parse_mode="Markdown",
        )
        return
    elif payment_step == "awaiting_payer_phone":
        phone = user_text.strip()
        context.user_data["payer_phone"] = phone
        context.user_data.pop("payment_step", None)

        user_id = update.effective_user.id
        owner_id = str(user_id)
        tier_num = context.user_data.get("selected_tier", 1)
        payer_name = context.user_data.get("payer_name", "Valued Customer")

        store_name = "Nexa Store"
        if supabase:
            try:
                store_res = await asyncio.to_thread(
                    lambda: supabase.table("stores").select("store_name").eq("owner_telegram_id", owner_id).order("created_at", desc=True).limit(1).execute()
                )
                if store_res.data:
                    store_name = store_res.data[0].get("store_name", "Nexa Store")
            except Exception as e:
                logger.error(f"Store fetch error: {e}")

        tier_info = TIER_CONFIG.get(tier_num, TIER_CONFIG[1])
        base_price = tier_info["price"]
        exact_amount_etb = random.randint(base_price, base_price + 100)

        partner_id = None
        if supabase:
            try:
                ref_res = await asyncio.to_thread(
                    lambda: supabase.table("referrals").select("partner_id").eq("referred_user_id", owner_id).execute()
                )
                if ref_res.data:
                    partner_id = ref_res.data[0]["partner_id"]
            except Exception as e:
                logger.error(f"Referral check error: {e}")

        channel_name, masked_account, _, channel_code = await select_optimal_payout_destination(exact_amount_etb, partner_id=partner_id)
        order_id = f"NEXA-SECURE-{random.randint(1000, 9999)}"

        if supabase:
            try:
                await asyncio.to_thread(
                    lambda: supabase.table("pending_orders").upsert({
                        "user_id": owner_id,
                        "order_id": order_id,
                        "amount": str(exact_amount_etb),
                        "channel": channel_name,
                        "destination_code": channel_code,
                        "payer_name": payer_name,
                        "payer_phone": phone,
                        "status": "pending_payment",
                    }, on_conflict="user_id").execute()
                )
                await asyncio.to_thread(
                    lambda: supabase.table("stores").update({"plan_tier": tier_num}).eq("owner_telegram_id", owner_id).execute()
                )
            except Exception as e:
                logger.error(f"Pending order save error: {e}")

        partner_note = "⭐ (በአጋር/Affiliate ማስታወቂያ በኩል የተደረገ ክፍያ)" if partner_id else ""
        invoice_text = (
            f"💳 **የቴሌብር ክፍያ ዝርዝር — {tier_info['name']} ({store_name})** {partner_note}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"👤 ከፋይ: {payer_name} | 📞 `{phone}`\n"
            f"• የሚከፈለው ትክክለኛ መጠን: **{exact_amount_etb:,} ብር**\n"
            f"• የክፍያ መቀበያ ቁጥር: `{masked_account}`\n"
            f"• የደረሰኝ ቁጥር: {order_id}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"📌 **ምን ማድረግ ይኖርብዎታል?**\n"
            f"1. በስልክዎ የቴሌብር መተግበሪያ በመጠቀም ከላይ ወደተጠቀሰው ቁጥር `{masked_account}` ትክክለኛውን `{exact_amount_etb:,} ብር` ያስተላልፉ።\n"
            f"2. ክፍያውን ከፈጸሙ በኋላ የሚደርሰውን የቴሌብር SMS ማረጋገጫ (Screenshot) እዚህ ይላኩ።\n"
            f"3. የ AI-OCR ሲስተሙ ስምዎን፣ ስልክ ቁጥርዎን እና የትራንዛክሽን መጠንዎን አረጋግጦ አካውንትዎን ወዲያውኑ ይከፍትልዎታል።"
        )

        keyboard = [
            [InlineKeyboardButton(f"📋 ቁጥር ቅዳ: {masked_account}", callback_data=f"copy_acc_{masked_account}")],
            [InlineKeyboardButton("✅ ከፍያለሁ — ደረሰኝ ጫን", callback_data="upload_receipt")],
        ]

        await update.effective_message.reply_text(invoice_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
        return

    if user_text.startswith("/"):
        return

    # 5. Registered Phone Number AI Query Interceptor
    phone_candidates = re.findall(r"(?:\+251[79]\d{8}|0[79]\d{8})", user_text.replace(" ", ""))
    if phone_candidates:
        matched_stores = await lookup_registered_phone_stores(phone_candidates[0])
        if matched_stores:
            await update.effective_message.reply_chat_action("typing")
            ai_phone_answer = await answer_registered_phone_with_ai(
                raw_phone=phone_candidates[0],
                user_question=user_text,
                customer_lang="amharic",
            )
            await update.effective_message.reply_text(ai_phone_answer, parse_mode="Markdown")
            return

    # 6. Full AI Text Answering & Universal Nexa Guidance Engine
    user_id_str = str(update.effective_user.id)
    user_store_context = ""
    if supabase:
        try:
            u_stores = await asyncio.to_thread(
                lambda: supabase.table("stores")
                .select("store_name, plan_tier, business_phone, owner_phone, voice_ai_active")
                .eq("owner_telegram_id", user_id_str)
                .execute()
            )
            if u_stores.data:
                lines = []
                for st in u_stores.data[:5]:
                    ph = st.get("business_phone") or st.get("owner_phone") or "Not set"
                    lines.append(
                        f"- {st.get('store_name', 'Store')} (Tier {st.get('plan_tier', 1)}, Phone: {ph}, Voice: {st.get('voice_ai_active', True)})"
                    )
                user_store_context = "User's Registered Nexa Bots:\n" + "\n".join(lines)
        except Exception as st_err:
            logger.debug(f"User store context lookup skipped: {st_err}")

    master_ai_prompt = f"""
    You are Nexa AI — the intelligent Master Assistant, Business Mentor, and Platform Guide for the Nexa AI Commerce Platform.
    Your job is to answer ANY text question the user asks (business strategy, marketing, pricing, sales, legal/licensing/tax guidance, product ideas, technology, or general questions) AND guide them clearly on how to use every Nexa bot feature and command whenever helpful.

    Nexa Bot Commands & Capabilities You Know Completely:
    - /start : Main menu, subscription/trial status, and quick buttons.
    - /advice : Interactive Business & Strategy Chat Advisor (any sector, pricing, growth, legal compliance, capital).
    - /register : Step-by-step wizard (6 steps + phone) to create & connect a new AI sales/support bot with a @BotFather token.
    - /mybots : View registered bots, plan tiers, phone numbers, voice status, and Tier 4 exclusive call links.
    - /leads : View customer leads, phone numbers, timestamps, and one-by-one conversation logs.
    - /summary & /weekly_summary : View visitor counts, subscriptions, and weekly performance summaries.
    - /update : Update a store's catalog/inventory text directly (`/update <new catalog>`).
    - /setphone : Register or update a business phone number (`09...` or `07...`).
    - /stopvoice & /startvoice : Pause or resume Tier 4 AI Voice Concierge.
    - /upgrade or /pay : Upgrade plan across Tier 1 (1,000 ETB), Tier 2 (2,500 ETB), Tier 3 (5,000 ETB), and Tier 4 Foreign Client English Voice Concierge (7,000 ETB), then upload Telebirr receipt screenshot for AI-OCR or manual review.
    - /partner : Join the 25% (1/4) referral commission affiliate program and get your referral link.
    - /support : Open a support ticket directly to the Nexa team.
    - /audit : Run self-healing webhook & store configuration diagnostic.

    {user_store_context}

    Response Rules:
    - Write in clear, natural, helpful, grammatically accurate Ethiopian Amharic (or match the user's language if they write in clear English).
    - First directly and thoughtfully answer what the user asked using AI reasoning.
    - Then provide clear, practical guidance on the exact Nexa commands or next steps that help them achieve their goal.
    - Never use awkward machine-translated words, English filler in Amharic replies, or meta-commentary about AI techniques.
    """

    await update.effective_message.reply_chat_action("typing")
    ai_answer = "ሰላም! ጥያቄዎን ተቀብያለሁ — ስለ ንግድ፣ ስትራቴጂ፣ ህጋዊ አሰራር ወይም ስለ ቦት አጠቃቀም በቀጥታ መጠየቅ ይችላሉ። ለመጀመር /advice ወይም /register ይጠቀሙ።"
    if _has_any_llm_key():
        try:
            raw_ai_answer = await generate_ai_text(
                prompt=user_text.strip(),
                system_instruction=master_ai_prompt,
                temperature=0.6,
                max_output_tokens=900,
            )
            ai_answer = await self_verify_and_polish_reply(
                draft_reply=raw_ai_answer,
                user_question=user_text.strip(),
                store_name="Nexa AI Master Bot",
                inventory_data=master_ai_prompt[:1500],
                customer_lang="amharic",
            )
        except Exception as master_ai_err:
            logger.error(f"Master AI text answer error: {master_ai_err}")

    guide_keyboard = [
        [InlineKeyboardButton("⚡ የንግድ ቻት አማካሪ (/advice)", callback_data="business_advice_menu"),
         InlineKeyboardButton("🤖 ቦት ፍጠር (/register)", callback_data="start_register")],
        [InlineKeyboardButton("📱 ቦቶቼን አሳይ (/mybots)", callback_data="view_my_bots"),
         InlineKeyboardButton("🚀 ዕቅድ አሻሽል (/pay)", callback_data="buy_pro")],
    ]
    await update.effective_message.reply_text(
        ai_answer,
        reply_markup=InlineKeyboardMarkup(guide_keyboard),
        parse_mode="Markdown",
    )
    intent_result = {"intent": "general", "reply": "ሰላም! የንግድ እና የስትራቴጂ ቻት አማካሪ ለማግኘት /advice፣ ቦቶቻችሁን ለማስተዳደር /mybots፣ ወይም አዲስ ቦት ለመፍጠር /register የሚለውን ይጫኑ።"}
    if _has_any_llm_key():
        try:
            raw_intent_json = await generate_ai_text(
                prompt=user_text,
                system_instruction=system_prompt,
                temperature=0.3,
                max_output_tokens=400,
                json_mode=True,
            )
            intent_result = json.loads(raw_intent_json)
        except Exception as e:
            logger.error(f"Master message intent error: {e}")

    intent = intent_result.get("intent")
    if intent == "advice":
        await generate_professor_economic_advice(update, context, user_text.strip())
    elif intent == "mybots":
        await my_bots_command(update, context)
    elif intent == "leads":
        await leads_command(update, context)
    elif intent == "summary":
        await summary_command(update, context)
    elif intent == "weekly":
        await weekly_summary_command(update, context)
    elif intent == "support":
        await support_command(update, context)
    elif intent == "register":
        await update.effective_message.reply_text("አዲስ ቦት ለመፍጠር /register የሚለውን ይጠቀሙ።")
    elif intent == "upgrade":
        await upgrade_command(update, context)
    elif intent == "partner":
        await partner_command(update, context)
    elif intent == "setphone":
        await setphone_command(update, context)
    else:
        await update.effective_message.reply_text(intent_result.get("reply", "ሰላም! ምን ልረዳዎ እችላለሁ? የንግድ ቻት አማካሪ ለማግኘት /advice ወይም ቦቶቻችሁን ለማየት /mybots ይጠቀሙ።"))


if telegram_app:
    conv_handler = ConversationHandler(
        entry_points=[
            CommandHandler("register", register_start),
            CallbackQueryHandler(register_start, pattern="^start_register$"),
            CommandHandler("setphone", setphone_command),
        ],
        states={
            STORE_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_store_name)],
            INDUSTRY: [
                CallbackQueryHandler(receive_industry, pattern="^ind_"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_industry),
            ],
            UI_THEME: [
                CallbackQueryHandler(receive_ui_theme, pattern="^theme_"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_ui_theme),
            ],
            PLAN_TIER: [
                CallbackQueryHandler(receive_plan_tier, pattern="^tier_"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_plan_tier),
            ],
            INVENTORY: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_inventory)],
            BOT_TOKEN: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_bot_token)],
            STORE_PHONE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_store_phone)],
            CHANGE_PHONE: [
                CallbackQueryHandler(select_phone_bot_callback, pattern="^change_phone_bot_"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_updated_phone),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel_registration)],
        per_message=False,
    )

    telegram_app.add_handler(CommandHandler("start", start_command))
    telegram_app.add_handler(CommandHandler("advice", business_advice_command))
    telegram_app.add_handler(CommandHandler("support", support_command))
    telegram_app.add_handler(CommandHandler("partner", partner_command))
    telegram_app.add_handler(CommandHandler("upgrade", upgrade_command))
    telegram_app.add_handler(CommandHandler("pay", upgrade_command))
    telegram_app.add_handler(CommandHandler("leads", leads_command))
    telegram_app.add_handler(CommandHandler("update", update_command))
    telegram_app.add_handler(CommandHandler("audit", audit_command))
    telegram_app.add_handler(CommandHandler("summary", summary_command))
    telegram_app.add_handler(CommandHandler("weekly_summary", weekly_summary_command))
    telegram_app.add_handler(CommandHandler("mybots", my_bots_command))
    telegram_app.add_handler(CommandHandler("stopvoice", stop_voice_command))
    telegram_app.add_handler(CommandHandler("startvoice", start_voice_command))
    telegram_app.add_handler(conv_handler)
    telegram_app.add_handler(CallbackQueryHandler(button_handler))
    telegram_app.add_handler(MessageHandler((filters.PHOTO | filters.VIDEO) & filters.CaptionRegex(r"^/addmedia"), handle_media_upload))
    telegram_app.add_handler(MessageHandler(filters.PHOTO, handle_receipt_photo))
    telegram_app.add_handler(MessageHandler(filters.VOICE, handle_master_voice))
    telegram_app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_master_message))

    async def _telegram_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
        logger.error(f"Telegram bot update error: {context.error}", exc_info=context.error)

    telegram_app.add_error_handler(_telegram_error_handler)


@app.on_event("startup")
async def startup_event():
    global http_client
    if http_client is None:
        http_client = httpx.AsyncClient(timeout=25.0)
    if telegram_app:
        await telegram_app.initialize()
        await telegram_app.start()
        if RENDER_EXTERNAL_URL:
            await telegram_app.bot.set_webhook(url=f"{RENDER_EXTERNAL_URL}/webhook", secret_token=TELEGRAM_WEBHOOK_SECRET or None)

    asyncio.create_task(run_ai_system_audit_and_heal())


@app.on_event("shutdown")
async def shutdown_event():
    if telegram_app:
        await telegram_app.stop()
        await telegram_app.shutdown()
    if http_client:
        await http_client.aclose()


@app.post("/webhook")
async def telegram_webhook(request: Request, x_telegram_bot_api_secret_token: str | None = Header(None)):
    """Enforces strict Telegram Webhook Secret verification to block unauthorized webhook spoofing."""
    if not TELEGRAM_WEBHOOK_SECRET or not x_telegram_bot_api_secret_token:
        logger.warning("⚠️ Blocked Telegram webhook call missing secret token!")
        raise HTTPException(status_code=403, detail="Missing Telegram Webhook Secret Token")
    if not hmac.compare_digest(x_telegram_bot_api_secret_token.encode("utf-8"), TELEGRAM_WEBHOOK_SECRET.encode("utf-8")):
        logger.warning("⚠️ Blocked unauthorized Telegram webhook call with invalid secret token!")
        raise HTTPException(status_code=403, detail="Invalid Telegram Webhook Secret Token")

    if not telegram_app:
        raise HTTPException(status_code=503, detail="Telegram bot is not configured")

    update = Update.de_json(await request.json(), telegram_app.bot)
    await telegram_app.process_update(update)
    return {"status": "ok"}


@app.post("/tenant-webhook/{bot_token}")
async def tenant_bot_webhook(bot_token: str, request: Request):
    data = await request.json()

    message = data.get("message", {})
    chat_obj = message.get("chat", {})
    chat_id = chat_obj.get("id")
    user_text = message.get("text", "")
    voice_obj = message.get("voice")

    user_obj = message.get("from", {})
    full_name = f"{user_obj.get('first_name', '')} {user_obj.get('last_name', '')}".strip()
    if not full_name:
        full_name = f"{chat_obj.get('first_name', '')} {chat_obj.get('last_name', '')}".strip()
    username = user_obj.get("username") or chat_obj.get("username")
    if full_name and username:
        visitor_name = f"{full_name} (@{username})"
    elif full_name:
        visitor_name = full_name
    elif username:
        visitor_name = f"@{username}"
    else:
        visitor_name = f"User {chat_id}"

    if not chat_id:
        return {"ok": True}

    if not user_text and voice_obj and voice_obj.get("file_id"):
        if http_client:
            asyncio.create_task(http_client.post(
                f"https://api.telegram.org/bot{bot_token}/sendChatAction",
                json={"chat_id": chat_id, "action": "typing"},
            ))
        user_text = await transcribe_telegram_voice(bot_token, voice_obj["file_id"])
        if not user_text:
            if http_client:
                await http_client.post(f"https://api.telegram.org/bot{bot_token}/sendMessage", json={
                    "chat_id": chat_id,
                    "text": "⚠️ የድምጽ መልዕክትዎን መተርጎም አልተቻለም። እባክዎ በጽሑፍ ይጻፉ።",
                })
            return {"ok": True}

    if not user_text:
        return {"ok": True}

    store = None
    if supabase:
        try:
            res = await asyncio.to_thread(lambda: supabase.table("stores").select("*").eq("bot_token", bot_token).execute())
            if res.data:
                store = res.data[0]
        except Exception as e:
            logger.error(f"Tenant store fetch error: {e}")

    if not store:
        if http_client:
            await http_client.post(f"https://api.telegram.org/bot{bot_token}/sendMessage", json={
                "chat_id": chat_id,
                "text": "⚠️ Store configuration not found or inactive.",
            })
        return {"ok": True}

    owner_id = store.get("owner_telegram_id")
    if owner_id:
        try:
            is_active = await verify_active_access(int(owner_id))
            if not is_active:
                if http_client:
                    await http_client.post(f"https://api.telegram.org/bot{bot_token}/sendMessage", json={
                        "chat_id": chat_id,
                        "text": "⚠️ **የዚህ መደብር የነጻ ሙከራ ጊዜ (3 Days Trial) አልቋል እንዲሁም ክፍያ አልተፈጸመም።** ባለቤቱ አባልነቱን እስከሚያሻሽል ድረስ የ AI አገልግሎቱ ጊዜያዊ ቆሟል።",
                    })
                return {"ok": True}
        except Exception as sub_check_err:
            logger.error(f"Tenant trial check error: {sub_check_err}")

    if supabase:
        async def _record_visitor_and_lead():
            try:
                await asyncio.gather(
                    asyncio.to_thread(lambda: supabase.table("tenant_visitors").upsert({
                        "bot_token": bot_token,
                        "chat_id": str(chat_id),
                        "created_at": datetime.now(timezone.utc).isoformat(),
                    }, on_conflict="bot_token,chat_id").execute()),
                    asyncio.to_thread(lambda: supabase.table("leads").upsert({
                        "bot_token": bot_token,
                        "visitor_telegram_id": str(chat_id),
                        "visitor_name": visitor_name,
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    }, on_conflict="bot_token,visitor_telegram_id").execute()),
                )
            except Exception as e:
                logger.error(f"Visitor/Lead record error: {e}")

        task = asyncio.create_task(_record_visitor_and_lead())
        task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)

    if user_text == "/start":
        if supabase:
            asyncio.create_task(asyncio.to_thread(lambda: supabase.table("customer_languages").upsert({
                "chat_id": str(chat_id),
                "bot_token": bot_token,
                "language": "amharic",
            }, on_conflict="chat_id,bot_token").execute()))

        ui_theme = store.get("ui_theme", "executive")
        theme_intros = {
            "energetic": "🚀 በደስታ ተቀብለናል! ዛሬ ምን እንድንሰራሎት ይፈልጋሉ?",
            "friendly": "👋 ሰላም! እንኳን ደህና መጡ። በምን እንተባበር?",
            "executive": "💼 እንኳን ወደ ቪአይፒ የውሳኔ ማዕከል በደህና መጡ።",
            "sales": "🎯 ምርጥ ምርጫዎችን እና ቅናሾችን ለማግኘት ዝግጁ ነን!",
            "minimalist": "🎯 ሰላም! በምን ልረዳዎ እችላለሁ?",
        }

        registered_phone = store.get("business_phone") or store.get("owner_phone") or ""
        phone_line = f"\n📞 የተመዘገበ የንግድ ስልክ: `{registered_phone}` (የ AI ምላሽ በቀጥታ ማግኘት ይችላሉ)" if registered_phone else ""

        direct_welcome = (
            f"{theme_intros.get(ui_theme, 'ሰላም!')} እንኳን ወደ **{store.get('store_name')}** በደህና መጡ!{phone_line}\n\n"
            f"እቃዎቻችንን፣ ዋጋዎቻችንን ወይም አገልግሎቶቻችንን ከታች በመጻፍ ወይም በድምጽ (Voice Note) መጠየቅ ይችላሉ። ፎቶ ወይም ቪዲዮ ማየት ከፈለጉ መጠየቅ ይችላሉ!"
        )
        if http_client:
            await http_client.post(f"https://api.telegram.org/bot{bot_token}/sendMessage", json={
                "chat_id": chat_id,
                "text": direct_welcome,
                "parse_mode": "Markdown",
            })
        return {"ok": True}

    customer_lang = "amharic"
    history_messages = []
    available_tags = []
    if supabase:
        try:
            lang_res, hist_res, media_res = await asyncio.gather(
                asyncio.to_thread(lambda: supabase.table("customer_languages").select("language").eq("chat_id", str(chat_id)).eq("bot_token", bot_token).execute()),
                asyncio.to_thread(lambda: supabase.table("chat_history").select("role, content").eq("chat_id", str(chat_id)).eq("bot_token", bot_token).order("created_at", desc=True).limit(6).execute()),
                asyncio.to_thread(lambda: supabase.table("property_media").select("item_tag, caption").eq("bot_token", bot_token).execute()),
            )
            if lang_res.data:
                customer_lang = lang_res.data[0]["language"]
            if hist_res.data:
                history_messages = list(reversed(hist_res.data))
            if media_res.data:
                available_tags = list({f"{m['item_tag']} ({m.get('caption', '')})" for m in media_res.data})
        except Exception:
            pass

    payload = {
        "chat_id": chat_id,
        "user_text": user_text,
        "bot_token": bot_token,
        "visitor_name": visitor_name,
        "store_name": store.get("store_name", "Our Business"),
        "inventory_data": store.get("inventory_data", ""),
        "owner_telegram_id": store.get("owner_telegram_id"),
        "customer_lang": customer_lang,
        "ui_theme": store.get("ui_theme", "executive"),
        "history_messages": history_messages,
        "available_tags": available_tags,
        "plan_tier": store.get("plan_tier", 1),
        "business_phone": store.get("business_phone") or store.get("owner_phone") or "",
    }

    return await store_chat_webhook(payload)


# -------------------------------------------------------------------
# One-by-One AI Conversation Structuring & Supabase Sync
# -------------------------------------------------------------------
async def analyze_and_upsert_lead(
    bot_token: str,
    chat_id: str,
    visitor_name: str,
    user_text: str,
    history_messages: list,
    inventory_data: str,
):
    if not supabase or not _has_any_llm_key():
        return

    convo_text = "\n".join([f"{m['role']}: {m['content']}" for m in history_messages[-5:]])
    convo_text += f"\nuser: {user_text}"

    analysis_prompt = f"""
    Analyze this customer conversation one-by-one for a business store and extract structured lead intelligence.
    Store Catalog Reference: {inventory_data[:1200]}

    Conversation:
    {convo_text}

    Return strictly valid JSON with these exact keys:
    {{
        "customer_name": "extracted real name or '{visitor_name}'",
        "phone_number": "extracted Ethiopian or international phone (+251..., +1..., or 09.../07...) or null",
        "requested_items": "concise summary of specific products/services they want",
        "estimated_budget": 0,
        "intent_level": "high" or "medium" or "low",
        "is_high_payer": true or false (true if asking about bulk orders, high-ticket/premium items, or showing readiness to pay substantial amounts),
        "action_summary": "1-sentence Amharic summary of the customer's exact need and next step"
    }}
    """

    try:
        raw_lead_json = await generate_ai_text(
            prompt=analysis_prompt,
            temperature=0.1,
            max_output_tokens=400,
            json_mode=True,
        )
        structured_data = json.loads(raw_lead_json)

        phone = structured_data.get("phone_number")
        if not phone:
            phone_match = re.search(r"(\+\d{7,15}|\+251[79]\d{8}|0[79]\d{8})", user_text.replace(" ", ""))
            phone = phone_match.group(0) if phone_match else None

        extracted_name = str(structured_data.get("customer_name") or "").strip()
        if not extracted_name or extracted_name.lower() in ["anonymous", "unknown", "none", "null", "user"]:
            final_visitor_name = visitor_name
        else:
            final_visitor_name = extracted_name

        lead_payload = {
            "bot_token": bot_token,
            "visitor_telegram_id": str(chat_id),
            "visitor_name": final_visitor_name,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if phone:
            lead_payload["phone_number"] = phone

        await asyncio.to_thread(
            lambda: supabase.table("leads").upsert(
                lead_payload, on_conflict="bot_token,visitor_telegram_id"
            ).execute()
        )
    except Exception as e:
        logger.error(f"AI Lead Structuring Error: {e}")


@app.post("/api/store-chat")
async def store_chat_webhook(payload: dict):
    chat_id = payload.get("chat_id")
    user_text = payload.get("user_text", "")
    bot_token = payload.get("bot_token")
    visitor_name = payload.get("visitor_name", "Anonymous")
    store_name = payload.get("store_name", "Our Business")
    inventory_data = payload.get("inventory_data", "")
    owner_telegram_id = payload.get("owner_telegram_id")
    customer_lang = payload.get("customer_lang", "amharic")
    ui_theme = payload.get("ui_theme", "executive")
    history_messages = payload.get("history_messages", [])
    available_tags = payload.get("available_tags", [])
    plan_tier = payload.get("plan_tier", 1)
    registered_phone = payload.get("business_phone", "")

    if owner_telegram_id:
        try:
            owner_id_int = int(owner_telegram_id)
            if not await verify_active_access(owner_id_int):
                if http_client:
                    await http_client.post(
                        f"https://api.telegram.org/bot{bot_token}/sendMessage",
                        json={"chat_id": chat_id, "text": "⚠️ የቦቱ የፈተና ጊዜ አልቋል። እባክዎ የቦቱን ባለቤት ያነጋግሩ።"},
                    )
                return {"ok": True}
            await deduct_credit(owner_id_int)
        except Exception as e:
            logger.error(f"Tenant credit deduction error: {e}")

    if http_client:
        asyncio.create_task(http_client.post(
            f"https://api.telegram.org/bot{bot_token}/sendChatAction",
            json={"chat_id": chat_id, "action": "typing"},
        ))

    phone_matches = re.findall(r"(?:\+251[79]\d{8}|0[79]\d{8})", user_text.replace(" ", ""))
    if phone_matches and registered_phone and normalize_phone_digits(phone_matches[0]) == normalize_phone_digits(registered_phone):
        phone_ai_reply = await answer_registered_phone_with_ai(
            raw_phone=phone_matches[0],
            user_question=user_text,
            store_record={
                "store_name": store_name,
                "business_phone": registered_phone,
                "plan_tier": plan_tier,
                "voice_ai_active": True,
                "inventory_data": inventory_data,
            },
            customer_lang=customer_lang,
            history_messages=history_messages,
        )
        if http_client and phone_ai_reply:
            await http_client.post(
                f"https://api.telegram.org/bot{bot_token}/sendMessage",
                json={"chat_id": chat_id, "text": phone_ai_reply},
            )
        if supabase:
            asyncio.create_task(
                append_one_by_one_lead_conversation(
                    bot_token=bot_token,
                    visitor_id=str(chat_id),
                    visitor_name=visitor_name,
                    phone_number=phone_matches[0],
                    user_turn=user_text,
                    ai_turn=phone_ai_reply,
                    is_foreign=False,
                )
            )
        return {"ok": True}

    lang_instruction = {
        "amharic": (
            "Respond strictly in polished, fluent, natural, grammatically flawless, and spelling-accurate Ethiopian Amharic "
            "(በጣም የተስተካከለ፣ ተፈጥሯዊ፣ ሰዋሰዋዊ ትክክለኛነት ያለው እና የፊደል ስህተት የሌለበት አማርኛ). "
            "Never use broken spelling, English filler words, or meta-commentary about sales/hook techniques; persuade naturally through clarity, value, and warmth."
        ),
        "english": "Respond clearly, persuasively, and politely in fluent English.",
        "oromo": "Respond clearly, persuasively, and politely in Afaan Oromo.",
    }.get(customer_lang, "Respond strictly in polished, fluent, natural, and spelling-accurate Ethiopian Amharic.")

    theme_instruction = {
        "executive": "Be authoritative, structured, refined, and VIP-focused.",
        "sales": "Focus strongly on product value, benefits, and closing interest.",
        "friendly": "Be warm, welcoming, and approachable.",
        "energetic": "Be enthusiastic, upbeat, and proactive.",
        "minimalist": "Keep responses crisp, clean, and direct.",
    }.get(ui_theme, "Be helpful and structured.")

    media_instruction = ""
    if available_tags:
        media_instruction = (
            f"\nAvailable media tags for this store: {', '.join(available_tags)}. "
            "If the customer asks to see photos, pictures, videos, or media of an item matching a tag, include [SEND_MEDIA: exact_tag_name] in your reply."
        )

    phone_context = (
        f"\nRegistered Store Phone Number: {registered_phone}"
        if registered_phone else ""
    )

    foreign_tier4_context = (
        "\nTier 4 Global Foreign Client Support Enabled: If a foreign or international client writes in English, French, Arabic, or any international language, respond fluently and warmly in their language while honoring the store catalog."
        if int(plan_tier or 1) >= 4 else ""
    )

    system_prompt = f"""
    You are the AI Sales & Support Concierge for '{store_name}' (Tier {plan_tier}).
    {lang_instruction}
    {theme_instruction}
    Answer strictly based on the store catalog below. If an item is not listed, state that politely and offer alternatives from the catalog.
    Politely invite the customer to share their phone number if they want follow-up or order assistance.
    {phone_context}
    {foreign_tier4_context}
    {media_instruction}

    Store Catalog:
    {inventory_data}
    """

    ai_reply_text = "ሰላም! ጥያቄዎን ተቀብለናል። በምን ልረዳዎ እችላለሁ?"
    if _has_any_llm_key():
        try:
            raw_reply = await generate_ai_text(
                prompt=user_text,
                system_instruction=system_prompt,
                history_messages=history_messages,
                temperature=0.55,
                max_output_tokens=700,
            )
            ai_reply_text = await self_verify_and_polish_reply(
                draft_reply=raw_reply,
                user_question=user_text,
                store_name=store_name,
                inventory_data=inventory_data,
                customer_lang=customer_lang,
            )
        except Exception as e:
            logger.error(f"Store chat AI error: {e}")

    media_matches = re.findall(r"\[SEND_MEDIA:\s*([a-zA-Z0-9_\-]+)\]", ai_reply_text)
    clean_ai_reply = re.sub(r"\[SEND_MEDIA:\s*[a-zA-Z0-9_\-]+\]", "", ai_reply_text).strip()

    if http_client and clean_ai_reply:
        await http_client.post(
            f"https://api.telegram.org/bot{bot_token}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": clean_ai_reply,
            },
        )

    tier_info = TIER_CONFIG.get(plan_tier, TIER_CONFIG[1])
    if media_matches and supabase and http_client:
        for tag_name in media_matches[:3]:
            try:
                m_res = await asyncio.to_thread(
                    lambda tg=tag_name.lower(): supabase.table("property_media").select("*").eq("bot_token", bot_token).eq("item_tag", tg).execute()
                )
                for m_row in (m_res.data or [])[:2]:
                    m_type = m_row.get("media_type", "photo")
                    f_id = m_row.get("file_id", "")
                    cap = m_row.get("caption", "")
                    if not f_id:
                        continue
                    if m_type == "video" and not tier_info.get("allows_videos", False):
                        await http_client.post(
                            f"https://api.telegram.org/bot{bot_token}/sendMessage",
                            json={"chat_id": chat_id, "text": "ℹ️ የቪዲዮ ስትሪሚንግ በ Tier 3 እና ከዚያ በላይ ብቻ ይገኛል።"},
                        )
                        continue
                    endpoint = "sendVideo" if m_type == "video" else "sendPhoto"
                    field_key = "video" if m_type == "video" else "photo"
                    await http_client.post(
                        f"https://api.telegram.org/bot{bot_token}/{endpoint}",
                        json={"chat_id": chat_id, field_key: f_id, "caption": cap},
                    )
            except Exception as m_err:
                logger.error(f"Media delivery error: {m_err}")

    if supabase:
        async def _save_chat_history_and_lead():
            try:
                now_user = datetime.now(timezone.utc)
                now_assistant = now_user + timedelta(milliseconds=500)
                await asyncio.to_thread(lambda: supabase.table("chat_history").insert([
                    {"chat_id": str(chat_id), "bot_token": bot_token, "role": "user", "content": user_text, "created_at": now_user.isoformat()},
                    {"chat_id": str(chat_id), "bot_token": bot_token, "role": "assistant", "content": clean_ai_reply, "created_at": now_assistant.isoformat()}
                ]).execute())

                phone_match = re.search(r"(\+\d{7,15}|\+251[79]\d{8}|0[79]\d{8})", user_text.replace(" ", ""))
                detected_phone = phone_match.group(0) if phone_match else None
                foreign_flag = int(plan_tier or 1) >= 4 and is_foreign_phone_or_client(
                    raw_phone=detected_phone or "",
                    language=customer_lang or "",
                    raw_text=user_text,
                )
                await append_one_by_one_lead_conversation(
                    bot_token=bot_token,
                    visitor_id=str(chat_id),
                    visitor_name=visitor_name,
                    phone_number=detected_phone,
                    user_turn=user_text,
                    ai_turn=clean_ai_reply,
                    is_foreign=foreign_flag,
                )
            except Exception as e:
                logger.error(f"Chat history & one-by-one lead insert error: {e}")

        asyncio.create_task(_save_chat_history_and_lead())

    return {"ok": True}
