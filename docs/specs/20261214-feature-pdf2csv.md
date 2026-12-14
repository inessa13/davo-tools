---
status: implemented
type: feature
slug: pdf2csv
date: 2026-12-14
---

# Detect and convert a bank statement

`davo pa pdf2csv INPUT.pdf -o OUTPUT.csv` reads one text-based statement.
Identify Sber, T-Bank, Ozon Bank or Revolut from the supported template.
Distinguish the shared Russian T-Bank/Ozon title using the account and table
layout. Delegate to the existing bank command with its normal configuration,
CSV schema and reconciliation checks. Print the bank key (`sber`, `tbank`,
`ozon` or `revolut`) on success. Return a nonzero exit status with a useful
error on stderr for unreadable, unrecognised, ambiguous or invalid statements.
Preserve existing output files and never publish a partial CSV.

Install the `bank-pdf` extra to include PyMuPDF.
