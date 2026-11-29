#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
coordinator.py — Coordinateur central FastAPI
Rôles :
  - Reçoit le fichier audio envoyé par le bridge
  - Lance la transcription Whisper
  - Transmet le texte à Ollama pour générer une réponse
  - Retourne la réponse au bridge (qui la fait dire à Pepper)

Démarrage : uvicorn coordinator:app --host 0.0.0.0 --port 8000
"""

import os
import tempfile
import logging
from pathlib import Path

import httpx
import whisper
from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.responses import JSONResponse

# ── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [coordinator] %(levelname)s — %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# ── Configuration (variables d'environnement) ────────────────────────────────
WHISPER_MODEL   = os.environ.get("WHISPER_MODEL", "base")
OLLAMA_URL      = os.environ.get("OLLAMA_URL", "http://ollama:11434")
OLLAMA_MODEL    = os.environ.get("OLLAMA_MODEL", "mistral")   # modèle Ollama
TRANSCRIPTS_DIR = Path(os.environ.get("TRANSCRIPTS_DIR", "/app/transcriptions"))
AI_ENABLED      = os.environ.get("AI_ENABLED", "false").lower() == "true"

TRANSCRIPTS_DIR.mkdir(parents=True, exist_ok=True)

# ── Chargement de Whisper (au démarrage du service) ──────────────────────────
log.info("Chargement du modèle Whisper '%s'…", WHISPER_MODEL)
whisper_model = whisper.load_model(WHISPER_MODEL)
log.info("Whisper prêt ✓")

# ── Application FastAPI ───────────────────────────────────────────────────────
app = FastAPI(
    title="Pepper Coordinator",
    description="Orchestre Whisper et Ollama pour le robot Pepper.",
    version="1.0.0",
)


# ── Helpers ───────────────────────────────────────────────────────────────────

def transcribe(audio_bytes: bytes, suffix: str = ".wav") -> dict:
    """
    Transcrit des données audio brutes avec Whisper.
    Retourne un dict : {"text": str, "language": str}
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
    Envoie le texte transcrit à Ollama et retourne la réponse générée.
    Désactivé si AI_ENABLED=false (on renvoie juste le transcript).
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
        log.error("Erreur Ollama : %s", e)
        return ""


def save_transcript(text: str, language: str, audio_filename: str) -> Path:
    """Persiste la transcription dans le dossier dédié."""
    from datetime import datetime
    ts   = datetime.now().strftime("%Y%m%d_%H%M%S")
    name = f"{Path(audio_filename).stem}_{ts}.txt"
    out  = TRANSCRIPTS_DIR / name
    with open(out, "w", encoding="utf-8") as f:
        f.write(f"Fichier source  : {audio_filename}\n")
        f.write(f"Langue détectée : {language}\n")
        f.write(f"Date            : {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}\n")
        f.write("-" * 60 + "\n\n")
        f.write(text + "\n")
    log.info("Transcription sauvegardée → %s", out)
    return out


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    """Vérification de l'état du service."""
    return {
        "status":        "ok",
        "whisper_model": WHISPER_MODEL,
        "ai_enabled":    AI_ENABLED,
        "ollama_model":  OLLAMA_MODEL if AI_ENABLED else "désactivé",
    }


@app.post("/transcribe")
async def transcribe_endpoint(audio: UploadFile = File(...)):
    """
    Endpoint principal.
    Reçoit un fichier audio, le transcrit, optionnellement génère une réponse IA.

    Retourne :
    {
        "transcript": "texte reconnu",
        "language":   "fr",
        "response":   "réponse IA (ou transcript si IA désactivée)"
    }
    """
    log.info("📥  Audio reçu : %s (%s)", audio.filename, audio.content_type)

    audio_bytes = await audio.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Fichier audio vide.")

    # 1. Transcription
    suffix = Path(audio.filename).suffix if audio.filename else ".wav"
    result = transcribe(audio_bytes, suffix=suffix)
    transcript = result["text"]
    language   = result["language"]
    log.info("📝  Transcription (%s) : %s", language, transcript)

    # 2. Sauvegarde du transcript
    save_transcript(transcript, language, audio.filename or "pepper_audio")

    # 3. Génération de réponse (si activé)
    if AI_ENABLED and transcript:
        response_text = await ask_ollama(transcript)
        log.info("🤖  Réponse Ollama : %s", response_text)
    else:
        # Sans IA : on renvoie la transcription brute
        response_text = transcript
        if not AI_ENABLED:
            log.info("ℹ  IA désactivée — réponse = transcript brut")

    return JSONResponse({
        "transcript": transcript,
        "language":   language,
        "response":   response_text,
    })


@app.post("/say")
async def say_endpoint(payload: dict):
    """
    Endpoint utilitaire : génère directement une réponse IA à partir d'un texte.
    Corps : {"text": "ta question"}
    """
    text = payload.get("text", "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Champ 'text' manquant.")

    if AI_ENABLED:
        response_text = await ask_ollama(text)
    else:
        response_text = text

    return JSONResponse({"response": response_text})
