"""Runner di Chatterbox Multilingual (Resemble AI, MIT) eseguito nell'ambiente 'tts'.

Legge da stdin un JSON {"language": "it", "items": [{"text", "output", "reference", "exaggeration",
"cfg_weight", "temperature", "seed"}...]} e scrive su stdout una riga JSON per ogni file prodotto.
Il modello si carica una sola volta per tutte le battute del lotto. Non importa codice dell'applicazione.
"""

import json
import sys


def main():
    job = json.loads(sys.stdin.read())
    import torch
    import torchaudio as ta
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = ChatterboxMultilingualTTS.from_pretrained(device=device)
    print(json.dumps({"event": "loaded", "device": device, "sample_rate": model.sr}), flush=True)
    for it in job["items"]:
        if it.get("seed") is not None:
            torch.manual_seed(int(it["seed"]))
        kw = {
            "language_id": it.get("language") or job.get("language", "it"),
            "exaggeration": float(it.get("exaggeration", 0.5)),
            "cfg_weight": float(it.get("cfg_weight", 0.5)),
            "temperature": float(it.get("temperature", 0.8)),
        }
        if it.get("reference"):
            kw["audio_prompt_path"] = it["reference"]
        wav = model.generate(it["text"], **kw)
        ta.save(it["output"], wav, model.sr)
        print(json.dumps({"event": "done", "output": it["output"], "samples": int(wav.shape[-1])}), flush=True)


if __name__ == "__main__":
    main()
