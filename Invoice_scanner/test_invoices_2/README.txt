indian_gst_digital/  6 real Indian GST tax invoices (digital PDFs, CGST/SGST/IGST, HSN, e-Way bill attachments)
other_digital/       2 public sample invoices + 4 fictional ones (US/EU formats, different layouts)
scans_and_photos/    3 scanned PDFs + 3 images (blurry, photo, OCR test) -> exercises PaddleOCR
expected_values_from_repo.csv  ground truth for 9 files, taken from the source repo's tests/ground_truth.json.
                               It was produced by the repo author; spot-check it before trusting it.

Sources: github.com/Happybhai329/invoice-extractor, github.com/JeanOliveira12/Invoice-extractor,
         github.com/nehanivaspatil08-oss/Invoice-Data-Extractor
None of these repos has a licence file. Use for private testing only; do not redistribute or publish.
The Indian invoices appear to contain real company names, GSTINs and addresses.
