"""OCR for Italian filings deposited as scanned PDFs (consolidated accounts often are).

Pages that already carry a text layer are taken as they are; the others are rendered at 220 dpi and read with
Tesseract (Italian). Output: one text file per PDF, pages separated by form feeds, so page numbers can be cited.
Usage: python scripts/ocr_filings.py OUT_DIR file1.pdf [file2.pdf ...]
"""
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def n_pages(pdf):
    info = subprocess.run(["pdfinfo", pdf], capture_output=True, text=True).stdout
    return int(next(l.split()[-1] for l in info.splitlines() if l.startswith("Pages")))


def page_text(pdf, i):
    return subprocess.run(["pdftotext", "-layout", "-f", str(i), "-l", str(i), pdf, "-"],
                          capture_output=True, text=True).stdout


def ocr_page(pdf, i):
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "p"
        subprocess.run(["pdftoppm", "-r", "220", "-gray", "-f", str(i), "-l", str(i), "-png", pdf, str(base)],
                       check=True)
        png = next(Path(tmp).glob("p*.png"))
        out = subprocess.run(["tesseract", str(png), "-", "-l", "ita", "--psm", "6",
                              "-c", "preserve_interword_spaces=1"], capture_output=True, text=True)
        return out.stdout


def process(pdf, out_dir):
    out = Path(out_dir) / (Path(pdf).stem.replace(" ", "_") + ".txt")
    pages = []
    for i in range(1, n_pages(pdf) + 1):
        t = page_text(pdf, i)
        pages.append((i, t if len(t.strip()) > 300 else None))
    todo = [i for i, t in pages if t is None]
    with ThreadPoolExecutor(max_workers=2) as ex:
        done = dict(zip(todo, ex.map(lambda i: ocr_page(pdf, i), todo)))
    text = "\f".join(t if t is not None else done[i] for i, t in pages)
    out.write_text(text)
    print(f"{Path(pdf).name}: {len(pages)} pages, {len(todo)} OCR -> {out}", flush=True)


if __name__ == "__main__":
    out_dir = sys.argv[1]
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    for pdf in sys.argv[2:]:
        process(pdf, out_dir)
