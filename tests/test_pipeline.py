import csv
import json
from pathlib import Path

import batch
from src import pipeline

DATA = Path(__file__).resolve().parent.parent / "data" / "dev"


def _fake_chat_factory(truth: dict, quote_for_date: str):
    def fake_chat(model, messages, format, options):
        system = messages[0]["content"]
        if "extract structured data" in system:
            return {"message": {"content": json.dumps(truth)}}
        confs = [
            {
                "field_name": f,
                "confidence": 0.95,
                "supporting_quote": str(truth[f]),
                "reason": "seen",
            }
            for f in ["vendor_name", "invoice_number", "currency"]
        ]
        confs.append(
            {
                "field_name": "invoice_date",
                "confidence": 0.95,
                "supporting_quote": quote_for_date,
                "reason": "seen",
            }
        )
        return {"message": {"content": json.dumps({"confidences": confs})}}

    return fake_chat


def test_batch_writes_json_and_summary(tmp_path, monkeypatch):
    folder = tmp_path / "in"
    folder.mkdir()
    (folder / "a.pdf").write_bytes((DATA / "dev_002.pdf").read_bytes())
    (folder / "broken.pdf").write_bytes(b"<!DOCTYPE html> not a pdf")
    truth = json.loads((DATA / "dev_002.truth.json").read_text(encoding="utf-8"))
    fake = _fake_chat_factory(truth, quote_for_date="1999-01-01 fabricated")
    monkeypatch.setattr("src.extractor.ollama.chat", fake)
    monkeypatch.setattr("src.verifier.ollama.chat", fake)

    results = batch.run_batch(folder, tmp_path / "out", model="m", threshold=0.9)

    assert [r.file for r in results] == ["a.pdf", "broken.pdf"]
    good, bad = results
    assert good.text_path == "text_layer" and good.error is None
    # The fabricated date quote is caught. "GBP" is also ungrounded: this
    # invoice only prints the £ symbol, never the ISO code.
    assert good.grounding.failed_fields == ["invoice_date", "currency"]
    assert good.routed_to_human  # unassessed fields count as 0
    assert bad.error and bad.routed_to_human
    rows = list(csv.DictReader(open(tmp_path / "out" / "summary.csv", encoding="utf-8")))
    assert rows[0]["path_taken"] == "text_layer" and rows[0]["routed_to_human"] == "yes"
    assert rows[1]["error"]
    assert (tmp_path / "out" / "a.json").exists()
    assert (tmp_path / "out" / "a.source.txt").read_text(encoding="utf-8")


def test_process_invoice_never_raises(tmp_path):
    p = tmp_path / "x.pdf"
    p.write_bytes(b"garbage")
    result, _ = pipeline.process_invoice(p, model="m")
    assert result.error and result.routed_to_human and result.overall_confidence == 0
