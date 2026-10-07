"""Chamada ao Gemini com urllib, sem guardar a conversa."""

import http.client
import json
import os
import urllib.error
import urllib.request


class NaoConfigurado(Exception):
    def __init__(self):
        super().__init__("O assistente não está configurado neste servidor.")


class LimiteDeUso(Exception):
    def __init__(self):
        super().__init__("O assistente atingiu o limite de uso. Tente de novo em alguns minutos.")


class FalhaAssistente(Exception):
    def __init__(self):
        super().__init__("Não consegui falar com o assistente. Tente de novo.")


def gerar(sistema, mensagens, modelos=None):
    # Devolve o dicionário decodificado e o modelo que respondeu.
    chave = os.getenv("GEMINI_API_KEY")
    if not chave:
        raise NaoConfigurado()
    if modelos is None:
        modelos = [modelo.strip() for modelo in os.getenv(
            "GEMINI_MODEL", "gemini-3.8-flash,gemini-3.5-flash",
        ).split(",") if modelo.strip()]
    corpo = {
        "system_instruction": {"parts": [{"text": sistema}]},
        "contents": [{"role": "user" if m["papel"] == "usuario" else "model",
                      "parts": [{"text": m["texto"]}]} for m in mensagens],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
            "responseSchema": {
                "type": "OBJECT", "required": ["resposta", "proposta"],
                "properties": {
                    "resposta": {"type": "STRING"},
                    "proposta": {
                        "type": "ARRAY", "items": {
                            "type": "OBJECT", "required": ["disciplina_id", "itens"],
                            "properties": {
                                "disciplina_id": {"type": "INTEGER"},
                                "itens": {"type": "ARRAY", "items": {
                                    "type": "OBJECT", "required": ["dia_semana", "hora_inicio", "hora_fim"],
                                    "properties": {
                                        "dia_semana": {"type": "INTEGER"},
                                        "hora_inicio": {"type": "STRING"},
                                        "hora_fim": {"type": "STRING"},
                                        "sala_id": {"type": "INTEGER"},
                                    },
                                }},
                            },
                        },
                    },
                },
            },
        },
    }
    for modelo in modelos:
        requisicao = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent",
            data=json.dumps(corpo).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": chave},
            method="POST",
        )
        try:
            with urllib.request.urlopen(requisicao, timeout=20) as resposta:
                dados = json.loads(resposta.read().decode("utf-8"))
            texto = "".join(parte["text"] for parte in dados["candidates"][0]["content"]["parts"] if "text" in parte)
            resultado = json.loads(texto)
            if not isinstance(resultado, dict):
                raise FalhaAssistente()
            return resultado, modelo
        except urllib.error.HTTPError as erro:
            if erro.code == 429:
                raise LimiteDeUso() from None
            if erro.code == 503:
                continue
            raise FalhaAssistente() from None
        except TimeoutError:
            continue
        except urllib.error.URLError as erro:
            if isinstance(erro.reason, TimeoutError):
                continue
            raise FalhaAssistente() from None
        except (OSError, http.client.HTTPException, ValueError, KeyError, IndexError, TypeError):
            raise FalhaAssistente() from None
    raise FalhaAssistente()
