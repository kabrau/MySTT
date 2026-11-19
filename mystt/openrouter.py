from __future__ import annotations

import base64
import time
from dataclasses import dataclass

import httpx

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_HEADERS = {
    "HTTP-Referer": "https://github.com/mystt-windows",
    "X-Title": "MyStt",
}


class OpenRouterError(Exception):
    """Erro amigável retornado pela integração com a OpenRouter."""


# Filtros para não sugerir modelos que não são de conversa no campo de ajuste
_NON_CHAT_HINTS = (
    ":batch",
    "lyria",
    "tts",
    "embed",
    "moderation",
    "whisper",
    "transcribe",
    "rerank",
    "guard",
)


@dataclass
class TranscriptionResult:
    text: str
    cost: float | None = None
    seconds: float | None = None


@dataclass
class RefineResult:
    text: str
    cost: float | None = None


def _extract_error_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
        err = payload.get("error")
        if isinstance(err, dict):
            msg = err.get("message") or err.get("code")
            if msg:
                return str(msg)
        elif isinstance(err, str):
            return err
        if "message" in payload:
            return str(payload["message"])
    except Exception:
        pass
    text = response.text.strip()
    return text[:200] if text else f"HTTP {response.status_code}"


def _format_http_error(response: httpx.Response, etapa: str) -> OpenRouterError:
    detail = _extract_error_message(response)
    code = response.status_code
    if code == 401:
        return OpenRouterError("API Key da OpenRouter inválida ou revogada. Confira nas configurações.")
    if code == 402:
        return OpenRouterError("Sem créditos suficientes na conta OpenRouter.")
    if code == 429:
        return OpenRouterError(f"Limite de requisições atingido na OpenRouter ({detail}). Tente novamente em instantes.")
    return OpenRouterError(f"Erro na {etapa} (HTTP {code}): {detail}")


def transcribe_audio(
    api_key: str,
    wav_bytes: bytes,
    model: str = "openai/whisper-large-v3-turbo",
    language: str = "pt",
) -> TranscriptionResult:
    if not api_key.strip():
        raise OpenRouterError("Configure sua API Key da OpenRouter antes de gravar.")

    audio_b64 = base64.b64encode(wav_bytes).decode("ascii")
    body: dict = {
        "model": model.strip() or "openai/whisper-large-v3-turbo",
        "input_audio": {
            "data": audio_b64,
            "format": "wav",
        },
        "temperature": 0,
    }
    if language and language.strip().lower() != "auto":
        body["language"] = language.strip()

    headers = {
        **DEFAULT_HEADERS,
        "Authorization": f"Bearer {api_key.strip()}",
        "Content-Type": "application/json",
    }

    try:
        with httpx.Client(timeout=httpx.Timeout(65.0, connect=15.0)) as client:
            response = client.post(
                f"{OPENROUTER_BASE_URL}/audio/transcriptions",
                headers=headers,
                json=body,
            )
    except httpx.TimeoutException as exc:
        raise OpenRouterError("Tempo esgotado na transcrição. Tente um áudio um pouco mais curto.") from exc
    except httpx.HTTPError as exc:
        raise OpenRouterError(f"Falha de conexão com a OpenRouter: {exc}") from exc

    if response.status_code >= 400:
        raise _format_http_error(response, "transcrição")

    try:
        data = response.json()
    except ValueError as exc:
        raise OpenRouterError("A OpenRouter retornou uma resposta inesperada na transcrição.") from exc

    text = str(data.get("text", "")).strip()
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    cost = usage.get("cost") if isinstance(usage.get("cost"), (int, float)) else None
    seconds = usage.get("seconds") if isinstance(usage.get("seconds"), (int, float)) else None

    return TranscriptionResult(text=text, cost=cost, seconds=seconds)


def _fetch_catalog(params: dict | None = None) -> list[dict]:
    try:
        with httpx.Client(timeout=httpx.Timeout(25.0, connect=10.0)) as client:
            response = client.get(
                f"{OPENROUTER_BASE_URL}/models",
                params=params or {},
                headers=DEFAULT_HEADERS,
            )
    except httpx.HTTPError as exc:
        raise OpenRouterError(f"Não consegui buscar a lista de modelos: {exc}") from exc

    if response.status_code >= 400:
        raise _format_http_error(response, "busca de modelos")

    try:
        data = response.json()
    except ValueError as exc:
        raise OpenRouterError("Resposta inesperada ao buscar a lista de modelos.") from exc

    items = data.get("data") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def fetch_stt_models() -> list[str]:
    """Modelos de transcrição disponíveis hoje na OpenRouter (catálogo público)."""
    catalog = _fetch_catalog({"output_modalities": "transcription"})
    return sorted({str(m.get("id")) for m in catalog if m.get("id")})


def _text_rows(catalog: list[dict]) -> list[tuple[float, str]]:
    rows: list[tuple[float, str]] = []
    for model in catalog:
        arch = model.get("architecture") or {}
        if "text" not in (arch.get("output_modalities") or []):
            continue
        if "text" not in (arch.get("input_modalities") or []):
            continue
        model_id = str(model.get("id") or "")
        if not model_id or model_id.startswith("openrouter/"):
            continue
        lowered = model_id.lower()
        # tira modelos que não são de conversa (batch, áudio/música, embeddings…)
        if any(hint in lowered for hint in _NON_CHAT_HINTS):
            continue
        try:
            # guardamos em US$ por milhão de tokens (mesma unidade do limite do usuário)
            price = float((model.get("pricing") or {}).get("prompt") or 0) * 1_000_000
        except (TypeError, ValueError):
            price = 0.0
        rows.append((price, model_id))
    return rows


