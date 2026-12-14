"""Thin Gemini REST client (embeddings + JSON generation). No SDK dependency."""
from __future__ import annotations

import base64
import json
import time
from typing import List, Optional, Tuple

import httpx

BASE = "https://generativelanguage.googleapis.com/v1beta/models"


class GeminiError(RuntimeError):
    pass


class Gemini:
    def __init__(self, api_key: str, model: str, embed_model: str):
        self.key, self.model, self.embed_model = api_key, model, embed_model

    def _post(self, url: str, body: dict, timeout: float = 120, kind: str = "generate") -> dict:
        from ..trust import budget

        b = budget.current()
        if b:
            b.charge_gemini(kind)  # raises BudgetExceeded before spending
        # API key goes in a header, never in the URL (URLs end up in proxy/server logs)
        headers = {"x-goog-api-key": self.key}
        for attempt in range(4):
            r = httpx.post(url, headers=headers, json=body, timeout=timeout)
            if r.status_code in (429, 500, 502, 503) and attempt < 3:
                time.sleep(2 ** attempt * 2)  # respect rate limits with back-off
                continue
            if r.status_code >= 400:
                raise GeminiError(f"Gemini {r.status_code}: {r.text[:300]}")
            return r.json()
        raise GeminiError("Gemini: retries exhausted")

    def embed(self, texts: List[str], task_type: str = "SEMANTIC_SIMILARITY") -> List[List[float]]:
        out: List[List[float]] = []
        model = f"models/{self.embed_model}"
        for i in range(0, len(texts), 100):
            chunk = texts[i : i + 100]
            body = {
                "requests": [
                    {"model": model, "content": {"parts": [{"text": t or " "}]}, "taskType": task_type}
                    for t in chunk
                ]
            }
            data = self._post(f"{BASE}/{self.embed_model}:batchEmbedContents", body, kind="embed")
            out.extend(e["values"] for e in data["embeddings"])
        return out

    def generate_json(
        self,
        prompt: str,
        schema: dict,
        temperature: float = 0.1,
        images: Optional[List[Tuple[str, bytes]]] = None,
    ) -> object:
        parts: list = [{"text": prompt}]
        for mime, raw in images or []:
            parts.append({"inlineData": {"mimeType": mime or "image/png", "data": base64.b64encode(raw).decode("ascii")}})
        body = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "temperature": temperature,
                "responseMimeType": "application/json",
                "responseSchema": schema,
            },
        }
        data = self._post(f"{BASE}/{self.model}:generateContent", body, timeout=180,
                          kind="vision" if images else "generate")
        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text)
        except (KeyError, IndexError, json.JSONDecodeError) as e:
            raise GeminiError(f"Unexpected Gemini response: {str(data)[:300]}") from e
