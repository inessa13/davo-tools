import pytest

from davo import cli, errors
from davo.services import pa

# Text blocks use the same PDF coordinates as the four bank templates.
SBER = [
    (20, 12, "Выписка по счёту"),
    (350, 24, "Пополнение"), (480, 24, "0,00"),
    (350, 35, "Списание"), (480, 35, "10,00"),
    (50, 50, "Расшифровка"),
    (50, 100, "01.02.2026"), (150, 100, "Market"), (450, 100, "10,00"),
]
TBANK = [
    (20, 15, "Bank Statement TBANK"), (20, 25, "Personal account number: 1"),
    (55, 45, "Replenishment:"), (126, 45, "0,00"),
    (55, 60, "Expenses:"), (126, 60, "10,00"),
    (56, 315, "Date"), (56, 350, "01.02.2026"), (56, 362, "12:00"),
    (199, 350, "-10.00"), (389, 350, "Market"),
]
OZON = [
    (20, 15, "Справка о движении средств"),
    (20, 30, "Номер договора: № 123 от 01.01.2026"),
    (160, 50, "Документ"),
    (55, 70, "01.02.2026"), (102, 70, "10:20:30"), (160, 70, "1234"),
    (225, 70, "Market"), (380, 70, "- RUR 10.00"),
    (20, 110, "Total deposits for the period: RUR 0.00"),
    (20, 125, "Total withdrawals for the period: RUR 10.00"),
]
REVOLUT = [
    (20, 15, "EUR Statement"), (20, 30, "Balance summary"),
    (10, 100, "Account (Current Account)"), (10, 120, "Total"),
    (20, 170, "Account transactions"), (10, 200, "Date"),
    (120, 200, "Description"), (300, 200, "Money out"),
    (390, 200, "Money in"),
    (500, 200, "Balance"), (10, 225, "Feb 1, 2026"), (120, 225, "Market"),
    (300, 225, "10.00"), (500, 225, "90.00"),
] + [(x, y, v) for y in (100, 120) for x, v in (
    (220, "100.00"), (310, "10.00"), (400, "0.00"), (500, "90.00"),
)]


def write_statement(path, pages):
    fitz = pytest.importorskip("fitz")
    with fitz.open() as document:
        for blocks in pages:
            page = document.new_page()
            page.insert_font(fontname="Fixture", fontbuffer=fitz.Font().buffer)
            for x, y, text in blocks:
                page.insert_text((x, y), text, fontsize=8, fontname="Fixture")
        document.save(path, deflate=True)


@pytest.mark.parametrize(("bank", "pages", "command"), [
    ("sber", [SBER], pa.command_sber2csv),
    ("tbank", [TBANK], pa.command_tbank2csv),
    ("ozon", [[], OZON], pa.command_ozon2csv),
    ("revolut", [REVOLUT], pa.command_revo2csv),
])
def test_matches_bank_command(bank, pages, command, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(pa.conf.settings, "CONFIG_PATH_DAVO_TOOLS", "absent")
    source = tmp_path / "upload.PDF"
    write_statement(source, pages)
    manual, automatic = tmp_path / "manual.csv", tmp_path / "automatic.csv"
    command([source], out_path=manual)
    assert pa.command_pdf2csv(source, automatic) == bank
    assert automatic.read_bytes() == manual.read_bytes()


def test_russian_tbank_shares_ozon_title(tmp_path):
    source = tmp_path / "bank.pdf"
    blocks = [
        (20, 15, "Справка о движении средств"),
        (20, 25, "Номер лицевого счета: 123"),
        (55, 45, "Пополнения:"), (126, 45, "0,00"),
        (55, 60, "Расходы:"), (126, 60, "10,00"),
        (56, 315, "Дата"), *TBANK[-4:],
    ]
    write_statement(source, [blocks])
    assert pa.command_pdf2csv(source, tmp_path / "out.csv") == "tbank"


@pytest.mark.parametrize(("blocks", "message"), [
    ([(20, 15, "Unrelated")], "Unknown or ambiguous"),
    (SBER + [(20, 150, "Bank Statement TBANK")], "Unknown or ambiguous"),
    (TBANK[:-2] + [(199, 350, "-11.00"), TBANK[-1]], "Totals do not match"),
])
def test_cli_rejects_invalid_statements(tmp_path, blocks, message):
    source, target = tmp_path / "file.pdf", tmp_path / "output.csv"
    write_statement(source, [blocks])
    args = cli.init_parser().parse_args(
        ["pa", "pdf2csv", str(source), "-o", str(target)]
    )
    with pytest.raises(SystemExit, match=message):
        args.func(args)
    assert not target.exists()


def test_existing_target_is_preserved(tmp_path):
    source, target = tmp_path / "input.pdf", tmp_path / "output.csv"
    source.touch()
    target.write_bytes(b"original")
    with pytest.raises(errors.UserError, match="Output already exists"):
        pa.command_pdf2csv(source, target)
    assert target.read_bytes() == b"original"
