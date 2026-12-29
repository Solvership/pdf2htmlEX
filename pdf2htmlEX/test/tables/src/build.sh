#!/bin/bash
# Builds the table test corpus PDFs (run inside the dev container:
#   scripts/dev.sh exec pdf2htmlEX/test/tables/src/build.sh)
set -e
cd "$(dirname "$0")"
OUT=..
for f in *.tex; do
    pdflatex -interaction=nonstopmode -halt-on-error "$f" >/dev/null
    pdflatex -interaction=nonstopmode -halt-on-error "$f" >/dev/null
    mv "${f%.tex}.pdf" "$OUT/"
done
rm -f *.aux *.log
TAGGED='pdf:writer_pdf_Export:{"UseTaggedPDF":{"type":"boolean","value":true}}'
for f in office_*.html; do
    soffice -env:UserInstallation=file:///tmp/lo-profile --headless --infilter="HTML (StarWriter)" --convert-to pdf --outdir "$OUT" "$f" >/dev/null
done
# Word cells that hold only a no-break space, in Verdana, which the document job's image lacks:
# with its fonts LibreOffice gives the space a subset code whose base-encoding name is a digit
python3 office_nbsp.py office_nbsp.docx
soffice -env:UserInstallation=file:///tmp/lo-profile --headless --convert-to pdf --outdir "$OUT" office_nbsp.docx >/dev/null
rm -f office_nbsp.docx
for f in tagged_*.html; do
    soffice -env:UserInstallation=file:///tmp/lo-profile --headless --infilter="HTML (StarWriter)" --convert-to "$TAGGED" --outdir "$OUT" "$f" >/dev/null
done
# Chromium tags its PDFs, and leaves the elements of empty cells out
for f in chrome_*.html; do
    chromium --headless=new --no-sandbox --disable-gpu --no-pdf-header-footer --print-to-pdf="$OUT/${f%.html}.pdf" "file://$PWD/$f" 2>/dev/null
done
ls -l "$OUT"/*.pdf
