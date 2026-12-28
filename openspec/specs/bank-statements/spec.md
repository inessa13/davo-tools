# bank-statements Specification

## Purpose

Convert text-based bank PDFs into reconciled CSV files compatible with the existing importers.

## Requirements

### Requirement: Automatic bank selection
`davo pa pdf2csv INPUT.pdf -o OUTPUT.csv` SHALL require one readable, nonempty, unlocked text PDF and exactly one supported template. It uses PyMuPDF from the `bank-pdf` extra and delegates parsing, configuration, reconciliation and CSV formatting to the corresponding bank converter.

#### Scenario: Recognized bank
- **WHEN** the first page identifies Sber, T-Bank, Ozon or Revolut
- **THEN** the command publishes the staged CSV by linking it into place and prints `sber`, `tbank`, `ozon` or `revolut` respectively

#### Scenario: Shared heading
- **WHEN** a Russian movement statement uses the title shared by T-Bank and Ozon
- **THEN** the account fields distinguish the banks
- **AND** if no first-page template matches, later pages can identify Ozon

#### Scenario: Conversion failure
- **WHEN** the template is unknown or ambiguous, the statement is invalid, the target exists or publication fails
- **THEN** the CLI exits nonzero with an error on stderr, preserving existing files and exposing no partial CSV

### Requirement: Bank-specific batches
`sber2csv`, `tbank2csv`, `ozon2csv` and `revo2csv` under `davo pa` SHALL accept PDFs and directories of sorted direct PDF children. They MUST plan and validate the batch before writing, reject duplicate targets and allow `-o/--out` only for one input. `-W/--rewrite` applies only to automatic sibling `<stem>.csv` files.

#### Scenario: Unsupported template
- **WHEN** an unsupported statement is found through a directory scan
- **THEN** the converter skips it with a message under `-v` but fails on explicit unsupported inputs or if no supported statements remain

#### Scenario: Preview
- **WHEN** `-0/--dry-run` is used
- **THEN** the same checks apply and the converter prints planned targets without writing

### Requirement: Expense schema
Sber, T-Bank and Ozon SHALL reconcile amounts and emit UTF-8 with BOM and columns `Дата,external_id,место,Операция,Статья,Комент,Сумма` in order. Each uses description rules under `pa.<command>.rules`. `-O/--original-comment` appends `Оригинал` with the original description.

#### Scenario: English and Russian T-Bank statements
- **WHEN** the document uses the English `Bank Statement` and `TBANK` markers or the supported Russian account header
- **THEN** T-Bank reads the localized transaction table and checks replenishments and expenses against the final page totals

#### Scenario: Sber card fallback
- **WHEN** rules leave an incoming or outgoing card operation empty
- **THEN** the first description line supplies the operation while rule-derived place and category remain intact
- **AND** without a source category the converter does not substitute the entire raw description

#### Scenario: Invalid operations
- **WHEN** any planned rows still have empty or whitespace-only operations
- **THEN** a single error lists every invalid path, date and `external_id` before any creation or replacement, including in dry runs
- **AND** empty place, category and comment remain valid

### Requirement: Ozon identifiers
`ozon2csv` SHALL read `Account number`, `Номер лицевого счёта` and credit-card `Номер договора` headers and retain the identifier format `O<account-or-contract>_<document-number>`.

#### Scenario: Russian credit statement
- **WHEN** a Russian credit statement contains multi-line descriptions
- **THEN** the contract number supplies the identifier prefix and the rows must reconcile to the deposit and withdrawal totals

### Requirement: Revolut templates
`revo2csv` SHALL recognize Russian and English statement, balance and transaction headings for one current-account currency. It MUST handle localized months and numbers, continuation headers and right-aligned balances with split thousands groups extending left of the heading.

#### Scenario: Failed reconciliation
- **WHEN** a row contains both debit and credit, or account and total summaries, opening and closing balances, inflows, outflows or running balances disagree
- **THEN** the converter rejects the batch before publication

#### Scenario: Commit failure
- **WHEN** a staged Revolut batch fails while replacing outputs
- **THEN** the converter removes newly committed files and restores backed-up targets

### Requirement: Revolut V3 CSV
The UTF-8 output MUST omit the BOM and use `Тип,Продукт,Дата начала,Дата выполнения,Описание,Сумма,Комиссия,Валюта,State,Остаток средств` in order. Product is `Текущий`, fee `0.00` and state `ВЫПОЛНЕНО`. Both dates use the statement date at `00:00:00`.

#### Scenario: Transaction mapping
- **WHEN** the statement contains card payments, transfers and unknown transaction kinds
- **THEN** their type fields are `Платеж по карте`, `Переводы` and empty respectively
- **AND** amounts are negative for outflows and positive for inflows, with quoted descriptions as needed, the three-letter currency and running balance
