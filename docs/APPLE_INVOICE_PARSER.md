# Apple / iCare / iPlanet invoice parser — design notes

## Goals
- **Fast**: single-pass line scans where possible; avoid nested heavy regex over whole PDF text.
- **Accurate**: support **two layouts** — (1) iCare “BILL TO / Serial No / SGST+CGST”, (2) iPlanet/HDFC “Sr.No table + HSN | SAC + IGST + Billing Address”.

## iPlanet / Consolidated PDFs (common pitfalls)
1. **Text order**: `INVOICE DETAILS` may appear **before** `Billing Address` in the string. Always clip seller header with `_clip_header_before_invoice_meta()` so `seller_address_block` does not swallow invoice meta.
2. **OCR qty row**: Often `1 1.00 12410.16 18.00 2233.83 14644.00` (line index + qty on one line). Use the **glued** numeric regex in `_parse_one_iplanet_item_chunk`.
3. **Line items**: Do not split only on `^\d{1,2}$`. Prefer **`HSN | SAC` + IGST line** segmentation (`_parse_iplanet_goods_table_line_based`) so all rows are extracted.
4. **`invoice_details_block`**: End at `Billing Address` or table header, not end-of-file; cap length (~2400 chars).
5. **`remark`**: Reject values containing `SUB TOTAL` / `TAX TOTAL` / `GROSS TOTAL` (OCR merges lines).
6. **`terms_and_conditions`**: Stop before `Customer Signature`, `Authorised Signatory`, `www.`.

## QR
- Off by default (`APPLE_ENABLE_QR=1` to enable) — keeps API responsive.
