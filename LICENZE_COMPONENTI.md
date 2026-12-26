# Licenze dei componenti

Local AI Creative Studio non ridistribuisce motori o modelli: l'installer li scarica dalle fonti ufficiali
e ne verifica lo SHA-256. Ogni esecuzione registra provider, modello, seed e licenza (tabella provider_runs).

**Attenzione (sez. 43 del documento master):** l'uso commerciale dei contenuti generati dipende dalla licenza
di ciascun modello. Le licenze "Apache-2.0" e "MIT" lo consentono; "CreativeML Open RAIL++-M" (SDXL) lo
consente con restrizioni d'uso; le voci Piper hanno licenze per singola voce (vedi MODEL_CARD).
**Stable Audio 3 Small SFX** (effetti, Foley, ambienze) e sotto Stability AI Community License: uso commerciale
gratuito per chi ha ricavi annui inferiori a 1 milione di dollari, oltre serve una licenza Enterprise di Stability AI;
il suo encoder T5Gemma segue i Gemma Terms of Use. **Chatterbox** (MIT) inserisce nell'audio una filigrana
impercettibile (Perth) che identifica il parlato come generato: non va rimossa. La clonazione di una voce richiede
il consenso della persona registrata, che lo Studio salva insieme alla voce.
FFmpeg (build GPL), ComfyUI, Piper e Blender sono GPL-3.0: vengono eseguiti come programmi separati.

**App desktop** (`bin/LACS.exe`): Tauri 2 (MIT OR Apache-2.0) e 253 librerie Rust con licenze permissive o
MPL-2.0, elencate in `desktop/LICENZE_RUST.md`. `bin/WebView2Loader.dll` e il caricatore distribuibile del
Microsoft WebView2 SDK (licenza del WebView2 SDK, codice ridistribuibile); il **WebView2 Runtime** non e incluso:
e quello di Windows, o viene installato dall'installer ufficiale Microsoft (firma digitale verificata).
`bin/StudioLauncher.exe` e compilato dal sorgente in `launcher/` (Go, libreria standard BSD-3-Clause).

| Componente | Tipo | Versione | Licenza |
| --- | --- | --- | --- |
| uv (gestore Python e pacchetti) | github | 0.13.13 | MIT OR Apache-2.0 |
| Python 3.12 (gestito da uv) | uv-python | 3.12 | PSF-2.0 |
| Ambiente Python dell'app | venv |  | vari (vedi LICENZE_COMPONENTI.md) |
| Ollama (LLM locali) | github | v0.40.21 | MIT |
| FFmpeg (montaggio, audio, QC) | github | autobuild-2026-12-17-12-44 | GPL-3.0 |
| Godot Engine 4.7.2 | github | 4.7.2-stable | MIT |
| ComfyUI 0.47.2 (immagini, video, musica) | git-archive | v0.47.2 | GPL-3.0 |
| Nodi IP-Adapter per ComfyUI | git-archive | a0f451a5113cf9becb0847b92884cb10cbdec0ef | GPL-3.0 |
| Piper TTS 1.9.0 | pip |  | GPL-3.0 |
| Chatterbox Multilingual 0.1.7 (TTS espressivo e clonazione della voce) | pip |  | MIT (audio con filigrana Perth) |
| Demucs (separazione stems) | pip |  | MIT |
| Rhubarb Lip Sync (forme di bocca dalla voce) | github | v1.14.0 | MIT |
| ControlNet OpenPose SDXL (xinsir, pose del model sheet) | hf |  | Apache-2.0 |
| Blender (opzionale, via winget) | winget |  | GPL-3.0 |
| LLM principale (secondo il profilo hardware) | ollama | qwen3:4b, qwen3:8b, qwen3:14b | Apache-2.0 |
| Modello vision per il QA visivo del fumetto (Qwen2.5-VL 7B) | ollama | qwen2.5vl:7b | Apache-2.0 |
| Embedding per la memoria semantica | ollama | nomic-embed-text | Apache-2.0 |
| Stable Diffusion XL base 1.0 | hf |  | CreativeML Open RAIL++-M (uso commerciale consentito con restrizioni d'uso) |
| DreamShaper XL Turbo v2.1 (illustrazione e fumetto, 8 passi) | hf |  | CreativeML Open RAIL++-M (uso commerciale consentito con restrizioni d'uso) |
| Real-ESRGAN x4plus anime 6B (ingrandimento nitido di vignette e immagini) | hf |  | BSD-3-Clause |
| Depth Anything V2 Small (profondita delle immagini: camera 3D nelle animazioni) | hf |  | Apache-2.0 |
| IP-Adapter Plus SDXL (ViT-H) | hf |  | Apache-2.0 |
| CLIP Vision ViT-H/14 | hf |  | MIT |
| ACE-Step v1 3.5B (musica) | hf |  | Apache-2.0 |
| Stable Audio 3 Small SFX (effetti, Foley, ambienze) | hf |  | Stability AI Community License (commerciale gratuito sotto 1 M$ di ricavi annui) |
| Encoder testo T5Gemma per Stable Audio 3 | hf |  | Gemma Terms of Use (tramite Stable Audio 3) |
| Wan 2.1 T2V 1.3B | hf |  | Apache-2.0 |
| Encoder testo UMT5-XXL fp8 (Wan) | hf |  | Apache-2.0 |
| Wan 2.2 TI2V 5B (image-to-video, 8 GB VRAM con offload) | hf |  | Apache-2.0 |
| LTX-Video 2B 0.9.8 distillato (image-to-video leggero: GPU AMD/ROCm, NVIDIA o CPU) | hf |  | LTX-Video Open Weights License 0.X |
| Encoder testo T5-XXL fp8 (per LTX-Video) | hf |  | Apache-2.0 |
| VAE Wan 2.2 | hf |  | Apache-2.0 |
| Wan 2.1 VACE 1.3B (video da immagine di riferimento) | hf |  | Apache-2.0 |
| VAE Wan 2.1 | hf |  | Apache-2.0 |
| Voce italiana 'Paola' (medium) | hf |  | vedi MODEL_CARD della voce |
| Voce italiana 'Riccardo' (x_low) | hf |  | vedi MODEL_CARD della voce |

## Font inclusi nell'applicazione

| Font | Uso | Licenza |
| --- | --- | --- |
| EB Garamond (Regular, Italic, SemiBold, Bold, Bold Italic) | testo e titoli dei libri impaginati, copertine | SIL Open Font License 1.1 (`assets/fonts/OFL_EBGaramond.txt`) |
| Montserrat (Regular, SemiBold, Bold) | titoli di copertina e dorso | SIL Open Font License 1.1 (`assets/fonts/OFL_Montserrat.txt`) |
| Comic Neue (Regular, Italic, Bold, Bold Italic) | lettering di balloon e didascalie del fumetto | SIL Open Font License 1.1 (`assets/fonts/OFL_ComicNeue.txt`) |
| Bangers | onomatopee (SFX) del fumetto | SIL Open Font License 1.1 (`assets/fonts/OFL_Bangers.txt`) |
| Courier Prime (Regular, Bold, Italic) | sceneggiatura in formato standard (PDF Courier 12) | SIL Open Font License 1.1 (`assets/fonts/OFL_CourierPrime.txt`) |

I font vengono incorporati (subset) nei PDF generati, come consentito dalla OFL.
