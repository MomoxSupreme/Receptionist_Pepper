# -*- coding: utf-8 -*-
import os
import time
import sys
import numpy as np
import requests
import wave
import io
from naoqi import ALProxy, ALBroker, ALModule

PEPPER_IP = os.getenv("PEPPER_IP")
PEPPER_PORT = int(os.getenv("PEPPER_PORT", 9559))
COORDINATOR_URL = os.getenv("COORDINATOR_URL", "http://localhost:8000")
RECORD_DURATION_SEC = int(os.getenv("RECORD_DURATION_SEC", 5))

AudioCapture = None

class AudioCaptureModule(ALModule):
    """Module pour recevoir l'audio de Pepper en temps réel"""
    def __init__(self, name):
        ALModule.__init__(self, name)
        self.audio_device = ALProxy("ALAudioDevice")
        self.is_recording = False
        self.frames = []

    def start_recording(self):
        print("[Bridge] 🎙️ Début de l'enregistrement...")
        self.frames = []
        self.is_recording = True
        self.audio_device.setClientPreferences(self.getName(), 16000, 3, 0)
        self.audio_device.subscribe(self.getName())

    def stop_recording(self):
        print("[Bridge] 🛑 Arrêt de l'enregistrement...")
        self.is_recording = False
        self.audio_device.unsubscribe(self.getName())
        return self.process_and_send()

    def processRemote(self, nbOfChannels, nbrOfSamplesByChannel, aTimeStamp, buffer):
        """Cette méthode est appelée par Pepper toutes les 170ms environ"""
        if self.is_recording:
            audio_data = np.frombuffer(buffer, dtype=np.int16)
            audio_data = audio_data.reshape((-1, nbOfChannels))
            self.frames.append(audio_data[:, 0].tobytes())

    def process_and_send(self):
        if not self.frames:
            return "No audio captured"

        raw_pcm = b''.join(self.frames)
        wav_io = io.BytesIO()

        wav_file = wave.open(wav_io, 'wb')
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2) 
        wav_file.setframerate(16000)
        wav_file.writeframes(raw_pcm)
        wav_file.close()

        wav_io.seek(0)

        # Envoi au coordinateur FastAPI
        print("[Bridge] 📤 Envoi au coordinateur...")
        try:
            files = {'audio': ('capture.wav', wav_io, 'audio/wav')}
            r = requests.post(COORDINATOR_URL + "/transcribe", files=files)
            return r.json()
        except Exception as e:
            return "Error sending to coordinator: " + str(e)

def main():
    if not PEPPER_IP:
        print("[Bridge][Critical Error]Please fill the PEPPER_IP variable.")
        sys.exit(1)

    myBroker = ALBroker("myBroker", "0.0.0.0", 0, PEPPER_IP, PEPPER_PORT)

    global AudioCapture
    AudioCapture = AudioCaptureModule("AudioCapture")

    tts = ALProxy("ALTextToSpeech", PEPPER_IP, PEPPER_PORT)
    autonomousLife = ALProxy("ALAutonomousLife", PEPPER_IP, PEPPER_PORT)
    autonomousLife.setState("disabled")

    motion = ALProxy("ALMotion", PEPPER_IP, PEPPER_PORT)
    motion.wakeUp() #posture conservée

    print("[Bridge] ✅ Prêt. Appuyez sur Ctrl+C pour quitter.")

    try:
        while True:

            raw_input("Appuyez sur Entrée pour poser une question à Pepper...")

            AudioCapture.start_recording()
            time.sleep(RECORD_DURATION_SEC) # temps pour l'enregistrement
            result = AudioCapture.stop_recording()

            print("[Bridge] Réponse IA: " + str(result))
            if isinstance(result, dict) and "response" in result:
                tts.say(result["response"].encode('utf-8'))

    except KeyboardInterrupt:
        print("Quitting...")
        myBroker.shutdown()
        sys.exit(0)

if __name__ == "__main__":
    main()
