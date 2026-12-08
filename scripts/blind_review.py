"""Blind review pack: every finished profile re-rendered without the model name, screenshotted as JPEG and
shuffled per company under letters A-E. The key (letter -> model) is saved apart and not shown to the reviewer.
Output: outputs/blind/img/*.jpg, outputs/blind/key.json, outputs/blind/data.json (for the review page)."""
import json
import random
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from profiler import config, qa, render  # noqa: E402

TAGS = ["gemini-lite", "dsflash", "dspro", "gpt", "sonnet"]
TICKERS = ["HUBG", "YETI", "CROX", "PZZA", "DLB", "UCTT", "TTE", "FORTIDIA"]
OUT = config.OUTPUTS / "blind"


def main():
    (OUT / "img").mkdir(parents=True, exist_ok=True)
    rng = random.Random(20261206)
    key, data = {}, []
    for tk in TICKERS:
        avail = [t for t in TAGS if (config.OUTPUTS / "profiles" / f"{tk}_{t}.json").exists()]
        rng.shuffle(avail)
        entry = {"ticker": tk, "items": []}
        for i, tag in enumerate(avail):
            letter = "ABCDE"[i]
            res = json.loads((config.OUTPUTS / "profiles" / f"{tk}_{tag}.json").read_text())
            if not res.get("profile"):
                continue
            res["provider"] = "model hidden for blind review"
            html = render.render(res)
            png = OUT / "img" / f"{tk}_{letter}.png"
            qa.measure(html, screenshot=png)
            jpg = png.with_suffix(".jpg")
            Image.open(png).convert("RGB").save(jpg, quality=82, optimize=True)
            png.unlink()
            key[f"{tk}_{letter}"] = tag
            entry["items"].append({"letter": letter, "img": f"img/{jpg.name}"})
            print(tk, letter, flush=True)
        name = res.get("profile", {}).get("company", {}).get("name") or tk
        entry["name"] = name
        data.append(entry)
    (OUT / "key.json").write_text(json.dumps(key, indent=1))
    (OUT / "data.json").write_text(json.dumps(data, indent=1))
    page = (OUT / "index_template.html").read_text().replace("__DATA__", json.dumps(data))
    (OUT / "index.html").write_text(page)


if __name__ == "__main__":
    main()
