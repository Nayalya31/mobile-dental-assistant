"""Measure the real local route, optionally with synthetic or reviewed audio fixtures."""
import argparse
import json
import os
import statistics
import time
import wave
from pathlib import Path

from clinic.dictation import FIELDS, extract, transcribe

BASE = Path(__file__).resolve().parent


def equal(left, right):
    def normalize(v):
        return " ".join(v.lower().replace("ё", "е").split()).strip(" .,;:—-")
    return normalize(left) == normalize(right)


def score(draft, gold):
    rows = draft["rows"]
    result = {k: rows[0][k] if len(rows) == 1 else None for k in FIELDS}
    ok = [result[k] is not None and equal(result[k], gold[i]) for i, k in enumerate(FIELDS)]
    return {"fields": result, "correct": ok, "mode": draft["mode"],
            "issues": [r["issue"] for r in rows if r["issue"]]}


def summarize(records, stage):
    observed = [r[stage] for r in records if r.get(stage)]
    attempted = (sum(r.get("audio_attempted", False) for r in records)
                 if stage == "audio" else len(records))
    return {"records": len(observed), "attempted": attempted,
            "correct": {k: sum(int(r["correct"][i]) for r in observed) for i, k in enumerate(FIELDS)},
            "accuracy": round(sum(sum(r["correct"]) for r in observed) / (attempted * 3), 4) if attempted else None,
            "ollama_drafts": sum(r["mode"] == "ollama" for r in observed)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--audio-dir", type=Path)
    parser.add_argument("--rules", action="store_true", help="Measure explicit local rules without Qwen")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--audio-only", action="store_true", help="Reuse the gold-text evaluation from --baseline")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--references", type=Path, default=BASE / "dictations.json")
    args = parser.parse_args()
    examples = json.loads(args.references.read_text())
    baseline = json.loads(args.baseline.read_text()) if args.baseline else None
    config = {"whisper": os.getenv("WHISPER_MODEL", "models/ggml-small.bin"),
              "llm": None if args.rules else os.getenv("OLLAMA_MODEL", "qwen2.5:7b-instruct-q4_K_M")}
    if args.audio_only and (not baseline or baseline["config"]["llm"] != config["llm"] or
                            len(baseline["samples"]) != len(examples)):
        parser.error("--audio-only requires a completed matching gold-text baseline")
    records = []
    for i, (tooth, surface, state, phrase) in enumerate(examples, 1):
        gold = [tooth, surface, state]
        quadrant = int(tooth[0])
        entry = {"id": i, "reference": phrase, "expected": gold}
        if args.audio_only:
            previous = baseline["samples"][i - 1]
            if previous["reference"] != phrase or previous["expected"] != gold or not previous.get("text"):
                raise ValueError("Эталоны в файлах расходятся")
            entry["text"] = previous["text"]
        if args.audio_dir:
            file = args.audio_dir / f"{i:02}.wav"
            if file.exists():
                entry["audio_attempted"] = True
                try:
                    with wave.open(str(file)) as wav:
                        entry["duration"] = round(wav.getnframes() / wav.getframerate(), 3)
                    data = file.read_bytes()
                    start = time.perf_counter()
                    heard = transcribe(data)
                    recognized = time.perf_counter()
                    draft = extract(heard, quadrant, use_model=not args.rules)
                    entry.update({"heard": heard, "audio": score(draft, gold),
                                  "stt_s": round(recognized - start, 3),
                                  "elapsed_s": round(time.perf_counter() - start, 3)})
                except (ValueError, RuntimeError, OSError) as exc:
                    entry["error"] = str(exc)
        if not args.audio_only:
            entry["text"] = score(extract(phrase, quadrant, use_model=not args.rules), gold)
        records.append(entry)
        # Persist intermediate values so a failing model can be diagnosed.
        result = {"config": config, "text": summarize(records, "text"), "audio": summarize(records, "audio"),
                  "samples": records}
        times = [r["elapsed_s"] for r in records if "elapsed_s" in r and r["duration"] <= 30]
        if times:
            result["timing"] = {"n": len(times), "median": round(statistics.median(times), 3),
                                "max": max(times), "under_30s": sum(t < 30 for t in times)}
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        print(i, "text", entry["text"]["correct"], "audio", entry.get("audio", {}).get("correct"),
              "s", entry.get("elapsed_s"), flush=True)
    print(json.dumps({k:v for k,v in result.items() if k != "samples"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
