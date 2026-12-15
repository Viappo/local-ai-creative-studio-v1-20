"""Errori applicativi con messaggio leggibile per l'utente (sez. 43)."""


class StudioError(Exception):
    status = 400
    code = "errore"

    def __init__(self, message: str, *, hint: str | None = None, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.details = details or {}

    def payload(self) -> dict:
        out = {"error": self.code, "message": self.message}
        if self.hint:
            out["hint"] = self.hint
        if self.details:
            out["details"] = self.details
        return out


class NotFound(StudioError):
    status = 404
    code = "non_trovato"


class InvalidInput(StudioError):
    status = 422
    code = "input_non_valido"


class Conflict(StudioError):
    status = 409
    code = "conflitto"


class ProviderUnavailable(StudioError):
    """Motore installato ma non raggiungibile (es. Ollama spento)."""

    status = 503
    code = "motore_non_raggiungibile"


class EngineNotInstalled(StudioError):
    """Componente o modello non installato: si risolve con INSTALLA/AGGIORNA o dalla pagina Sistema."""

    status = 503
    code = "componente_non_installato"


class NotImplementedYet(StudioError):
    """Funzione dichiarata nella roadmap ma non ancora disponibile: mai simulata."""

    status = 501
    code = "non_ancora_disponibile"


class ProviderError(StudioError):
    status = 502
    code = "errore_motore"


class MigrationError(StudioError):
    status = 500
    code = "migrazione_fallita"


class InsufficientResources(StudioError):
    """Il lavoro richiede piu memoria (VRAM/RAM) di quella disponibile su questa macchina (sez. 38)."""

    status = 507
    code = "risorse_insufficienti"


class StorageOffline(StudioError):
    """Il disco di una categoria di dati non e collegato: nessuna scrittura altrove, nessuna cancellazione."""

    status = 503
    code = "disco_scollegato"


class JobCanceled(StudioError):
    """Il lavoro in corso e stato fermato dall'utente (FERMA PIPELINE / ANNULLA): quello gia fatto resta."""

    status = 409
    code = "annullato"
