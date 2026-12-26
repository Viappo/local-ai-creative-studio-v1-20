"""Mappa di profondita di un'immagine con Depth Anything V2 Small (Apache-2.0).

Script autonomo: lo esegue il Python di ComfyUI (che ha gia torch e transformers), non quello dello Studio.
Uso: python depth_worker.py CARTELLA_MODELLO IMMAGINE USCITA.png
L'uscita e una PNG in scala di grigi: bianco = vicino, nero = lontano.
"""

import sys


def main(model_dir: str, src: str, dst: str) -> None:
    import numpy as np
    import torch
    from PIL import Image
    from transformers import AutoImageProcessor, AutoModelForDepthEstimation

    torch.set_num_threads(max(1, (torch.get_num_threads() or 2)))
    proc = AutoImageProcessor.from_pretrained(model_dir, local_files_only=True)
    model = AutoModelForDepthEstimation.from_pretrained(model_dir, local_files_only=True).eval()
    img = Image.open(src).convert("RGB")
    with torch.no_grad():
        out = model(**proc(images=img, return_tensors="pt")).predicted_depth
        d = torch.nn.functional.interpolate(out.unsqueeze(1), size=(img.height, img.width), mode="bicubic",
                                            align_corners=False)[0, 0].float().numpy()
    lo, hi = np.percentile(d, 1), np.percentile(d, 99)
    d = np.clip((d - lo) / max(1e-6, hi - lo), 0, 1)
    Image.fromarray((d * 255).astype("uint8"), "L").save(dst)


if __name__ == "__main__":
    main(*sys.argv[1:4])
