"""
CLI entry point (Ollama version).

Usage:
    python extract.py <invoice.pdf>
    python extract.py <invoice.pdf> --output result.json
    python extract.py <invoice.pdf> --model llama3.1

For a folder of invoices use batch.py.

Design choices:

1. argparse, not click. Click is nicer but adds a dependency for a 2-arg CLI.
   When the dependency would do more work than the code it replaces, skip it.

2. Print structured output to stdout, errors/progress to stderr. Standard UNIX
   pattern; makes the tool composable in pipelines:
       python extract.py x.pdf | jq '.invoice.total'

3. Exit codes matter. 0 for success, 1 for any failure. If anyone scripts
   against this tool, they need exit codes to work.

4. NO API KEY CHECK. Unlike the OpenAI version, Ollama runs locally — there
   is no key. We do verify the Ollama server is reachable before running,
   so we fail fast with a clear error instead of hanging on a bad connection.
"""

import argparse
import os
import sys

import ollama

from src.pipeline import DEFAULT_MODEL, DEFAULT_THRESHOLD, process_invoice


def check_ollama_available(model: str) -> None:
    """Fail fast if Ollama isn't running or the model isn't pulled."""
    try:
        models_response = ollama.list()
        # The ollama library returns objects where each model has a 'model' attribute.
        # Handle both dict-style and object-style responses across library versions.
        raw_models = (
            models_response.get("models", [])
            if isinstance(models_response, dict)
            else models_response.models
        )
        available_names = []
        for m in raw_models:
            # Handle dict-style: {"name": "...", "model": "..."}
            # Handle object-style: m.model
            if isinstance(m, dict):
                available_names.append(m.get("model") or m.get("name") or "")
            else:
                available_names.append(getattr(m, "model", "") or getattr(m, "name", ""))
        # Model name may include ":latest" suffix
        matches = [n for n in available_names if n.startswith(model)]
        if not matches:
            print(
                f"Error: model '{model}' not found in Ollama. "
                f"Available: {available_names}. "
                f"Run: ollama pull {model}",
                file=sys.stderr,
            )
            sys.exit(1)
    except Exception as e:
        print(
            f"Error: cannot reach Ollama. Is the server running?\n"
            f"  Start it with: ollama serve\n"
            f"Underlying error: {e}",
            file=sys.stderr,
        )
        sys.exit(1)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract structured data from an invoice PDF with a verifier pass."
    )
    parser.add_argument("pdf_path", help="Path to the invoice PDF")
    parser.add_argument(
        "--output",
        "-o",
        help="Path to write JSON output (default: stdout)",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"Ollama model to use (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=DEFAULT_THRESHOLD,
        help="Every field must reach this confidence to auto-approve",
    )
    args = parser.parse_args()

    if not os.path.exists(args.pdf_path):
        print(f"Error: file not found: {args.pdf_path}", file=sys.stderr)
        return 1

    check_ollama_available(args.model)

    print(f"Processing: {args.pdf_path}", file=sys.stderr)
    result, _source = process_invoice(args.pdf_path, model=args.model, threshold=args.threshold)
    output_json = result.model_dump_json(indent=2)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(output_json + "\n")
        print(f"Wrote output to {args.output}", file=sys.stderr)
    else:
        print(output_json)

    if result.error:
        print(f"Error: {result.error}", file=sys.stderr)
        return 1
    print(
        f"Text path: {result.text_path} | overall confidence "
        f"{result.overall_confidence:.2f} | "
        f"{'sent to human review' if result.routed_to_human else 'auto-approved'}",
        file=sys.stderr,
    )
    low = result.result.low_confidence_fields(args.threshold) if result.result else []
    if low:
        print(f"Low-confidence fields: {', '.join(low)}", file=sys.stderr)
    if result.grounding.failed:
        print(
            f"Quotes not found in source (confidence set to 0): "
            f"{', '.join(result.grounding.failed_fields)}",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