def _order_text_models(rows: list[tuple[float, str]], limit: int,
                       include: list[str] | None,
                       max_input_price: float | None = None) -> list[str]:
    price_by_id = {model_id: price for price, model_id in rows}

    if max_input_price is not None and max_input_price > 0:
        rows = [(price, mid) for price, mid in rows if price <= max_input_price]

    rows = sorted(rows, key=lambda item: (item[0] == 0.0, item[0], item[1]))

    ordered: list[str] = []
    for extra in include or []:
        if not extra or extra in ordered:
            continue
        price = price_by_id.get(extra)
        if price is None:
            continue
        if max_input_price is not None and max_input_price > 0 and price > max_input_price:
            continue
        ordered.append(extra)
    for _price, model_id in rows:
        if model_id not in ordered:
            ordered.append(model_id)
    return ordered[:limit] if limit else ordered


def _prices_from_catalog(catalog: list[dict]) -> dict[str, tuple[float, float]]:
    """id -> (US$ por milhão de tokens de entrada, US$ por milhão de saída)."""
    prices: dict[str, tuple[float, float]] = {}
    for model in catalog:
        arch = model.get("architecture") or {}
        if "text" not in (arch.get("output_modalities") or []):
            continue
        model_id = str(model.get("id") or "")
        if not model_id:
            continue
        pricing = model.get("pricing") or {}
        try:
            prices[model_id] = (
                float(pricing.get("prompt") or 0) * 1_000_000,
                float(pricing.get("completion") or 0) * 1_000_000,
            )
        except (TypeError, ValueError):
            continue
    return prices


def fetch_stt_models() -> list[str]:
    """Modelos de transcrição disponíveis hoje na OpenRouter (catálogo público)."""
    catalog = _fetch_catalog({"output_modalities": "transcription"})
    return sorted({str(m.get("id")) for m in catalog if m.get("id")})


def fetch_text_models(limit: int = 80, include: list[str] | None = None,
                      max_input_price: float | None = None) -> list[str]:
    """Modelos de chat (texto -> texto), dos mais baratos para os mais caros."""
    return _order_text_models(_text_rows(_fetch_catalog()), limit, include, max_input_price)


def fetch_text_catalog(
    limit: int = 80,
    include: list[str] | None = None,
    max_input_price: float | None = None,
) -> tuple[list[str], dict[str, tuple[float, float]]]:
    """Lista ordenada + tabela de preços, com uma única chamada ao catálogo."""
    catalog = _fetch_catalog()
    return (
        _order_text_models(_text_rows(catalog), limit, include, max_input_price),
        _prices_from_catalog(catalog),
    )


def measure_latency(api_key: str, model: str, timeout: float = 30.0) -> tuple[float | None, str]:
    """Tempo (ms) de uma chamada mínima de chat até a resposta chegar.

    Retorna (ms, mensagem_de_erro). Custa apenas os tokens mínimos da chamada.
    """
    if not api_key.strip():
        return None, "sem API Key"

    headers = {
        **DEFAULT_HEADERS,
        "Authorization": f"Bearer {api_key.strip()}",
        "Content-Type": "application/json",
    }
    body = {
        "model": model,
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 1,
        "temperature": 0,
    }

    start = time.perf_counter()
    try:
        with httpx.Client(timeout=httpx.Timeout(timeout, connect=10.0)) as client:
            response = client.post(
                f"{OPENROUTER_BASE_URL}/chat/completions", headers=headers, json=body
            )
    except httpx.TimeoutException:
        return None, "tempo esgotado"
    except httpx.HTTPError as exc:
        return None, str(exc)

    elapsed_ms = (time.perf_counter() - start) * 1000.0

    if response.status_code >= 400:
        return None, _extract_error_message(response)[:80]
    try:
        payload = response.json()
    except ValueError:
        return None, "resposta inválida"
    if not isinstance(payload.get("choices"), list):
        return None, "sem escolha na resposta"
    return elapsed_ms, ""


def refine_text(
    api_key: str,
    raw_text: str,
    model: str = "openai/gpt-4o-mini",
    system_prompt: str = "",
) -> RefineResult:
    if not raw_text.strip():
        return RefineResult(text="")

    headers = {
        **DEFAULT_HEADERS,
        "Authorization": f"Bearer {api_key.strip()}",
        "Content-Type": "application/json",
    }

    body = {
        "model": model.strip() or "openai/gpt-4o-mini",
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": f"Ajuste a transcrição abaixo:\n\n<transcricao>\n{raw_text}\n</transcricao>",
            },
        ],
    }

    try:
        with httpx.Client(timeout=httpx.Timeout(35.0, connect=15.0)) as client:
            response = client.post(
                f"{OPENROUTER_BASE_URL}/chat/completions",
                headers=headers,
                json=body,
            )
    except httpx.TimeoutException as exc:
        raise OpenRouterError("Tempo esgotado ao ajustar o texto.") from exc
    except httpx.HTTPError as exc:
        raise OpenRouterError(f"Falha de conexão ao ajustar o texto: {exc}") from exc

    if response.status_code >= 400:
        raise _format_http_error(response, "revisão do texto")

    try:
        data = response.json()
        choices = data.get("choices") or []
        content = choices[0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise OpenRouterError("Resposta inesperada ao ajustar o texto.") from exc

    cleaned = str(content).strip()
    for tag in ("<transcricao>", "</transcricao>"):
        cleaned = cleaned.replace(tag, "")
    cleaned = cleaned.strip()

    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    cost = usage.get("cost") if isinstance(usage.get("cost"), (int, float)) else None

    return RefineResult(text=cleaned or raw_text, cost=cost)
