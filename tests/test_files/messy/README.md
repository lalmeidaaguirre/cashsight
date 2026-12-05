# Messy upload test files

Eight bank exports in awkward layouts, all holding the same 277 transactions (Nov 1, 2026 to Feb 28, 2027,
net +$5,530.36). They start right after the sample history ends, so they work in both **Own bank export**
and **History + new month**. Where a file has a balance column, it continues from the sample history's
closing balance ($8,515.47 to $14,045.83), so the import summary shows "Reconciled".

| File | What it tests |
|---|---|
| messy_01_chase_style_newest_first.csv | Chase layout: a "Details" column of DEBIT/CREDIT before the real Description; newest first |
| messy_02_title_block_debit_credit.xlsx | 4 title rows, "Withdrawals (-)" / "Deposits (+)", Ref # numbers, a TOTALS row and a footer |
| messy_03_one_tab_per_month.xlsx | A Summary tab first, then one tab per month; text dates like "Nov 01, 2026"; "$" amounts |
| messy_04_european_semicolon_spanish.csv | ";" separated, dd/mm/yyyy dates, 1.234,56 amounts, Spanish headers (Fecha, Concepto, Importe, Saldo) |
| messy_05_no_header_row.csv | No header row at all (Wells Fargo style): date, amount, *, blank, description |
| messy_06_unsigned_amounts_dr_cr.xlsx | A "Read me" sheet first, header on row 3, 20261105-style dates, unsigned amounts with a DR/CR column, one pending row |
| messy_07_plain_english_headers.xlsx | "When" / "What" / "Money Out" / "Money In" / "Balance after"; "USD 1,234.00" text amounts |
| messy_08_unknown_headers_needs_ai.xlsx | Dutch headers (Boekdatum, Omschrijving, Af, Bij) with no balance. Rules can't tell which number column is money in, so Claude matches the columns from the header names only. Without an API key the app names the missing column instead |

`expected_messy.json` has the row count, net and monthly nets for each. Rebuild with
`python tests/make_messy_files.py`.
