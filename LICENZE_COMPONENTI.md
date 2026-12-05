# Licenze dei componenti

Local AI Creative Studio non ridistribuisce motori o modelli: l'installer li scarica dalle fonti ufficiali
e ne verifica lo SHA-256. Ogni esecuzione registra provider, modello, seed e licenza (tabella provider_runs).

**Attenzione (sez. 43 del documento master):** l'uso commerciale dei contenuti generati dipende dalla licenza
di ciascun modello. Le licenze "Apache-2.0" e "MIT" lo consentono; "CreativeML Open RAIL++-M" (SDXL) lo
consente con restrizioni d'uso; le voci Piper hanno licenze per singola voce (vedi MODEL_CARD).
FFmpeg (build GPL), ComfyUI, Piper e Blender sono GPL-3.0: vengono eseguiti come programmi separati.

| Componente | Tipo | Versione | Licenza |
| --- | --- | --- | --- |
| uv (gestore Python e pacchetti) | github | 0.13.13 | MIT OR Apache-2.0 |
| Python 3.12 (gestito da uv) | uv-python | 3.12 | PSF-2.0 |
| Ambiente Python dell'app | venv |  | vari (vedi LICENZE_COMPONENTI.md) |
| Ollama (LLM locali) | github | v0.40.21 | MIT |
| FFmpeg (montaggio, audio, QC) | github | autobuild-2026-12-04-12-45 | GPL-3.0 |
| Godot Engine 4.7.2 | github | 4.7.2-stable | MIT |
| ComfyUI 0.47.2 (immagini, video, musica) | git-archive | v0.47.2 | GPL-3.0 |
| Nodi IP-Adapter per ComfyUI | git-archive | a0f451a5113cf9becb0847b92884cb10cbdec0ef | GPL-3.0 |
| Piper TTS 1.9.0 | pip |  | GPL-3.0 |
| Demucs (separazione stems) | pip |  | MIT |
| Blender (opzionale, via winget) | winget |  | GPL-3.0 |
| LLM principale (secondo il profilo hardware) | ollama | qwen3:4b, qwen3:8b, qwen3:14b | Apache-2.0 |
| Embedding per la memoria semantica | ollama | nomic-embed-text | Apache-2.0 |
| Modello vision per il QA del fumetto (profilo COMIC) | ollama | qwen2.5vl:7b | Apache-2.0 |
| Stable Diffusion XL base 1.0 | hf |  | CreativeML Open RAIL++-M (uso commerciale consentito con restrizioni d'uso) |
| IP-Adapter Plus SDXL (ViT-H) | hf |  | Apache-2.0 |
| CLIP Vision ViT-H/14 | hf |  | MIT |
| ACE-Step v1 3.5B (musica) | hf |  | Apache-2.0 |
| Wan 2.1 T2V 1.3B | hf |  | Apache-2.0 |
| Encoder testo UMT5-XXL fp8 (Wan) | hf |  | Apache-2.0 |
| VAE Wan 2.1 | hf |  | Apache-2.0 |
| Voce italiana 'Paola' (medium) | hf |  | vedi MODEL_CARD della voce |
| Voce italiana 'Riccardo' (x_low) | hf |  | vedi MODEL_CARD della voce |

## Dipendenze Python dell'applicazione

Versioni e hash SHA-256 in `requirements.lock` (licenze permissive: MIT, BSD, Apache-2.0, HPND per Pillow, BSD per ReportLab).

## Font inclusi nell'applicazione

| Font | Uso | Licenza |
| --- | --- | --- |
| EB Garamond (Regular, Italic, SemiBold, Bold, Bold Italic) | testo e titoli dei libri impaginati, copertine | SIL Open Font License 1.1 (`assets/fonts/OFL_EBGaramond.txt`) |
| Montserrat (Regular, SemiBold, Bold) | titoli di copertina e dorso | SIL Open Font License 1.1 (`assets/fonts/OFL_Montserrat.txt`) |
| Comic Neue (Regular, Italic, Bold, Bold Italic) | lettering di balloon e didascalie del fumetto | SIL Open Font License 1.1 (`assets/fonts/OFL_ComicNeue.txt`) |
| Bangers | onomatopee (SFX) del fumetto | SIL Open Font License 1.1 (`assets/fonts/OFL_Bangers.txt`) |

I font vengono incorporati (subset) nei PDF generati, come consentito dalla OFL.
