# Munshi demo bills

Synthetic bills for the seeded shop **Lakshmi Kirana** (GSTIN `36RUCPK1142D2ZQ`). Nothing here is a real
invoice. The demo date is **15 November 2026** (`DEMO_TODAY`), and the main supplier is the seeded
**Om Sai Provisions** (`10QLHFO3278C3ZJ`).

Folder: `backend/seeds/demo_bills/`. Regenerate any time with
`docker compose exec backend python -m seeds.make_demo_bills` (add `--verify` to re-check every bill
against the rules engine).

## Before the demo

```bash
cd backend
docker compose up -d
docker compose exec backend alembic upgrade head
docker compose exec backend python -m seeds.seed
```

Log in as `lakshmi` with `SEED_DEMO_PASSWORD` from `backend/.env`. Start the frontend with
`npm run dev` in `frontend/`.

## Which reader reads the bills

| `EXTRACTOR` in `backend/.env` | Uploaded files (PDF, JPG, PNG) | Printed bill filmed with the camera |
|---|---|---|
| `replay` (your current setting) | Works. Each bill is matched by its file name, so do not rename it. | Does not work. A camera photo has a new name and new bytes. |
| `ocr` | Works. Runs offline on this computer and is built for this layout. | Works if the page is flat, lit evenly and fills the frame. Expect some empty fields to fill in. |
| `ai` | Works. Needs `AI_API_KEY`. | Works best, even with a tilted or shadowed page. |

For the camera demo, set `EXTRACTOR=ocr` (or `ai`) in `backend/.env`, then
`docker compose up -d backend` from the `backend/` folder.

## Printing and scanning

1. Print `PRINT_ALL_demo_bills.pdf` on A4. It has one bill per page, in the order below.
2. In the app open **Scan** and point the camera at the page. Keep the whole page in the frame and
   avoid shadows across the table.
3. The `*_photo.jpg` files look like a phone photo (tilt, shadow, noise). Upload them to try a
   camera-style image without printing.

## Suggested order

1. **01** posts cleanly. 2. **05** and **13** post too (new supplier, mixed rates).
3. **02, 03, 04, 06, 07, 08, 09** each trip one check. Fix or override one on the review screen.
4. **10** goes after 01 is posted: it uploads fine, and the duplicate check catches it.
5. **11** and **12** show non-GST bills.
6. Upload `01` again as a file: it is accepted (every upload is stored under its own name), and
   the duplicate check handles the repeat.
7. Try `invalid_samples/`: both files are refused with a clear message.

## The bills

| # | What is on the bill | What the app should do | Files |
|---|---|---|---|
| 01 | A clean interstate tax invoice (IGST 5%). Start here. | Reads and posts with every check passing. Moong Dal is 118.00 against 112.00 on the seeded bill TI/26-27/0498, a price rise that Price Watch can flag if it has the earlier price. | `demo_01_clean_invoice.pdf`, `demo_01_clean_invoice.jpg`, `demo_01_clean_invoice.png`, `demo_01_clean_invoice_photo.jpg` |
| 02 | The total printed is Rs. 500 too high. | Goes to review. The total check fails and highlights the total. Edit it, or post with an override and a reason. | `demo_02_wrong_total.pdf`, `demo_02_wrong_total.jpg`, `demo_02_wrong_total_photo.jpg` |
| 03 | The supplier GSTIN starts with the letter I where the digit 1 belongs. | The GSTIN is repaired by position (I becomes 1) and the repair is logged. The bill posts. The audit log shows the correction. | `demo_03_gstin_typo.pdf`, `demo_03_gstin_typo.jpg` |
| 04 | The bill is made out to another business's GSTIN, not Lakshmi Kirana's. | Goes to review. The buyer GSTIN check fails, so the tax credit is not claimable. | `demo_04_wrong_buyer_gstin.pdf`, `demo_04_wrong_buyer_gstin.jpg` |
| 05 | A supplier in the same state (Telangana), so CGST 2.5% plus SGST 2.5%. | Posts. A new supplier is created from the bill. Tax type and tax rate pass. | `demo_05_local_supplier_cgst_sgst.pdf`, `demo_05_local_supplier_cgst_sgst.jpg`, `demo_05_local_supplier_cgst_sgst_photo.jpg` |
| 06 | A Telangana supplier charging IGST on a Telangana shop. | Goes to review. The tax type check says CGST plus SGST was expected. | `demo_06_wrong_tax_type.pdf`, `demo_06_wrong_tax_type.jpg` |
| 07 | Every line says GST 5%, but the tax charged at the bottom is 12%. | Goes to review. The tax rate check shows the tax it expected at 5% against the tax printed. | `demo_07_wrong_tax_rate.pdf`, `demo_07_wrong_tax_rate.jpg` |
| 08 | The bill is dated 5 December 2026. The demo date is 15 November 2026. | Goes to review. The future date check fails and highlights the date. | `demo_08_future_date.pdf`, `demo_08_future_date.jpg` |
| 09 | Sugar: 50 kg at 45.00 is 2,250.00, but 2,350.00 is printed. | Goes to review. The line arithmetic check fails on line 2 and highlights the amount. | `demo_09_wrong_line_amount.pdf`, `demo_09_wrong_line_amount.jpg` |
| 10 | The same invoice as bill 01 on another copy (the transporter or supplier copy). | Upload it after bill 01 is posted. The file uploads without any error. It goes to review because the duplicate check finds supplier, number and year already on file. Reject it. | `demo_10_same_invoice_again.pdf`, `demo_10_same_invoice_again.jpg` |
| 11 | A bill of supply from a composition dealer. No tax is charged. | Posts with the GST checks skipped. No tax credit is claimed on it. | `demo_11_bill_of_supply.pdf`, `demo_11_bill_of_supply.jpg` |
| 12 | A plain estimate from a mandi stall: no GSTIN, no tax. | Posts as a non-GST purchase with the GST checks skipped and no tax credit. | `demo_12_kacha_estimate.pdf`, `demo_12_kacha_estimate.jpg` |
| 13 | One bill with 5% and 18% lines and a single IGST amount. | Posts. The tax rate check works out the tax for each rate and adds them up. | `demo_13_mixed_gst_rates.pdf`, `demo_13_mixed_gst_rates.jpg` |

## Notes

- Checks run on what is printed. A bill that passes is not a statement that the goods were
  delivered or the tax is correct in law. Munshi does not file anything on the GST portal.
- Bill 01 uses Moong Dal at Rs. 118.00. The seeded bill TI/26-27/0498 has it at Rs. 112.00.
- Bill 03 is repaired automatically only because the letter I sits where a digit must be. A GSTIN
  that merely fails the checksum is never changed by the app.
- Bill 05 and 06 use a supplier in Telangana (state code 36), the same state as the shop.
- Invoice numbers on these bills use only letters that look different in capitals and lower case
  (`HAR/...`, not `TI/...` or `OSP/...`). In a plain font a camera or OCR reader cannot tell
  I from l, or S from s, so a number such as `OSP/...` can be read back as `OsP/...`.
- With the `ocr` reader, bill 03 comes back without a supplier GSTIN (the OCR rule needs digits in
  the first two places), and photographed pages may miss a line or a field. Fill them in on the
  review screen. The `ai` reader reads both.
