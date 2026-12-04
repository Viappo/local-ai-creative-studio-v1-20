I workflow predefiniti sono in workflows/library/ e vengono registrati automaticamente all'avvio (versionati).

Per aggiungere un workflow personalizzato: in ComfyUI usa "Export (API)", poi registralo via
POST /api/projects/{pid}/visual-workflows con i binding come percorsi JSON, ad esempio
{"prompt":["6","inputs","text"],"negative_prompt":["7","inputs","text"],"seed":["3","inputs","seed"],
 "width":["5","inputs","width"],"height":["5","inputs","height"]}.
Per l'identita del personaggio: {"ipadapter":{"image":["22","inputs","image"],"strength":["23","inputs","weight"]}}
oppure "reference_image" con un nodo LoadImage. Sistema > Motori mostra i workflow disponibili;
GET /api/visual-workflows/{id}/validate verifica nodi e modelli richiesti.
