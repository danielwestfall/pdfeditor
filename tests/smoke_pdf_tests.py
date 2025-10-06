import os
import sys
from pathlib import Path

# Add project root to import path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pdfedit import extract_all_data

PDF_DIR = ROOT

TEST_FILES = [
    "test_metadata_only.pdf",
    "test_image_only.pdf",
    "test_combined.pdf",
]

# If these test files aren't present, fallback to any 3 PDFs in the root
found = []
for name in TEST_FILES:
    p = PDF_DIR / name
    if p.exists():
        found.append(p)

if not found:
    # pick first 3 PDF files in the directory
    all_pdfs = list(PDF_DIR.glob("*.pdf"))
    found = all_pdfs[:3]

results = []
for p in found:
    try:
        print(f"Testing: {p}")
        elements, doc, metadata = extract_all_data(str(p))
        # Basic checks: elements is a list, metadata is a dict
        ok = isinstance(elements, list) and isinstance(metadata, dict)
        results.append((str(p), ok, None))
        print(f"  -> OK: {ok}, pages: {len(doc)}")
    except Exception as e:
        results.append((str(p), False, repr(e)))
        print(f"  -> ERROR: {e}")

# Summary
print("\nSummary:")
for path, ok, err in results:
    print(f"{path}: {'PASS' if ok else 'FAIL'}", err or "")
