"""Run and persist independent NER/OpenAI comparisons."""

from __future__ import annotations

import threading
import time

from .comparison import compare_entities
from .llm import PROMPT_VERSION, OpenAIExtractor, ProviderError
from .storage import RunStore


class Experiment:
    def __init__(self, extractor, store: RunStore, provider=None, extraction_lock=None):
        self.extractor = extractor
        self.store = store
        self.provider = provider or OpenAIExtractor(extractor.phrases)
        self.lock = extraction_lock or threading.Lock()

    def configuration(self) -> dict:
        return {
            "openai_configured": self.provider.configured,
            "model": self.provider.model,
            "database": self.store.kind,
            "ner_mode": "stanza + rules"
            if self.extractor.nlp is not None
            else "rules only",
            "prompt_version": PROMPT_VERSION,
        }

    def run(self, text: str, run_id: str, use_openai: bool) -> dict:
        previous = self.store.get(run_id)
        if previous:
            if previous["input_text"] != text or previous["use_openai"] != use_openai:
                raise ValueError(
                    "This request ID was already used for a different comparison."
                )
            return previous
        if use_openai and not self.provider.configured:
            raise ProviderError(
                "Set OPENAI_API_KEY on the server and restart to enable OpenAI comparisons."
            )
        run = {
            "id": run_id,
            "input_text": text,
            "status": "running",
            "use_openai": use_openai,
            "ner": [],
            "llm": None,
            "comparison": None,
            "error": None,
            "model": self.provider.model if use_openai else None,
            "ner_mode": self.configuration()["ner_mode"],
            "prompt_version": PROMPT_VERSION,
        }
        if not self.store.create(run):
            previous = self.store.get(run_id)
            if previous["input_text"] != text or previous["use_openai"] != use_openai:
                raise ValueError(
                    "This request ID was already used for a different comparison."
                )
            return previous
        started = time.perf_counter()
        try:
            with self.lock:
                run["ner"] = [span.to_dict() for span in self.extractor.extract(text)]
            run["ner_ms"] = round((time.perf_counter() - started) * 1000, 1)
            self.store.update(run)
            if use_openai:
                llm_started = time.perf_counter()
                result = self.provider.extract(text)
                run["llm_ms"] = round((time.perf_counter() - llm_started) * 1000, 1)
                run["llm"] = result.pop("entities")
                run.update(result)
                run["comparison"] = compare_entities(run["ner"], run["llm"])
            run["status"] = "completed" if use_openai else "ner_only"
        except ProviderError as exc:
            run["status"] = "failed"
            run["error"] = str(exc)
        except Exception:
            run["status"] = "failed"
            run["error"] = (
                "Extraction failed. Check the installed models and server configuration."
            )
        run["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)
        self.store.update(run)
        return run
