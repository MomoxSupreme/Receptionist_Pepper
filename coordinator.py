#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
coordinator.py - Central FastAPI coordinator
Roles:
- Receives the audio file sent by the bridge
- Runs Whisper speech-to-text transcription
- Forwards the text to Ollama to generate a response
- Returns the response to the bridge (which makes Pepper speak it)

Startup: uvicorn coordinator:app --host 0.0.0.0 --port 8000
"""

import os
import tempfile
import logging
from pathlib import Path
import asyncio

import httpx
import whisper
from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.responses import JSONResponse

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [Coordinator][%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


WHISPER_MODEL   = os.environ.get("WHISPER_MODEL", "base")
OLLAMA_URL      = os.environ.get("OLLAMA_URL", "http://ollama:11434")
OLLAMA_MODEL    = os.environ.get("OLLAMA_MODEL", "mistral")   # Ollama model
TRANSCRIPTS_DIR = Path(os.environ.get("TRANSCRIPTS_DIR", "/app/transcriptions"))
AI_ENABLED      = os.environ.get("AI_ENABLED", "false").lower() == "true"

TRANSCRIPTS_DIR.mkdir(parents=True, exist_ok=True)


log.info("Loading Whisper model '%s'...", WHISPER_MODEL)
whisper_model = whisper.load_model(WHISPER_MODEL)
log.info("Whisper model ready.")


app = FastAPI(
    title="Pepper Coordinator",
    description="Orchestrates Whisper and Ollama for the Pepper robot.",
    version="1.0.0",
)



def transcribe(audio_bytes: bytes, suffix: str = ".wav") -> dict:
    """
    Transcribes raw audio bytes using Whisper.
    Returns a dict: {"text": str, "language": str}
    """
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(audio_bytes)
        tmp_path = tmp.name

    try:
        result = whisper_model.transcribe(tmp_path, verbose=False)
        return {
            "text":     result["text"].strip(),
            "language": result.get("language", "unknown"),
        }
    finally:
        Path(tmp_path).unlink(missing_ok=True)


async def ask_ollama(prompt: str) -> str:
    """
    Sends the transcribed text to Ollama and returns the generated response.
    Disabled if AI_ENABLED=false (returns the raw transcript instead).
    """
    payload = {
        "model":  OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "system": (
            "Tu es Pepper, un robot assistant d'accueil sympathique et concis. "
            "Réponds toujours en français, en 1 ou 2 phrases maximum."
        ),
    }
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(f"{OLLAMA_URL}/api/generate", json=payload)
            resp.raise_for_status()
            return resp.json().get("response", "").strip()
    except Exception as e:
        log.error("Ollama error: %s", e)
        return ""


def save_transcript(text: str, language: str, audio_filename: str) -> Path:
    """Saves the transcription to the dedicated directory."""
    from datetime import datetime
    ts   = datetime.now().strftime("%Y%m%d_%H%M%S")
    name = f"{Path(audio_filename).stem}_{ts}.txt"
    out  = TRANSCRIPTS_DIR / name
    with open(out, "w", encoding="utf-8") as f:
        f.write(f"Source file       : {audio_filename}\n")
        f.write(f"Detected language : {language}\n")
        f.write(f"Date              : {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}\n")
        f.write("-" * 60 + "\n\n")
        f.write(text + "\n")
    log.info("Transcript saved to %s", out)
    return out


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    """Service health check."""
    return {
        "status":        "ok",
        "whisper_model": WHISPER_MODEL,
        "ai_enabled":    AI_ENABLED,
        "ollama_model":  OLLAMA_MODEL if AI_ENABLED else "disabled",
    }


@app.post("/transcribe")
async def transcribe_endpoint(audio: UploadFile = File(...)):
    """
    Main endpoint.
    Receives an audio file, transcribes it, and optionally generates an AI response.

    Returns:
    {
        "transcript": "recognized text",
        "language":   "fr",
        "response":   "AI response (or transcript if AI is disabled)"
    }
    """
    log.info("Audio received: %s (%s)", audio.filename, audio.content_type)

    audio_bytes = await audio.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Empty audio file.")

    # 1. Transcription
    suffix = Path(audio.filename).suffix if audio.filename else ".wav"
    result = await asyncio.to_thread(transcribe, audio_bytes, suffix)
    transcript = result["text"]
    language   = result["language"]
    log.info("Transcription (%s): %s", language, transcript)

    # 2. Save transcript
    save_transcript(transcript, language, audio.filename or "pepper_audio")

    # 3. Generate response (if enabled)
    if AI_ENABLED and transcript:
        response_text = await ask_ollama(transcript)
        log.info("Ollama response: %s", response_text)
    else:
        # Without AI: return the raw transcript
        response_text = transcript
        if not AI_ENABLED:
            log.info("AI disabled - returning raw transcript")

    return JSONResponse({
        "transcript": transcript,
        "language":   language,
        "response":   response_text,
    })


@app.post("/say")
async def say_endpoint(payload: dict):
    """
    Utility endpoint: directly generates an AI response from text.
    Body: {"text": "your question"}
    """
    text = payload.get("text", "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Missing 'text' field.")

    if AI_ENABLED:
        response_text = await ask_ollama(text)
    else:
        response_text = text

    return JSONResponse({"response": response_text})