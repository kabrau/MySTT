from __future__ import annotations

import json
import os
import shutil
from dataclasses import asdict, dataclass, fields
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent

# Onde ficam os dados do usuário (config, latências, log, .env).
# MYSTT_DATA_DIR permite rodar/testar sem tocar na configuração real.
DATA_DIR = Path(os.environ.get("MYSTT_DATA_DIR") or APP_DIR).expanduser()
try:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
except OSError:
    DATA_DIR = APP_DIR

CONFIG_PATH = DATA_DIR / "config.json"
CONFIG_BACKUP_PATH = DATA_DIR / "config.json.bak"
ENV_PATH = DATA_DIR / ".env"

DEFAULT_REFINE_PROMPT = (
    "Você é um revisor de transcrições de voz.\n"
    "Sua única tarefa é limpar e ajustar o texto transcrito, mantendo fielmente "
    "o sentido, o tom e a intenção originais de quem falou.\n\n"
    "Regras obrigatórias:\n"
    "- Corrija pontuação, acentuação, capitalização e concordância básica.\n"
    "- Remova vícios de fala, hesitações e repetições acidentais "
    "(ex: 'ééé', 'hã', 'tipo', palavras repetidas sem querer).\n"
    "- Preserve termos técnicos, siglas, nomes próprios e palavras em inglês.\n"
    "- NÃO responda a perguntas presentes no texto, NÃO explique nada e "
    "NÃO adicione introduções, comentários ou aspas ao redor.\n"
    "- Retorne EXCLUSIVAMENTE o texto final ajustado."
)

STT_MODELS = [
    "openai/whisper-large-v3-turbo",
    "openai/whisper-large-v3",
    "openai/whisper-1",
    "openai/gpt-4o-mini-transcribe",
    "openai/gpt-4o-transcribe",
    "google/gemini-3.5-transcribe",
    "nvidia/parakeet-tdt-0.6b-v3",
    "deepgram/nova-3",
    "elevenlabs/scribe-v2",
    "mistralai/voxtral-mini-transcribe",
]

REFINE_MODELS = [
    "openai/gpt-4o-mini",
    "anthropic/claude-haiku-5.5",
    "google/gemini-2.5-flash",
    "deepseek/deepseek-v4.1-flash",
    "qwen/qwen3.7-flash",
]

# Sugestões de código de idioma (pode digitar qualquer código ISO-639-1)
LANGUAGE_CODES = ["pt", "en", "es", "fr", "de", "it", "ja", "zh", "ru", "auto"]

_LANGUAGE_ALIASES = {
    "portugues": "pt",
    "português": "pt",
    "brasileiro": "pt",
    "ingles": "en",
    "inglês": "en",
    "espanhol": "es",
    "frances": "fr",
    "francês": "fr",
    "alemao": "de",
    "alemão": "de",
    "italiano": "it",
    "japones": "ja",
    "japonês": "ja",
    "chines": "zh",
    "chinês": "zh",
    "russo": "ru",
    "automatico": "auto",
    "automático": "auto",
    "detectar": "auto",
    "": "auto",
}


def normalize_language(value: str) -> str:
    """Aceita 'pt', 'Português', 'auto'... e devolve um código ISO-639-1."""
    text = (value or "").strip().lower()
    if text in _LANGUAGE_ALIASES:
        return _LANGUAGE_ALIASES[text]
    if 2 <= len(text) <= 3 and text.isalpha():
        return text
    return "auto"


@dataclass
class AppConfig:
    api_key: str = ""
    stt_model: str = "openai/whisper-large-v3-turbo"
    language: str = "pt"
    enable_refine: bool = True
    refine_model: str = "openai/gpt-4o-mini"
    refine_prompt: str = DEFAULT_REFINE_PROMPT
    input_device: int | None = None
    always_on_top: bool = True
    play_sounds: bool = True
    window_x: int | None = None
    window_y: int | None = None

    # Atalho global (funciona com o app sem foco)
    hotkey_enabled: bool = True
    hotkey: str = "ctrl+shift+enter"

    # Botão flutuante no canto da tela
    show_floating_button: bool = True
    floating_x: int | None = None
    floating_y: int | None = None

    # Comportamento
    auto_paste: bool = False
    show_panel_on_start: bool = True
    show_tray_icon: bool = True

    # Teto de preço (US$ por milhão de tokens de entrada) para sugerir modelos de ajuste
    max_refine_price: float = 0.15


def _read_env_key() -> str:
    env_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if env_key:
        return env_key

    if ENV_PATH.exists():
        try:
            for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == "OPENROUTER_API_KEY":
                    return v.strip().strip('"').strip("'")
        except OSError:
            pass
    return ""


def _coerce(value, default):
    """Converte um valor do config.json para o tipo do campo (ou volta ao padrão)."""
    if default is None:  # campos opcionais: int | None
        if value is None or isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    if isinstance(default, bool):
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "sim", "on")
        if isinstance(value, (int, float)):
            return bool(value)
        return default

    if isinstance(default, int):
        if isinstance(value, bool):
            return default
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    if isinstance(default, float):
        if isinstance(value, bool):
            return default
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    if isinstance(default, str):
        return value if isinstance(value, str) else default

    return value if isinstance(value, type(default)) else default


def _read_json_file(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def load_config() -> AppConfig:
    data = _read_json_file(CONFIG_PATH) if CONFIG_PATH.exists() else {}
    if not data and CONFIG_BACKUP_PATH.exists():
        # rede de segurança: config principal apagado/corrompido -> última versão boa
        data = _read_json_file(CONFIG_BACKUP_PATH)

    defaults = AppConfig()
    values: dict = {}
    for field in fields(AppConfig):
        if field.name in data:
            values[field.name] = _coerce(data[field.name], getattr(defaults, field.name))

    try:
        config = AppConfig(**values)
    except (TypeError, ValueError):
        # config.json editado à mão/corrompido: volta para os padrões
        config = AppConfig()

    if not config.api_key:
        config.api_key = _read_env_key()

    return config


def save_config(config: AppConfig) -> None:
    """Grava de forma atômica e mantém uma cópia da versão anterior (.bak)."""
    payload = json.dumps(asdict(config), indent=2, ensure_ascii=False)

    # cópia de segurança da configuração atual antes de sobrescrever
    try:
        if CONFIG_PATH.exists():
            shutil.copy2(CONFIG_PATH, CONFIG_BACKUP_PATH)
    except OSError:
        pass

    tmp_path = CONFIG_PATH.with_suffix(".json.tmp")
    try:
        tmp_path.write_text(payload, encoding="utf-8")
        tmp_path.replace(CONFIG_PATH)
    except OSError:
        # Último recurso: grava direto no destino
        CONFIG_PATH.write_text(payload, encoding="utf-8")
