"""Prepare, run, resume and export the assignment benchmark."""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sensitive_extractor.benchmark import (  # noqa: E402
    PINNED_MODEL,
    Benchmark,
    load_experiment,
    ner_fingerprint,
)  # noqa: E402
from sensitive_extractor.benchmark_store import BenchmarkStore  # noqa: E402
from sensitive_extractor.dataset import prepare_dataset  # noqa: E402
from sensitive_extractor.extractor import SensitiveExtractor  # noqa: E402
from sensitive_extractor.llm import OpenAIExtractor  # noqa: E402
from sensitive_extractor.nlp import build_pipeline  # noqa: E402
from sensitive_extractor.storage import RunStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=None)
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("prepare")
    prepare.add_argument("--size", type=int, default=200)
    run = sub.add_parser("run")
    run.add_argument("--experiment-id")
    run.add_argument("--model", default=PINNED_MODEL)
    run.add_argument("--model-dir", type=Path)
    run.add_argument("--workers", type=int, default=3)
    run.add_argument("--retry-failed", action="store_true")
    run.add_argument("--recover", action="store_true")
    run.add_argument("--key-prompt", action="store_true")
    export = sub.add_parser("export")
    export.add_argument("experiment_id")
    export.add_argument("--output", type=Path)
    review = sub.add_parser("import-reviews")
    review.add_argument("experiment_id")
    review.add_argument("path", type=Path)
    sql = sub.add_parser("sql-export")
    sql.add_argument(
        "--output", type=Path, default=Path("data/benchmarks/SQLServer-import.sql")
    )
    args = parser.parse_args()
    os.chdir(ROOT)
    store = BenchmarkStore(RunStore(args.database_url))
    if args.command == "sql-export":
        from sensitive_extractor.benchmark_sql import export_sqlserver

        print(export_sqlserver(store, args.output))
        return 0
    if args.command == "prepare":
        records = prepare_dataset(store, ROOT / "data", args.size)
        print(f"Prepared {len(records)} distinct sourced texts in the database.")
        return 0
    if args.command == "export":
        from sensitive_extractor.benchmark_report import export_experiment

        path = export_experiment(store, args.experiment_id, args.output)
        print(f"Exported benchmark to {path}")
        return 0
    if args.command == "import-reviews":
        from sensitive_extractor.benchmark_review import import_reviews

        print(
            f"Imported {import_reviews(store, args.experiment_id, args.path)} completed reviews."
        )
        return 0
    if args.key_prompt and not os.environ.get("OPENAI_API_KEY"):
        os.environ["OPENAI_API_KEY"] = getpass.getpass("OpenAI benchmark key: ").strip()
    if not os.environ.get("OPENAI_API_KEY"):
        raise SystemExit("Set OPENAI_API_KEY or use --key-prompt.")
    if args.experiment_id:
        snapshot = load_experiment(store, args.experiment_id)
        model = snapshot["model"]
        documents = store.documents(snapshot)
    else:
        model = args.model
        documents = store.documents()
    if not documents:
        raise SystemExit("Prepare the corpus first with the prepare command.")
    model_dir = args.model_dir
    if model_dir is None:
        from stanza.resources.common import DEFAULT_MODEL_DIR

        model_dir = Path(DEFAULT_MODEL_DIR)
    print("Loading Armenian NER and recording source/model fingerprints...", flush=True)
    fingerprint = ner_fingerprint(model_dir)
    extractor = SensitiveExtractor(nlp=build_pipeline(model_dir=str(model_dir)))
    provider = OpenAIExtractor(extractor.phrases, model=model)
    benchmark = Benchmark(store, extractor, provider, fingerprint)
    experiment = (
        load_experiment(store, args.experiment_id)
        if args.experiment_id
        else benchmark.create(documents)
    )
    print(f"EXPERIMENT_ID={experiment['id']}", flush=True)

    def progress(done, total, result):
        print(
            f"{done}/{total} {result['status']} {result['document_id'][:12]}",
            flush=True,
        )

    result = benchmark.run(
        experiment["id"], args.workers, args.retry_failed, args.recover, progress
    )
    print(f"Benchmark status: {result['status']}", flush=True)
    from sensitive_extractor.benchmark_report import export_experiment

    print(
        f"Report and exports: {export_experiment(store, experiment['id'])}", flush=True
    )
    return 0 if result["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
