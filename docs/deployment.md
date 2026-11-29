# Single-owner HTTPS self-hosting

This is a bounded single-process, single-owner deployment, not a public multi-tenant SaaS.
No hosted service or domain is provisioned by this repository. The owner supplies a Linux
host with Docker Compose, a DNS name resolving to it, and access to TCP 80/443. Hosting,
electricity, and DNS/domain costs depend on the operator.

## Configure

Generate a password hash interactively (do not store the plaintext in the repository):

```sh
docker run --rm -it caddy:2.10-alpine caddy hash-password
openssl rand -hex 32
```

Create a root `.env` file (ignored by Git), set restrictive permissions (chmod 600), and use:

```dotenv
NAKAYOSHI_SITE=voice.example.com
NAKAYOSHI_OWNER=owner
NAKAYOSHI_PASSWORD_HASH='PASTE_CADDY_HASH_HERE'
NAKAYOSHI_PROXY_TOKEN=PASTE_RANDOM_HEX_TOKEN_HERE
INSTALL_LOCAL=0
NAKAYOSHI_PREWARM=0
```

Use only the hostname for SITE, no scheme/path/port. Single quotes preserve dollar
characters in the bcrypt hash. Use a unique strong owner password. Do not commit this
file. Caddy terminates TLS, authenticates all paths, and overwrites the private proxy
header; the API requires that header and the exact HTTPS Origin for state-changing
requests and WebSocket handshakes. Both web and API have no published ports and reside
on an internal Docker network. Keep only ports 80/443 reachable from outside; do not
attach untrusted containers to that network.

```sh
mkdir -p models
docker compose up --build -d --wait
docker compose ps
```

Open https://voice.example.com in Chromium and authenticate with the owner credentials.
Microphone access requires trusted HTTPS. Localhost is usable for gateway smoke tests
with Caddy's local CA, but install/trust that CA rather than disabling verification for
normal use. The default image runs the diagnostic prerecorded profile only.

## Enable actual inference

Set INSTALL_LOCAL=1 and NAKAYOSHI_PREWARM=1. Supply compatible local model assets in
models/ (or NAKAYOSHI_MODELS_DIR): whisper/ CTranslate2 directory, dialogue.gguf,
kaito.onnx, shin.onnx, yuki.onnx, sakura.onnx and adjacent .onnx.json files. They
must be readable by UID 10001. Build again; native compilation and loading can require
substantial RAM and CPU. No models are downloaded at runtime; the API network has no
external route. Failed prewarm prevents readiness. Local model image builds and
multilingual inference must be independently validated on the target host.

```sh
docker compose up --build -d --wait
```

## Security and operational boundaries

- One owner credential; no account signup or multi-user authorization.
- One process, one room, single-use 120-second join tickets, one-hour deployed calls,
  bounded audio/control rates and WebSocket message/queue sizes.
- Diagnostic PCM only behind the gateway. LiveKit/WebRTC deployment is not enabled.
- No chat/audio persistence, external provider fallback or mandatory paid APIs.
- Keep base images and dependencies updated, rotate credentials, monitor resource usage,
  secure the host, and inspect CI. Do not expose the development server publicly.
- For remote Internet service, consider per-IP abuse protection and stronger identity
  controls. Basic Auth relies on TLS and strong owner credentials; it does not provide
  account-level isolation. Host and reverse proxy must be trusted.
- Stop with docker compose down. Certificate data stays in named volumes. Clearing
  volumes deletes the local certificate state; avoid doing so unnecessarily.

CI builds the diagnostic containers and exercises real HTTPS and WSS authentication
on localhost. It does not provision public DNS or certify a public installation.
