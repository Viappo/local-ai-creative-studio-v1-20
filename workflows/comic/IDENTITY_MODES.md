# Controlli di identita in ordine
1. IPAdapter: usare binding `ipadapter.image`, `ipadapter.strength` e opzionalmente `ipadapter.settings`.
2. ControlNet: usare binding `controlnet.image`, `controlnet.strength` e `controlnet.settings` per parametri esposti dal workflow.
3. FaceID / InstantID: usare binding `faceid.image`, `faceid.strength` e `faceid.settings`.

Esempio bindings:
{"prompt":["6","inputs","text"],"seed":["3","inputs","seed"],"ipadapter":{"image":["20","inputs","image"],"strength":["21","inputs","weight"]},"controlnet":{"image":["30","inputs","image"],"strength":["31","inputs","strength"]},"faceid":{"image":["40","inputs","image"],"strength":["41","inputs","weight"]}}

I numeri/nodi sono esempi: vanno adattati al workflow API esportato dall'installazione locale. `/object_info` viene usato dal validatore per controllare se le classi di nodo richieste dal workflow sono disponibili nell'istanza ComfyUI locale.
