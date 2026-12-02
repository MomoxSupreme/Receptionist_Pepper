# Receptionist_Pepper

![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)

Turn a **Pepper** robot into a friendly **reception and presentation assistant** powered by **local AI**. A visitor talks to Pepper, [Whisper](https://github.com/openai/whisper) transcribes the question, a language model served by [Ollama](https://ollama.com) writes a short answer, and Pepper says it out loud. Everything runs on your own PC and network: no cloud service and no API key.

> **Status: work in progress.** The Docker setup, the bridge between Pepper (NAOqi) and the local AI backend, and the core modules are in place. Code review, automated tests and performance work come next (see the [Roadmap](#roadmap)).

## Table of contents

- [Overview](#overview)
- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Installation](#installation)
- [Customization](#customization)
- [Project structure](#project-structure)
- [Coordinator API](#coordinator-api)
- [Troubleshooting](#troubleshooting)
- [Roadmap](#roadmap)
- [Use of AI in this project](#use-of-ai-in-this-project)
- [License](#license)
- [Acknowledgements](#acknowledgements)

## Overview

Pepper works as a push-to-talk assistant:

1. **Listen**: you press Enter on the PC and Pepper's microphone records a short clip (5 seconds by default).
2. **Understand**: Whisper converts the speech to text and detects the language.
3. **Answer**: an LLM served by Ollama replies in one or two short sentences, in French, in the role of a welcoming reception robot.
4. **Speak**: Pepper says the answer with its built-in text-to-speech.

The whole stack is packaged with Docker Compose. With `AI_ENABLED=false` the LLM is skipped and Pepper simply repeats what it heard, which is handy to test speech recognition on its own.

## How it works

```mermaid
flowchart LR
    subgraph ROBOT["Pepper robot"]
        MIC["Microphones"]
        VOICE["Text-to-speech<br/>(ALTextToSpeech)"]
    end

    subgraph PC["Your PC"]
        subgraph COMPOSE["Docker Compose"]
            BRIDGE["bridge<br/>Python 2.7 + NAOqi"]
            COORD["coordinator<br/>FastAPI + Whisper"]
        end
        OLLAMA["Ollama<br/>(systemd service)"]
    end

    MIC -- "audio stream (NAOqi)" --> BRIDGE
    BRIDGE -- "WAV file<br/>POST /transcribe" --> COORD
    COORD -- "transcript<br/>POST /api/generate" --> OLLAMA
    OLLAMA -- "generated answer" --> COORD
    COORD -- "JSON response" --> BRIDGE
    BRIDGE -- "say(answer)" --> VOICE
```

| Component | Runs on | Stack | Role |
|---|---|---|---|
| **Pepper** | The robot | NAOqi | Provides the microphone stream and speaks the answer |
| **`bridge`** | Docker container `pepper_bridge` (host network) | Ubuntu 16.04, Python 2.7, NAOqi SDK (`pynaoqi`) | Records Pepper's audio, sends it to the coordinator, makes Pepper say the response |
| **`coordinator`** | Docker container `pepper_coordinator` (port 8000) | Python 3.11, FastAPI, OpenAI Whisper | Speech-to-text, transcript archive, calls Ollama |
| **Ollama** | Directly on your PC (systemd service, port 11434) | Ollama + the LLM of your choice | Generates the answer |

**Why two containers?** The NAOqi Python SDK only works with Python 2.7, while modern AI libraries need Python 3. The bridge keeps the legacy code isolated in its own container and talks to the Python 3 coordinator over plain HTTP.

**Why host networking for the bridge?** Pepper streams audio *back* to the program that subscribed to it, so Pepper must be able to reach the bridge directly. `network_mode: host` exposes the container on your PC's own network interface.

## Requirements

**Robot and network**

- A Pepper robot, powered on and connected to the same network as your PC (see [step 6](#6-connect-pepper-to-your-network-and-find-its-ip)).

**PC**

- Linux x86-64 with systemd (for example Ubuntu). This guide does not cover Windows or macOS: `network_mode: host` and the systemd commands are Linux-specific, and the `linux64` NAOqi SDK is x86-64 only.
- Docker Engine 20.10 or later with the Compose v2 plugin (`docker compose`).
- [Ollama](https://ollama.com) installed directly on the PC (not in Docker).
- Roughly 15 GB of free disk space (Docker images and models) and, with the default `large` Whisper model, about 16 GB of RAM. Smaller models need less.
- A GPU is optional. Ollama uses a supported GPU automatically; Whisper currently runs on the CPU (see the [Roadmap](#roadmap)).

**To download yourself**

- The NAOqi Python 2.7 SDK, **`pynaoqi`** (see [step 2](#2-add-the-naoqi-python-sdk-pynaoqi)).

## Installation

All commands are run from the project root, on the PC that will run the stack.

### 1. Get the code

```bash
git clone <repository-url>
cd Receptionist_Pepper
```

### 2. Add the NAOqi Python SDK (`pynaoqi`)

> [!IMPORTANT]
> **`pynaoqi` must be at the root of the project, in a folder named exactly `pynaoqi`.**
>
> The NAOqi Python SDK is distributed by Aldebaran (SoftBank Robotics) under its own license, so it is **not included** in this repository. The `bridge` image copies it at build time (`COPY ./pynaoqi /opt/naoqi/pynaoqi`): without it, the bridge cannot be built.

1. Download the **Python 2.7 SDK for Linux 64-bit** that matches your robot's NAOqi version. Pepper robots typically run NAOqi 2.5.x, so look for a file named like `pynaoqi-python2.7-2.5.x.x-linux64.tar.gz`. Aldebaran lists it in the *Old: Pepper SDK* section of its downloads; an Aldebaran account may be required, and the download pages have moved over the years, so search for the file name if a link is dead.

2. Extract it at the project root and rename the folder to `pynaoqi`:

   ```bash
   tar -xzf ~/Downloads/pynaoqi-python2.7-*-linux64.tar.gz
   mv pynaoqi-python2.7-*-linux64 pynaoqi
   ```

3. Check the layout (this is the path the Dockerfile adds to `PYTHONPATH`):

   ```bash
   ls pynaoqi/lib/python2.7/site-packages/naoqi.py
   ```

   If the file is not found, you probably have an extra folder level (`pynaoqi/pynaoqi-python2.7-.../lib/...`): move the content up one level.

### 3. Install Docker

Install Docker Engine and the Compose plugin by following the [official guide](https://docs.docker.com/engine/install/) for your distribution, then check:

```bash
docker --version
docker compose version
```

Optional: to use Docker without `sudo`, add yourself to the `docker` group and log in again.

```bash
sudo usermod -aG docker $USER
```

### 4. Install and configure Ollama

Ollama runs **directly on your PC**, outside Docker. The coordinator container reaches it through `host.docker.internal`.

**4.1 Install Ollama and download a model**

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull llama3.2:3b
ollama list
```

On systemd distributions the installer registers Ollama as the `ollama.service` service. The model you pull must match `OLLAMA_MODEL` in `.env` ([step 5](#5-configure-the-env-file)).

**4.2 Allow requests coming from Docker**

By default Ollama only listens on `127.0.0.1`, so a container cannot reach it. Make it listen on all interfaces with a systemd override:

```bash
sudo systemctl edit ollama.service
```

In the editor that opens, add these lines between the two comment lines of the file:

```ini
[Service]
Environment="OLLAMA_HOST=0.0.0.0"
```

Save, exit, then reload systemd and restart Ollama:

```bash
sudo systemctl daemon-reload
sudo systemctl restart ollama
```

> **Tips**
> - If you are not comfortable with the default editor, use `sudo EDITOR=nano systemctl edit ollama.service`.
> - Optional: add `Environment="OLLAMA_KEEP_ALIVE=30m"` in the same `[Service]` section to keep the model in memory longer (the default is 5 minutes). This avoids a slow first answer after a pause.

> [!WARNING]
> Ollama has no authentication. With `OLLAMA_HOST=0.0.0.0`, anyone on your network can use it. Only do this on a network you trust, or restrict port 11434 with a firewall (see [Troubleshooting](#troubleshooting)).

**4.3 Check it**

```bash
ss -ltn | grep 11434          # expect 0.0.0.0:11434 (or *:11434), not 127.0.0.1:11434
curl http://localhost:11434   # expect: Ollama is running
```

### 5. Configure the `.env` file

The repository ships a `.env` file. Open it and adjust it to your setup. It is read by Docker Compose and drives both containers:

```env
# Robot
PEPPER_IP=192.168.2.169
PEPPER_PORT=9559
RECORD_DURATION_SEC=5

# Speech-to-text: tiny | base | small | medium | large
WHISPER_MODEL=large

# Language model
AI_ENABLED=true
OLLAMA_MODEL=llama3.2:3b
OLLAMA_URL=http://host.docker.internal:11434
```

| Variable | Description |
|---|---|
| `PEPPER_IP` | IP address of your robot ([step 6](#6-connect-pepper-to-your-network-and-find-its-ip)). **Replace the example value.** |
| `PEPPER_PORT` | NAOqi port of the robot (9559 by default). |
| `RECORD_DURATION_SEC` | Length of each recording, in seconds, after you press Enter. |
| `WHISPER_MODEL` | Whisper model used for speech-to-text (see below). |
| `AI_ENABLED` | `true`: the LLM writes the answer. `false`: Pepper repeats the transcript (speech-recognition test mode). |
| `OLLAMA_MODEL` | Name of the Ollama model, exactly as shown by `ollama list` (for example `llama3.2:3b` or `mistral`). It must be pulled first with `ollama pull`. |
| `OLLAMA_URL` | Address of Ollama as seen from the coordinator container. Keep the default when Ollama runs on the same PC; you can point it to another machine if you host Ollama elsewhere. |

**Choosing the Whisper model**

| `WHISPER_MODEL` | Approx. memory | Notes |
|---|---|---|
| `tiny` | ~1 GB | Fastest, least accurate |
| `base` | ~1 GB | Fast, fine for quick tests |
| `small` | ~2 GB | Good balance on a CPU |
| `medium` | ~5 GB | Accurate, slower |
| `large` | ~10 GB | Most accurate, heavy and slow on a CPU |

Use multilingual models (not the English-only `*.en` variants): Pepper speaks French. With the provided `docker-compose.yml` Whisper runs on the **CPU**, so `small` or `base` are good starting points if answers feel slow. The model is downloaded on the first start and cached in `~/.cache/whisper`.

**Choosing the Ollama model**

Pick a model that handles French well. Small models such as `llama3.2:3b` answer quickly; larger ones answer better but need more memory and time. You can try a model in a terminal first with `ollama run <model>`.

After editing `.env`, apply the changes with `docker compose up -d`.

### 6. Connect Pepper to your network and find its IP

1. Connect Pepper and your PC to the **same network** (same Wi-Fi or same LAN/subnet).
   - Both directions must work: your PC reaches Pepper on port 9559, and Pepper connects back to your PC to stream audio.
   - Guest and campus Wi-Fi networks often isolate devices from each other. If that is the case, use a dedicated router or a phone hotspot.
2. **Press the button on Pepper's chest once.** Pepper announces its IP address out loud. You can also find it in your router's list of connected devices.
3. Write it in `.env` as `PEPPER_IP`. The IP can change after a reboot unless you reserve it in your router: press the chest button again if the connection stops working.
4. Check that the PC can reach the robot:

   ```bash
   ping -c 3 <PEPPER_IP>
   ```

### 7. Build and start the stack

```bash
# Folders mounted into the containers (creating them yourself keeps them owned by your user)
mkdir -p transcriptions ~/.cache/whisper

# Start the coordinator first and watch its logs
docker compose up -d --build coordinator
docker compose logs -f coordinator
```

The first build downloads several GB (PyTorch comes with Whisper) and the first start downloads the Whisper model. Wait until the logs show `Whisper model ready.` and `Application startup complete.`, then press `Ctrl+C` to stop following the logs (the container keeps running).

Check the coordinator and its link to Ollama:

```bash
curl http://localhost:8000/health
docker compose exec coordinator curl -s http://host.docker.internal:11434   # expect: Ollama is running
```

Then build and start the bridge (this needs `pynaoqi`, see [step 2](#2-add-the-naoqi-python-sdk-pynaoqi)):

```bash
docker compose up -d --build
```

On later runs, `docker compose up -d` is enough.

### 8. Talk to Pepper

The bridge is interactive, so attach to its console:

```bash
docker attach pepper_bridge
```

Press **Enter**, then speak during the recording window (5 seconds by default). Pepper answers a few seconds later. The console looks like this:

```text
[Bridge][Info] Ready. Press Ctrl+C to quit.
Press Enter to ask Pepper a question...
[Bridge][Info] Starting audio recording...
[Bridge][Info] Stopping audio recording...
[Bridge][Info] Sending audio to coordinator...
[Bridge][Info] AI response: {u'response': u'...', u'transcript': u'...', u'language': u'fr'}
```

- The prompt may already have been printed before you attached: just press Enter.
- Detach without stopping the bridge with `Ctrl+P` then `Ctrl+Q`.
- See what Pepper heard and answered with `docker compose logs -f coordinator`.
- Stop everything with `docker compose down`.

> [!NOTE]
> When it starts, the bridge **disables Autonomous Life and wakes Pepper up** (motors on, standing). Keep some free space around the robot. Autonomous Life is not re-enabled when the bridge exits; call `ALAutonomousLife.setState("interactive")` if you need it back.

## Customization

**Change the assistant's personality or give it knowledge.** The persona is the `system` prompt in `ask_ollama()` in `coordinator.py`:

```python
"system": (
    "Tu es Pepper, un robot assistant d'accueil sympathique et concis. "
    "Réponds toujours en français, en 1 ou 2 phrases maximum."
),
```

Add what Pepper should know about your place or event (opening hours, room numbers, program) to this prompt.

**Force the transcription language.** Whisper detects the language of each clip, which can be unreliable on very short clips. To always transcribe French, pass the language in `transcribe()` in `coordinator.py`:

```python
result = whisper_model.transcribe(tmp_path, verbose=False, language="fr")
```

**Change Pepper's voice language.** The bridge uses the robot's current text-to-speech language. To force it, add this after the `ALTextToSpeech` proxy is created in `bridge.py` (the language must be installed on the robot):

```python
tts.setLanguage("French")
```

**Change the recording length.** Set `RECORD_DURATION_SEC` in `.env`.

**Change the coordinator port.** Edit the `ports` mapping in `docker-compose.yml` and update `COORDINATOR_URL` for the `bridge` service to match.

**Applying changes**

| What you changed | Command |
|---|---|
| `.env` | `docker compose up -d` |
| `bridge.py` or `coordinator.py` (mounted read-only into the containers) | `docker compose restart bridge` or `docker compose restart coordinator` |
| A Dockerfile, or the `pynaoqi` folder | `docker compose up -d --build` |

## Project structure

```text
.
├── bridge.py                # NAOqi bridge (Python 2.7): records Pepper's audio, makes Pepper speak
├── coordinator.py           # FastAPI service (Python 3.11): Whisper speech-to-text + Ollama
├── Dockerfile.bridge        # Ubuntu 16.04 + Python 2.7 + pynaoqi
├── Dockerfile.coordinator   # python:3.11-slim + ffmpeg + Whisper + FastAPI
├── docker-compose.yml       # Runs both containers
├── .env                     # Your settings: Pepper IP, Whisper and Ollama models
├── pynaoqi/                 # NAOqi Python 2.7 SDK. NOT in the repo: add it yourself (step 2)
├── transcriptions/          # Created at runtime: one .txt file per recording
├── LICENSE
└── README.md
```

> [!NOTE]
> `transcriptions/` keeps a text transcript of everything said to Pepper. If the robot talks to the public, treat these files as personal data (GDPR), delete them regularly, and keep this folder out of version control. The same goes for `pynaoqi/`, which must not be committed.

## Coordinator API

The coordinator listens on port 8000 and is useful to test the AI side without the robot. Interactive documentation is available at <http://localhost:8000/docs>.

| Endpoint | Description |
|---|---|
| `GET /health` | Health check; returns the Whisper model, whether AI is enabled and the Ollama model. |
| `POST /transcribe` | Multipart upload of an audio file (field `audio`). Returns `transcript`, `language` and `response` (the LLM answer, or the transcript if `AI_ENABLED=false`). Saves the transcript in `transcriptions/`. |
| `POST /say` | JSON body `{"text": "..."}`. Returns `response` generated from the text, without any audio. |

```bash
# Transcribe a file and get an answer
curl -F "audio=@sample.wav" http://localhost:8000/transcribe

# Ask the LLM directly
curl -X POST http://localhost:8000/say \
  -H "Content-Type: application/json" \
  -d '{"text": "Bonjour, peux-tu te présenter ?"}'
```

## Troubleshooting

- **`COPY failed` / `pynaoqi` not found when building the bridge.** The `pynaoqi` folder is missing or misnamed. See [step 2](#2-add-the-naoqi-python-sdk-pynaoqi).

- **`dependency failed to start: container pepper_coordinator is unhealthy`.** On the first run the coordinator needs time to start (it downloads and loads the Whisper model), while the health check gives up after about a minute. Follow `docker compose logs -f coordinator`, wait for `Whisper model ready.`, then run `docker compose up -d` again.

- **The bridge keeps restarting.** Run `docker compose logs bridge`. It usually cannot reach Pepper: check `PEPPER_IP` in `.env` (press the chest button again, the IP may have changed), then `ping` the robot.

- **`No audio captured`.** Pepper never delivered audio to the bridge. Pepper must be able to open connections *to your PC*: check that both are on the same subnet, that Wi-Fi client isolation is off, and that your firewall lets Pepper in (with `ufw`: `sudo ufw allow from <PEPPER_IP>`).

- **Pepper says nothing.** Look at `docker compose logs coordinator`. A line starting with `Ollama error` means the LLM call failed and the answer is empty. Typical causes: the model was not pulled (`ollama pull <OLLAMA_MODEL>`), Ollama is unreachable from Docker (next item), or the answer took longer than the 60 s timeout in `ask_ollama()`. Set `AI_ENABLED=false` to check that speech recognition works on its own.

- **`Connection refused` to `host.docker.internal:11434`.** Ollama is still listening on `127.0.0.1` only ([step 4.2](#4-install-and-configure-ollama) not applied, or Ollama not restarted), or a firewall blocks Docker. Test with `docker compose exec coordinator curl -s http://host.docker.internal:11434`. With `ufw`, allow the Docker networks only:

  ```bash
  sudo ufw allow from 172.16.0.0/12 to any port 11434 proto tcp
  ```

- **Answers take very long.** `large` Whisper on a CPU is slow: try `small` or `base`, use a smaller LLM, and watch resources with `docker stats`. The first request after a pause also reloads the Ollama model (see `OLLAMA_KEEP_ALIVE` in [step 4.2](#4-install-and-configure-ollama)).

- **Wrong or empty transcriptions.** Start speaking right after pressing Enter and finish within the recording window, reduce background noise, try a bigger model, and force `language="fr"` (see [Customization](#customization)). Whisper can also invent text on silence or noise.

- **Pepper pronounces French with an English accent.** Set the text-to-speech language to French (see [Customization](#customization)).

- **`Ctrl+C` in the attached console restarts the bridge.** The container has `restart: unless-stopped`, so Docker brings it back. Detach with `Ctrl+P` `Ctrl+Q` instead, and stop everything with `docker compose down`.

- **Port 8000 is already in use.** Change the `ports` mapping of the coordinator and `COORDINATOR_URL` of the bridge in `docker-compose.yml`.

## Roadmap

- [x] **Docker Setup:** Containerize the local AI stack and runtime environment
- [x] **Bridge Implementation:** Connect Pepper (NAOqi) to the local AI backend
- [x] **Core Modules:** Migrate speech, perception, and dialogue handlers
- [ ] **Code Review & Refactoring:** Clean up dependencies and enforce linting
- [ ] **Automated Testing:** Unit and integration tests with mocked robot interfaces
- [ ] **Dynamic VAD:** Detect automatically when the person starts and stops speaking
- [ ] **GPU optimization:** Make speech recognition fast by using the GPU
- [ ] **Cloud offloading:** Run the heavy computation remotely so a local GPU is no longer required

**Where the project stands today**

- Interaction is push-to-talk (Enter on the PC) with a fixed recording window.
- Whisper runs on the CPU inside its container, so large models are slow.
- Each question is answered independently: there is no conversation history yet.

### Dynamic VAD (voice activity detection)

Today the bridge records a fixed window (`RECORD_DURATION_SEC`) after a key press. Long sentences get cut, short ones waste seconds of silence, and Whisper receives silence it may invent text for. The goal is to detect automatically when the person starts and stops speaking:

- Start recording when speech is detected and stop after a short silence, so the clip length adapts to what was said.
- Send the audio as soon as the person has finished: lower latency and no more truncated sentences.
- Adapt the detection thresholds to the ambient noise (a busy reception hall is not a quiet lab).
- Remove the need for the keyboard, for a natural, hands-free interaction.
- Candidates to evaluate: Silero VAD and WebRTC VAD. Since the bridge is limited to Python 2.7, the VAD may run on the coordinator side (the bridge streaming audio chunks) or use a lightweight energy-based detector in the bridge.

### GPU optimization

With the provided `docker-compose.yml`, no GPU is passed to the coordinator container, so Whisper runs on the CPU (Ollama, running on the host, already uses a supported GPU automatically). The goal is to make speech recognition fast enough for a natural conversation:

- Pass the GPU to the coordinator container (NVIDIA Container Toolkit and a GPU device reservation in `docker-compose.yml`). The PyTorch build installed with Whisper is typically CUDA-capable on Linux x86-64, so GPU passthrough is the main missing piece.
- Benchmark each stage (recording, Whisper, LLM, speech) to see where the latency really comes from.
- Evaluate optimized inference engines such as faster-whisper and quantized models, and keep the smallest model that is accurate enough in French.

### Cloud offloading

The goal is to stop depending on a local GPU: the heavy computation (speech-to-text and LLM inference) would run on a remote or cloud server with powerful hardware, and the machine next to Pepper would only run the lightweight bridge and coordinator.

- The architecture is already prepared for it: the coordinator reaches the LLM through a URL (`OLLAMA_URL`), so it can already point to a remote Ollama server. The same approach could be applied to speech-to-text, with a local or remote backend selected in `.env`.
- Remote access needs authentication and TLS, timeouts and retries, and a fallback to local models when the connection drops.
- A fully local mode stays available: sending visitors' voice to a server has privacy (GDPR) and connectivity implications, so the cloud remains optional.

## Use of AI in this project

This project is about AI, and it was also built *with* AI. In the interest of transparency, here is how AI is used, both at runtime and during development.

### AI inside the project (runtime)

- **Speech-to-text:** OpenAI Whisper, running locally in the coordinator container.
- **Dialogue:** an open-weight LLM served locally by Ollama (`llama3.2:3b` by default), guided by a French system prompt that makes it a friendly, concise reception robot answering in one or two sentences.
- **Everything is local:** no cloud API and no API key are involved, and visitors' audio and text stay on your network.

### AI as a development assistant

AI chat assistants (large language models) were used during development as a helper that suggests, explains and reviews. The author decides what is kept.

**README and documentation**

- Drafting and structuring this README (installation steps, configuration reference, troubleshooting, roadmap) from the author's instructions and from the project files.
- Proofreading and keeping the wording and structure consistent.
- The author reviews the result and corrects it against the real setup.

**Code review**

- Review passes over `bridge.py`, `coordinator.py`, the Dockerfiles and `docker-compose.yml`: spotting bugs and risky patterns, missing error handling and edge cases (empty audio, unreachable Ollama, timeouts), readability, naming, and Docker/Compose good practices (health checks, pinned versions, image size).
- It acts as a second pair of eyes that feeds the *Code Review & Refactoring* item of the roadmap. Suggested changes are checked by hand and tested before they are kept.

**Exploration of solutions**

- Comparing approaches and trade-offs before writing code: how to connect a Python 2.7 NAOqi program to a Python 3 AI stack, how a container can reach a service running on the host, where to run Whisper and the LLM (locally or remotely), how to organize the Docker setup.
- Getting unstuck on concrete problems (network, NAOqi audio, Docker) by asking for hypotheses and ways to test them.

**Suggestions of ideas**

- Brainstorming improvements and features (interaction design, performance, architecture) and asking the assistant to challenge each idea with its pros, cons and rough effort.
- The author chooses which ideas make it into the roadmap.

**Exploration of libraries**

- Discovering and comparing libraries and tools (speech recognition, voice activity detection, audio handling, web frameworks, HTTP clients, inference engines), summarizing their APIs and trade-offs, and sketching minimal usage examples.
- Before adopting a library, the author checks its official documentation, license, maintenance status and compatibility with the project's constraints (Python 2.7 for the bridge, image size, CPU-only inference).

### Ground rules

1. **AI suggests, the author decides.** Nothing is kept that the author has not read, understood and tested.
2. **Check primary sources.** NAOqi is old, Python 2.7-only and sparsely documented, which is exactly where LLM answers are least reliable. NAOqi-specific code is therefore checked against Aldebaran's documentation and on the real robot.
3. **The author remains responsible** for the code, the design choices and the documentation of this repository.

## License

This project is released under the [MIT License](LICENSE). Copyright (c) 2026 Louka Ménard.

## Acknowledgements

- [OpenAI Whisper](https://github.com/openai/whisper) for speech recognition
- [Ollama](https://ollama.com) for running language models locally
- [FastAPI](https://fastapi.tiangolo.com) for the coordinator API
- NAOqi, by Aldebaran (SoftBank Robotics), for controlling Pepper
