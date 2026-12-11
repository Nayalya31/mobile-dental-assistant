"""Generate the synthetic Russian recording set on macOS, without a network request."""
import json
import subprocess
import tempfile
import wave
from pathlib import Path

BASE = Path(__file__).resolve().parent


def main():
    out = BASE / "audio"
    out.mkdir(exist_ok=True)
    samples = json.loads((BASE / "dictations.json").read_text())
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "synthetic.aiff"
        for i, (_, _, _, phrase) in enumerate(samples, 1):
            subprocess.run(["say", "-v", "Milena", "-r", "146", "-o", str(source), phrase], check=True)
            target = out / f"{i:02}.wav"
            subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(source), str(target)], check=True)
            with wave.open(str(target)) as wav:
                if not 0 < wav.getnframes() <= 30 * wav.getframerate():
                    raise ValueError(f"Непригодная длительность {target.name}")
    print(f"Синтезировано {len(samples)} записей в {out}")


if __name__ == "__main__":
    main()
