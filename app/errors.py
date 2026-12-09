"""Turn Python/yt-dlp/ffmpeg errors into messages she can act on (shown in the toasts and on the video)."""
import re
import subprocess

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_YTDLP_PREFIX = re.compile(r"^(ERROR:\s*)?(\[[^\]]+\]\s*)?([\w-]{6,}:\s*)?")

# components that ship with the installer only: an automatic update cannot add them
MISSING = {
    "yt_dlp": "baixar vídeos do YouTube",
    "faster_whisper": "transcrever o vídeo",
    "ctranslate2": "transcrever o vídeo",
    "anthropic": "usar o Claude",
    "docx": "ler e exportar arquivos do Word",
    "numpy": "trabalhar com o áudio",
}

GET_FILE = "Baixe o vídeo e use “Arquivo…” no lugar do link."
RULES = [  # (pieces of the original message, lowercase) -> message
    (("private video",), "Esse vídeo é privado no YouTube, então o app não consegue baixar. " + GET_FILE),
    (("members-only", "join this channel", "available to this channel's members"),
     "Esse vídeo é só para membros do canal. " + GET_FILE),
    (("confirm your age", "age-restricted", "inappropriate for some users"),
     "O YouTube só libera esse vídeo com login (restrição de idade). " + GET_FILE),
    (("not a bot",), "O YouTube bloqueou o download por um tempo. Tente de novo mais tarde, ou: " + GET_FILE),
    (("premieres in", "live event will begin", "this live event"),
     "Esse vídeo ainda não foi publicado (estreia ou ao vivo). Tente depois que ele estiver no ar."),
    (("video unavailable", "this video is not available", "has been removed", "video has been terminated"),
     "Esse vídeo não está disponível no YouTube (removido, bloqueado ou link errado). Confira o link."),
    (("is not a valid url", "unsupported url", "no video formats found"),
     "Esse link não é de um vídeo do YouTube. Abra o vídeo e copie o link da barra de endereço."),
    (("http error 403",), "O YouTube recusou o download (erro 403). Tente de novo em alguns minutos, ou: " + GET_FILE),
    (("too many requests", "http error 429"),
     "O serviço recusou por excesso de pedidos seguidos. Espere alguns minutos e tente de novo."),
    (("read timed out", "readtimeout"),
     "O serviço demorou demais para responder (a internet está ok: o servidor do outro lado está lento). "
     "Tente de novo em alguns minutos."),
    (("getaddrinfo failed", "failed to resolve", "name or service not known", "network is unreachable",
      "max retries exceeded", "connection aborted", "connection reset", "connectionerror", "timed out",
      "no route to host", "temporary failure in name resolution"),
     "Sem conexão com a internet (ou ela caiu no meio). Confira a conexão e tente de novo."),
    (("no space left on device", "errno 28", "não há espaço"),
     "O disco está cheio. Libere espaço e tente de novo."),
    (("out of memory", "cudaerrormemoryallocation", "cublas_status_alloc_failed"),
     "A placa de vídeo ficou sem memória para transcrever. Em Configurações, troque a transcrição para CPU "
     "ou escolha um modelo menor, e tente de novo."),
]


def friendly(e: BaseException) -> str:
    """Message for the person using the app. Messages the app already wrote in Portuguese pass through.
    Every error that goes through here is also written to the log of the Diagnóstico button (app/diag.py)."""
    msg = _friendly(e)
    try:
        from . import diag
        diag.record(e, msg)
    except Exception:  # noqa: BLE001 - logging must never hide the error itself
        pass
    return msg


def _friendly(e: BaseException) -> str:
    if isinstance(e, ImportError):
        quoted = re.findall(r"'([^']+)'", str(e))
        root = (getattr(e, "name", None) or (quoted[0] if quoted else "?")).split(".")[0]
        what = MISSING.get(root, "esta função")
        return (f"Falta um componente do app para {what} ({root}). Baixe e rode o instalador mais recente do "
                "Dubstudio: as atualizações automáticas não trazem componentes novos.")
    if isinstance(e, subprocess.CalledProcessError):
        cmd = " ".join(map(str, e.cmd)) if isinstance(e.cmd, (list, tuple)) else str(e.cmd)
        if "ffmpeg" in cmd.lower() or "ffprobe" in cmd.lower():
            return ("Não deu para ler o arquivo do vídeo (corrompido, incompleto ou num formato que o ffmpeg não "
                    "abre). Tente baixar o vídeo de novo ou converter para MP4.")
    msg = _ANSI.sub("", str(e)).strip()
    low = msg.lower()
    for keys, text in RULES:
        if any(k in low for k in keys):
            return text
    if isinstance(e, PermissionError):
        return (f"O Windows não deixou abrir ou gravar {e.filename or 'um arquivo'}. Feche o arquivo se ele estiver "
                "aberto em outro programa e tente de novo.")
    if isinstance(e, FileNotFoundError) and e.filename:
        return f"Arquivo não encontrado: {e.filename}. Ele foi movido ou apagado?"
    msg = _YTDLP_PREFIX.sub("", msg, count=1) if msg.startswith("ERROR:") else msg
    return msg or f"Erro inesperado ({e.__class__.__name__})."
