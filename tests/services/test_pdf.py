# pylint: disable=too-many-lines
import argparse
import io
import tempfile
import types
from pathlib import Path

import pytest
from PIL import Image

from davo.services.photo import cli as photo_cli
from davo.services.photo import helpers, pdf


class FakeRect:
    def __init__(self, width, height, x0=0, y0=0):
        self.x0 = x0
        self.y0 = y0
        self.width = width
        self.height = height
        self.x1 = x0 + width
        self.y1 = y0 + height

    def as_tuple(self):
        return (self.x0, self.y0, self.x1, self.y1)


class FakeOutputPage:
    def __init__(self, width, height):
        self.width = width
        self.height = height
        self.shown = []
        self.clips = []
        self.inserted = []
        self.drawn = []
        self.text_writers = []
        self.operations = []

    def draw_rect(self, rect, color=None, fill=None, overlay=True):
        self.drawn.append((rect, color, fill, overlay))
        self.operations.append("draw_rect")

    def show_pdf_page(
        self, rect, doc, page_idx, keep_proportion=True, clip=None
    ):
        self.shown.append((rect, doc, page_idx, keep_proportion))
        self.clips.append(clip)
        self.operations.append("show_pdf_page")

    def insert_image(self, rect, stream, keep_proportion=True):
        self.inserted.append((rect, stream, keep_proportion))
        self.operations.append("insert_image")

    def insertImage(self, rect, stream):
        self.inserted.append((rect, stream, True))
        self.operations.append("insertImage")


class FakeFont:
    def __init__(self, fontname):
        self.fontname = fontname


class FakeTextWriter:
    def __init__(self, rect):
        self.rect = rect
        self.appended = []

    def append(self, point, text, font, fontsize):
        self.appended.append((point, text, font, fontsize))

    def write_text(self, page):
        page.text_writers.append(self)
        page.operations.append("write_text")


class FakePage:
    def __init__(
        self,
        use_legacy=False,
        with_rotation=True,
        images=None,
        rendered_bytes=None,
        text="",
        drawings=None,
        image_rects=None,
        rect=None,
    ):
        self.rotation = []
        self.rotation_legacy = []
        self.images = images or []
        self.rendered_bytes = rendered_bytes or b"rendered-page"
        self.pixmap_calls = []
        self.text = text
        self.drawings = drawings or []
        self.image_rects = image_rects or {}
        self.rect = rect or FakeRect(595, 842)
        if with_rotation:
            if use_legacy:
                self.setRotation = self._set_rotation_legacy
            else:
                self.set_rotation = self._set_rotation

    def _set_rotation(self, value):
        self.rotation.append(value)

    def _set_rotation_legacy(self, value):
        self.rotation_legacy.append(value)

    def get_images(self, full=True):
        return list(self.images)

    def get_texttrace(self):
        return [
            {
                "type": 0,
                "opacity": 1,
                "chars": [(ord(char),) for char in self.get_text()],
            }
        ]

    def get_text(self, output="text"):
        assert output == "text"
        return self.text

    def getText(self, output="text"):
        return self.get_text(output)

    def get_drawings(self):
        return list(self.drawings)

    def getDrawings(self):
        return self.get_drawings()

    def get_image_rects(self, xref):
        return list(self.image_rects.get(xref, []))

    def get_pixmap(self, **kwargs):
        self.pixmap_calls.append(kwargs)
        return FakePixmap(self.rendered_bytes)


class FakePixmap:
    def __init__(self, image_bytes):
        self.image_bytes = image_bytes

    def tobytes(self, output="png"):
        assert output == "png"
        return self.image_bytes


class FakeDoc:
    def __init__(self, page_count=1, pages=None, extracted_images=None):
        self.page_count = page_count
        self.pages = pages
        self.extracted_images = extracted_images or {}
        if self.pages is None:
            self.pages = [FakePage() for _ in range(page_count)]
        self.saved = []
        self.deleted = []
        self.inserted = []
        self.rewritten = []
        self.new_pages = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def load_page(self, idx):
        return self.pages[idx]

    def save(self, path, **kwargs):
        self.saved.append((path, kwargs))

    def delete_page(self, idx):
        self.deleted.append(idx)

    def insert_pdf(self, doc, from_page=None, to_page=None):
        self.inserted.append((doc, from_page, to_page))

    def extract_image(self, xref):
        return self.extracted_images[xref]

    def rewrite_images(self, **kwargs):
        self.rewritten.append(kwargs)

    def new_page(self, width, height):
        page = FakeOutputPage(width, height)
        self.new_pages.append(page)
        return page


@pytest.fixture(autouse=True)
def fake_paths(monkeypatch):
    input_paths = {
        "/a.pdf",
        "/a.txt",
        "/a_001.pdf",
        "/b.pdf",
        "/docs/merged.pdf",
        "/landscape.pdf",
        "/multi.pdf",
        "/scan.pdf",
        "/selected.pdf",
    }
    monkeypatch.setattr(
        pdf.os.path,
        "exists",
        lambda path: path in input_paths,
    )
    monkeypatch.setattr(pdf.os.path, "getsize", lambda _path: 1024)


@pytest.fixture()
def fake_fitz(mocker):
    docs = {"__created__": []}

    def _open(*args):
        if len(args) == 0:
            doc = FakeDoc(page_count=0)
            docs["__created__"].append(doc)
            return doc
        key = args[0]
        if key not in docs:
            docs[key] = FakeDoc(page_count=3)
        return docs[key]

    fitz_mod = types.SimpleNamespace(
        open=_open,
        Matrix=lambda x, y: (x, y),
        Rect=lambda x0, y0, x1, y1: (x0, y0, x1, y1),
        Font=FakeFont,
        TextWriter=FakeTextWriter,
    )
    mocker.patch("davo.services.photo.pdf._import_fitz", return_value=fitz_mod)
    return docs


def make_png_bytes(size=(8, 8), color=(255, 0, 0)):
    image = Image.new("RGB", size, color)
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def test_rotate_pages_sets_rotation_and_saves(fake_fitz):
    fake_fitz["/a.pdf"] = FakeDoc(page_count=2, pages=[FakePage(), FakePage()])

    status = pdf.rotate_pages("/a.pdf", "/out.pdf", direction="right")

    assert status is True
    assert fake_fitz["/a.pdf"].saved == [("/out.pdf", {})]
    assert fake_fitz["/a.pdf"].pages[0].rotation == [90]
    assert fake_fitz["/a.pdf"].pages[1].rotation == [90]


def test_rotate_pages_supports_legacy_api(fake_fitz):
    fake_fitz["/a.pdf"] = FakeDoc(
        page_count=1,
        pages=[FakePage(use_legacy=True)],
    )

    status = pdf.rotate_pages("/a.pdf", "/out.pdf", direction="left")

    assert status is True
    assert fake_fitz["/a.pdf"].pages[0].rotation_legacy == [270]


def test_rotate_pages_raises_without_rotation_api(fake_fitz):
    fake_fitz["/a.pdf"] = FakeDoc(
        page_count=1,
        pages=[FakePage(with_rotation=False)],
    )

    with pytest.raises(RuntimeError, match="does not support rotation"):
        pdf.rotate_pages("/a.pdf", "/out.pdf", direction="right")


def test_rotate_pages_marks_source_after_saving(mocker, fake_fitz):
    source = fake_fitz["/a.pdf"] = FakeDoc(page_count=1)

    def link_after_save(_input, _marker):
        assert source.saved == [("/a_rotated.pdf", {})]

    link = mocker.patch.object(pdf.os, "link", side_effect=link_after_save)
    unlink = mocker.patch.object(pdf.os, "unlink")

    status = pdf.rotate_pages(
        "/a.pdf", None, direction="right", rename_processed=True
    )

    assert status is True
    link.assert_called_once_with("/a.pdf", "/a_processed.pdf")
    unlink.assert_called_once_with("/a.pdf")


def test_delete_pages_uses_one_based_and_descending(fake_fitz):
    fake_fitz["/a.pdf"] = FakeDoc(page_count=5)

    status = pdf.delete_pages("/a.pdf", None, pages=[1, 5, 3, 3])

    assert status is True
    assert fake_fitz["/a.pdf"].deleted == [4, 2, 0]
    assert fake_fitz["/a.pdf"].saved == [("/a_deleted.pdf", {})]


def test_split_pages_overwrites_collision_with_warning(
    monkeypatch, fake_fitz, caplog
):
    monkeypatch.setattr(pdf.os.path, "exists", lambda _path: True)
    fake_fitz["/a.pdf"] = FakeDoc(page_count=4)

    status = pdf.split_pages(
        "/a.pdf",
        None,
        pages=[1, 3],
        verbose=True,
        rewrite=True,
    )

    assert status is True
    assert "overwriting existing output file: /a_split_001.pdf" in caplog.text
    assert "overwriting existing output file: /a_split_002.pdf" in caplog.text


def test_clean_file_uses_default_output_and_save_options(fake_fitz):
    fake_fitz["/a.pdf"] = FakeDoc(page_count=2)

    status = pdf.clean_file("/a.pdf", None)

    assert status is True
    assert fake_fitz["/a.pdf"].saved == [
        ("/a_cleaned.pdf", {"garbage": 3, "deflate": True, "clean": True})
    ]


@pytest.mark.parametrize(
    ("operation", "args", "kwargs"),
    [
        (pdf.scale_file, ("/a.pdf", "/a.pdf"), {}),
        (pdf.merge_files, (["/a.pdf", "/b.pdf"], "/b.pdf"), {}),
        (pdf.rotate_pages, ("/a.pdf", "/a.pdf"), {}),
        (pdf.delete_pages, ("/a.pdf", "/a.pdf"), {"pages": [1]}),
        (pdf.clean_file, ("/a.pdf", "/a.pdf"), {}),
        (pdf.compress_file, ("/a.pdf", "/a.pdf", 96), {}),
    ],
)
def test_pdf_operations_refuse_to_overwrite_input(
    fake_fitz, caplog, operation, args, kwargs
):
    fake_fitz["/a.pdf"] = FakeDoc(page_count=2)

    status = operation(*args, **kwargs)

    assert status is False
    assert "refusing to overwrite input file" in caplog.text
    assert fake_fitz["/a.pdf"].saved == []


def test_rewrite_flag_never_allows_overwriting_input(fake_fitz, caplog):
    fake_fitz["/a.pdf"] = FakeDoc(page_count=1)

    status = pdf.clean_file("/a.pdf", "/a.pdf", rewrite=True)

    assert status is False
    assert "refusing to overwrite input file" in caplog.text
    assert fake_fitz["/a.pdf"].saved == []


@pytest.mark.parametrize("output_path", [None, "/a_cleaned.pdf"])
def test_existing_output_can_be_rewritten_only_if_automatic(
    monkeypatch, fake_fitz, caplog, output_path
):
    monkeypatch.setattr(
        pdf.os.path,
        "exists",
        lambda path: path in {"/a.pdf", "/a_cleaned.pdf"},
    )
    fake_fitz["/a.pdf"] = FakeDoc(page_count=1)

    status = pdf.clean_file("/a.pdf", output_path)

    assert status is False
    assert "output files already exist" in caplog.text
    assert fake_fitz["/a.pdf"].saved == []

    status = pdf.clean_file("/a.pdf", output_path, rewrite=True)

    if output_path is not None:
        assert status is False
        assert fake_fitz["/a.pdf"].saved == []
        return

    assert status is True
    assert "overwriting existing output file: /a_cleaned.pdf" in caplog.text
    assert fake_fitz["/a.pdf"].saved == [
        ("/a_cleaned.pdf", {"garbage": 3, "deflate": True, "clean": True})
    ]


def test_merge_refuses_automatic_output_that_is_an_input(fake_fitz, caplog):
    status = pdf.merge_files(["/a.pdf", "/a_merged.pdf"], None)

    assert status is False
    assert "refusing to overwrite input file: /a_merged.pdf" in caplog.text
    assert fake_fitz["__created__"] == []


def test_split_refuses_computed_target_that_is_input(fake_fitz, caplog):
    fake_fitz["/a_001.pdf"] = FakeDoc(page_count=2)

    status = pdf.split_pages(
        "/a_001.pdf",
        "/a.pdf",
        pages=[1],
    )

    assert status is False
    assert "refusing to overwrite input file: /a_001.pdf" in caplog.text
    assert fake_fitz["__created__"] == []


def test_output_guard_recognizes_relative_and_absolute_input(
    monkeypatch, tmp_path, caplog, fake_fitz
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(pdf.os.path, "exists", lambda _path: True)
    fake_fitz["input.pdf"] = FakeDoc(page_count=1)

    status = pdf.clean_file(
        "input.pdf",
        str(tmp_path / "input.pdf"),
    )

    assert status is False
    assert "refusing to overwrite input file" in caplog.text


def test_compress_file_rewrites_images_and_saves(fake_fitz):
    fake_fitz["/a.pdf"] = FakeDoc(page_count=2)

    status = pdf.compress_file("/a.pdf", "/out.pdf", 300)

    assert status is True
    assert fake_fitz["/a.pdf"].rewritten == [
        {
            "dpi_threshold": 301,
            "dpi_target": 300,
            "quality": 80,
            "lossy": True,
            "lossless": True,
            "bitonal": True,
            "color": True,
            "gray": True,
            "set_to_gray": False,
        }
    ]
    assert fake_fitz["/a.pdf"].saved == [
        ("/out.pdf", {"garbage": 3, "deflate": True, "clean": True})
    ]


def test_form_files_places_pdf_pages_without_enlarging(fake_fitz):
    fake_fitz["/multi.pdf"] = FakeDoc(
        page_count=2,
        pages=[
            FakePage(rect=FakeRect(100, 200)),
            FakePage(rect=FakeRect(400, 200)),
        ],
    )

    status = pdf.form_files(
        ["/multi.pdf"],
        "/out.pdf",
        paper_format="a6",
    )

    assert status is True
    result = fake_fitz["__created__"][0]
    portrait, landscape = result.new_pages
    a6_width, a6_height = pdf._PAPER_FORMATS["a6"]
    assert (portrait.width, portrait.height) == (a6_width, a6_height)
    assert (landscape.width, landscape.height) == (a6_height, a6_width)
    first_rect = portrait.shown[0][0]
    assert first_rect == pytest.approx(
        ((a6_width - 100) / 2, (a6_height - 200) / 2,
         (a6_width + 100) / 2, (a6_height + 200) / 2)
    )
    second_rect = landscape.shown[0][0]
    assert second_rect == pytest.approx(
        (
            (a6_height - 400) / 2,
            (a6_width - 200) / 2,
            (a6_height + 400) / 2,
            (a6_width + 200) / 2,
        )
    )
    assert result.saved == [
        ("/out.pdf", {"garbage": 3, "deflate": True, "clean": True})
    ]


def test_form_files_crops_pdf_page_and_fits_cropped_area(fake_fitz):
    fake_fitz["/multi.pdf"] = FakeDoc(
        pages=[FakePage(rect=FakeRect(100, 200))]
    )

    assert pdf.form_files(
        ["/multi.pdf"], "/out.pdf", paper_format="a6",
        crop=["10%", "20%", "10%", "20%"],
    )

    page = fake_fitz["__created__"][0].new_pages[0]
    assert page.clips == [pytest.approx((20, 20, 80, 180))]
    shown = page.shown[0][0]
    assert shown[3] - shown[1] == pytest.approx(page.height)
    assert shown[2] - shown[0] > 60


def test_form_files_crops_raster_before_encoding(
    fake_fitz, monkeypatch, tmp_path
):
    source = tmp_path / "input.png"
    Image.new("RGBA", (100, 50), (255, 0, 0, 128)).save(source)
    monkeypatch.setattr(
        pdf.os.path, "exists", lambda path: path == str(source)
    )

    assert pdf.form_files(
        [str(source)], str(tmp_path / "out.pdf"), paper_format="a6",
        crop=["10%", "10px", "10%", "10px"],
    )

    stream = fake_fitz["__created__"][0].new_pages[0].inserted[0][1]
    with Image.open(io.BytesIO(stream)) as image:
        assert image.size == (80, 40)
        assert image.mode == "RGBA"


@pytest.mark.parametrize(
    "crop",
    [
        ["1px", "0", "0", "0"],
        ["-1%", "0", "0", "0"],
        ["none", "0", "0", "0"],
        ["50%", "0", "50%", "0"],
    ],
)
def test_form_files_rejects_invalid_crop_before_creating_result(
    fake_fitz, crop
):
    assert not pdf.form_files(
        ["/multi.pdf"], "/out.pdf", paper_format="a6", crop=crop
    )
    assert fake_fitz["__created__"] == []


@pytest.mark.parametrize(
    ("force_orientation", "expected_size"),
    [
        ("portrait", lambda size: (min(size), max(size))),
        ("landscape", lambda size: (max(size), min(size))),
    ],
)
def test_form_files_forces_sheet_orientation_without_rotating_pdf_content(
    fake_fitz, force_orientation, expected_size
):
    fake_fitz["/multi.pdf"] = FakeDoc(
        page_count=2,
        pages=[
            FakePage(rect=FakeRect(100, 200)),
            FakePage(rect=FakeRect(400, 200)),
        ],
    )

    assert pdf.form_files(
        ["/multi.pdf"], "/out.pdf", paper_format="a6",
        force_orientation=force_orientation,
    )

    result = fake_fitz["__created__"][0]
    expected_width, expected_height = expected_size(pdf._PAPER_FORMATS["a6"])
    assert [(page.width, page.height) for page in result.new_pages] == [
        (expected_width, expected_height),
        (expected_width, expected_height),
    ]
    # The portrait source is still taller than it is wide after placement.
    first_rect = result.new_pages[0].shown[0][0]
    assert first_rect[3] - first_rect[1] > first_rect[2] - first_rect[0]


def test_form_files_forced_orientation_normalizes_custom_page_size(fake_fitz):
    fake_fitz["/multi.pdf"] = FakeDoc(
        pages=[FakePage(rect=FakeRect(100, 200))]
    )

    assert pdf.form_files(
        ["/multi.pdf"], "/out.pdf", page_size=(500, 300),
        force_orientation="portrait",
    )

    page = fake_fitz["__created__"][0].new_pages[0]
    assert (page.width, page.height) == (300, 500)


def test_form_files_rejects_invalid_forced_orientation(fake_fitz):
    assert not pdf.form_files(
        ["/input.pdf"], "/out.pdf", paper_format="a4",
        force_orientation="diagonal",
    )
    assert fake_fitz["__created__"] == []


def test_form_files_debug_fill_precedes_pdf_placement(fake_fitz):
    fake_fitz["/multi.pdf"] = FakeDoc(
        pages=[FakePage(rect=FakeRect(100, 200))]
    )

    status = pdf.form_files(
        ["/multi.pdf"], "/out.pdf", paper_format="a6", debug_fill=True
    )

    assert status is True
    page = fake_fitz["__created__"][0].new_pages[0]
    a6_width, a6_height = pdf._PAPER_FORMATS["a6"]
    assert page.drawn == [
        ((0, 0, a6_width, a6_height), None, (1, 0, 1), False)
    ]
    assert page.operations == ["draw_rect", "show_pdf_page"]


def test_form_files_debug_fill_precedes_raster_placement(
    fake_fitz, monkeypatch, tmp_path
):
    source = tmp_path / "input.png"
    Image.new("RGBA", (100, 50), (255, 0, 0, 0)).save(source)
    monkeypatch.setattr(
        pdf.os.path, "exists", lambda path: path == str(source)
    )
    status = pdf.form_files(
        [str(source)], str(tmp_path / "out.pdf"), paper_format="a6",
        debug_fill=True,
    )

    assert status is True
    page = fake_fitz["__created__"][0].new_pages[0]
    a6_width, a6_height = pdf._PAPER_FORMATS["a6"]
    assert page.drawn == [
        ((0, 0, a6_height, a6_width), None, (1, 0, 1), False)
    ]
    assert page.operations == ["draw_rect", "insert_image"]


def test_form_files_does_not_draw_debug_fill_by_default(fake_fitz):
    fake_fitz["/multi.pdf"] = FakeDoc(
        pages=[FakePage(rect=FakeRect(100, 200))]
    )

    assert pdf.form_files(["/multi.pdf"], "/out.pdf", paper_format="a6")

    assert fake_fitz["__created__"][0].new_pages[0].drawn == []


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ("Привет\r\n\tмир".encode(), "Привет\n    мир"),
        ("Привет".encode("utf-8-sig"), "Привет"),
        ("Привет".encode("cp1251"), "Привет"),
    ],
)
def test_read_text_file_supports_expected_encodings(
    tmp_path, payload, expected
):
    source = tmp_path / "input.TXT"
    source.write_bytes(payload)

    assert pdf._read_text_file(str(source)) == expected  # pylint: disable=W0212


def test_form_files_renders_txt_on_selected_sheet(
    fake_fitz, monkeypatch, tmp_path
):
    source = tmp_path / "input.txt"
    source.write_text("first\n\nsecond")
    monkeypatch.setattr(
        pdf.os.path, "exists", lambda path: Path(path).exists()
    )

    assert pdf.form_files(
        [str(source)], str(tmp_path / "out.pdf"), paper_format="a6",
        crop=["49%", "49%", "49%", "49%"], debug_fill=True,
    )

    page = fake_fitz["__created__"][0].new_pages[0]
    assert (page.width, page.height) == pdf._PAPER_FORMATS["a6"]
    assert page.operations == ["draw_rect", "write_text"]
    assert [entry[1] for entry in page.text_writers[0].appended] == [
        "first", "", "second"
    ]
    assert page.text_writers[0].appended[0][2].fontname == "cour"


def test_form_files_rejects_invalid_txt_before_creating_result(
    fake_fitz, monkeypatch, tmp_path
):
    source = tmp_path / "invalid.txt"
    source.write_bytes(b"\x98")
    monkeypatch.setattr(
        pdf.os.path, "exists", lambda path: Path(path).exists()
    )

    assert not pdf.form_files(
        [str(source)], str(tmp_path / "out.pdf"), paper_format="a4"
    )
    assert fake_fitz["__created__"] == []


@pytest.mark.parametrize(
    "extension", [".pdf", ".jpg", ".png", ".bmp", ".txt"]
)
def test_form_files_renames_processed_sources_after_saving(
    fake_fitz, monkeypatch, tmp_path, extension
):
    source = tmp_path / f"input{extension}"
    if extension == ".pdf":
        source.write_bytes(b"pdf")
        fake_fitz[str(source)] = FakeDoc()
    elif extension == ".txt":
        source.write_text("text")
    else:
        Image.new("RGB", (8, 8), "red").save(source)
    output = tmp_path / "formed.pdf"
    monkeypatch.setattr(
        pdf.os.path, "exists", lambda path: Path(path).exists()
    )

    status = pdf.form_files(
        [str(source)], str(output), paper_format="a4", rename_processed=True
    )

    assert status is True
    assert fake_fitz["__created__"][0].saved == [
        (str(output), {"garbage": 3, "deflate": True, "clean": True})
    ]
    assert not source.exists()
    assert source.with_stem(f"{source.stem}_processed").exists()


def test_form_files_rejects_already_processed_source_before_creating_result(
    fake_fitz, tmp_path
):
    source = tmp_path / "input_processed.jpg"

    assert not pdf.form_files(
        [str(source)], str(tmp_path / "formed.pdf"), paper_format="a4",
        rename_processed=True,
    )
    assert fake_fitz["__created__"] == []


@pytest.mark.parametrize("rewrite", [False, True])
def test_form_files_rejects_existing_processed_target_before_saving(
    fake_fitz, monkeypatch, tmp_path, rewrite
):
    source = tmp_path / "input.jpg"
    target = tmp_path / "input_processed.jpg"
    source.write_bytes(b"input")
    target.write_bytes(b"existing")
    monkeypatch.setattr(
        pdf.os.path, "exists", lambda path: Path(path).exists()
    )

    assert not pdf.form_files(
        [str(source)], str(tmp_path / "formed.pdf"), paper_format="a4",
        rename_processed=True, rewrite=rewrite,
    )
    assert source.read_bytes() == b"input"
    assert target.read_bytes() == b"existing"
    assert fake_fitz["__created__"] == []


def test_form_files_rejects_processed_target_that_is_output(
    fake_fitz, monkeypatch, tmp_path
):
    source = tmp_path / "input.jpg"
    source.write_bytes(b"input")
    output = tmp_path / "input_processed.jpg"
    monkeypatch.setattr(
        pdf.os.path, "exists", lambda path: Path(path).exists()
    )

    assert not pdf.form_files(
        [str(source)], str(output), paper_format="a4", rename_processed=True
    )
    assert fake_fitz["__created__"] == []


def test_form_files_renames_duplicate_source_once(
    fake_fitz, monkeypatch, tmp_path
):
    source = tmp_path / "input.jpg"
    Image.new("RGB", (8, 8), "red").save(source)
    output = tmp_path / "formed.pdf"
    duplicate_path = f"{tmp_path}/./{source.name}"
    monkeypatch.setattr(
        pdf.os.path, "exists", lambda path: Path(path).exists()
    )

    assert pdf.form_files(
        [str(source), duplicate_path], str(output), paper_format="a4",
        rename_processed=True,
    )

    assert len(fake_fitz["__created__"][0].new_pages) == 2
    assert not source.exists()
    assert (tmp_path / "input_processed.jpg").exists()


def test_form_files_keeps_source_when_safe_rename_fails(
    fake_fitz, monkeypatch, tmp_path
):
    source = tmp_path / "input.jpg"
    Image.new("RGB", (8, 8), "red").save(source)
    output = tmp_path / "formed.pdf"
    monkeypatch.setattr(
        pdf.os.path, "exists", lambda path: Path(path).exists()
    )
    monkeypatch.setattr(pdf.os, "link", lambda *_args: (_ for _ in ()).throw(
        OSError("target changed")
    ))

    assert not pdf.form_files(
        [str(source)], str(output), paper_format="a4", rename_processed=True
    )
    assert fake_fitz["__created__"][0].saved == [
        (str(output), {"garbage": 3, "deflate": True, "clean": True})
    ]
    assert source.exists()
    assert not (tmp_path / "input_processed.jpg").exists()


def test_form_image_bytes_downsamples_jpeg_to_placed_dpi(tmp_path):
    source = tmp_path / "wide.jpg"
    Image.new("RGB", (2000, 1000), "red").save(source, quality=95)

    payload = pdf._form_image_bytes(  # pylint: disable=W0212
        str(source), FakeRect(144, 72), dpi=200, quality=37
    )

    with Image.open(io.BytesIO(payload)) as image:
        assert image.format == "JPEG"
        assert image.size == (400, 200)


def test_form_image_bytes_does_not_enlarge_and_preserves_png_alpha(tmp_path):
    source = tmp_path / "transparent.png"
    Image.new("RGBA", (10, 20), (255, 0, 0, 100)).save(source)

    payload = pdf._form_image_bytes(  # pylint: disable=W0212
        str(source), FakeRect(144, 288), dpi=200, quality=80
    )

    with Image.open(io.BytesIO(payload)) as image:
        assert image.format == "PNG"
        assert image.size == (10, 20)
        assert image.mode == "RGBA"
        assert image.getpixel((0, 0))[3] == 100


@pytest.mark.parametrize("dpi", [72, 96])
def test_compress_file_supports_low_dpi_presets(fake_fitz, dpi):
    fake_fitz["/a.pdf"] = FakeDoc(page_count=1)

    status = pdf.compress_file("/a.pdf", "/out.pdf", dpi)

    assert status is True
    rewrite = fake_fitz["/a.pdf"].rewritten[0]
    assert rewrite["dpi_threshold"] == dpi + 1
    assert rewrite["dpi_target"] == dpi


def test_compress_file_uses_default_output_name(fake_fitz):
    fake_fitz["/a.pdf"] = FakeDoc(page_count=2)

    status = pdf.compress_file("/a.pdf", None, 200)

    assert status is True
    assert fake_fitz["/a.pdf"].saved == [
        (
            "/a_compressed_200dpi.pdf",
            {"garbage": 3, "deflate": True, "clean": True},
        )
    ]


def test_compress_file_supports_quality_override_and_grayscale(fake_fitz):
    fake_fitz["/a.pdf"] = FakeDoc(page_count=1)

    status = pdf.compress_file(
        "/a.pdf",
        "/out.pdf",
        400,
        quality=55,
        grayscale=True,
    )

    assert status is True
    assert fake_fitz["/a.pdf"].rewritten == [
        {
            "dpi_threshold": 401,
            "dpi_target": 400,
            "quality": 55,
            "lossy": True,
            "lossless": True,
            "bitonal": True,
            "color": True,
            "gray": True,
            "set_to_gray": True,
        }
    ]


def test_compress_file_logs_size_report(monkeypatch, fake_fitz):
    fake_fitz["/a.pdf"] = FakeDoc(page_count=1)
    size_map = {"/a.pdf": 2048, "/out.pdf": 1024}
    logged = []

    monkeypatch.setattr(pdf.os.path, "getsize", lambda path: size_map[path])
    monkeypatch.setattr(
        pdf.logger,
        "info",
        lambda msg, *args: logged.append((msg, args)),
    )

    status = pdf.compress_file("/a.pdf", "/out.pdf", 300)

    assert status is True
    assert logged == [
        (
            "pdf.compress: size %s -> %s (%.2f%%)",
            ("   2.00 K", "1024.00  ", 50.0),
        )
    ]


def test_compress_file_returns_false_for_missing_input(monkeypatch, fake_fitz):
    monkeypatch.setattr(pdf.os.path, "exists", lambda _path: False)

    status = pdf.compress_file("/missing.pdf", "/out.pdf", 300, verbose=True)

    assert status is False
    assert "/missing.pdf" not in fake_fitz


def test_compress_file_returns_false_for_non_pdf(fake_fitz):
    fake_fitz["/a.txt"] = FakeDoc(page_count=1)

    status = pdf.compress_file("/a.txt", "/out.pdf", 400, verbose=True)

    assert status is False
    assert fake_fitz["/a.txt"].rewritten == []


def test_merge_files_returns_false_when_nothing_added(monkeypatch, fake_fitz):
    monkeypatch.setattr(pdf.os.path, "exists", lambda _path: False)

    status = pdf.merge_files(["/missing.pdf"], "/out.pdf", verbose=True)

    assert status is False


def test_merge_files_inserts_txt_as_a4_portrait(
    fake_fitz, monkeypatch, tmp_path
):
    source = tmp_path / "note.TXT"
    source.write_text("hello")
    output = tmp_path / "merged.pdf"
    monkeypatch.setattr(
        pdf.os.path, "exists", lambda path: Path(path).exists()
    )

    assert pdf.merge_files([str(source)], str(output))

    result = fake_fitz["__created__"][0]
    page = result.new_pages[0]
    assert (page.width, page.height) == pdf._PAPER_FORMATS["a4"]
    assert [entry[1] for entry in page.text_writers[0].appended] == ["hello"]


def test_merge_files_places_html_as_a4_portrait_pdf(
    fake_fitz, monkeypatch, tmp_path
):
    source = tmp_path / "receipt.HTML"
    source.write_text("<p>receipt</p>")
    rendered = "/rendered-html.pdf"
    fake_fitz[rendered] = FakeDoc(pages=[FakePage(rect=FakeRect(400, 200))])
    monkeypatch.setattr(
        pdf.os.path, "exists", lambda path: Path(path).exists()
    )
    monkeypatch.setattr(
        pdf, "_render_html_to_pdf", lambda *_args, **_kwargs: rendered
    )

    assert pdf.merge_files([str(source)], str(tmp_path / "merged.pdf"))

    page = fake_fitz["__created__"][0].new_pages[0]
    assert (page.width, page.height) == pdf._PAPER_FORMATS["a4"]
    assert page.shown[0][1] is fake_fitz[rendered]
    assert page.shown[0][3] is True


def test_render_html_to_pdf_uses_safe_file_uri_and_browser_command(
    monkeypatch, tmp_path
):
    source = tmp_path / "чек with space.html"
    source.write_text("<p>receipt</p>")
    calls = []
    signals = []
    monkeypatch.setattr(pdf, "_find_html_browser", lambda: "/browser")
    monkeypatch.setattr(
        pdf.os.path,
        "isfile",
        lambda path: Path(path).exists() or str(path).endswith(".pdf"),
    )
    monkeypatch.setattr(pdf.os.path, "getsize", lambda _path: 1)
    monkeypatch.setattr(
        pdf.os, "killpg", lambda pid, sig: signals.append((pid, sig))
    )
    process = types.SimpleNamespace(
        returncode=0,
        pid=999999,
        poll=lambda: None,
        communicate=lambda **_kwargs: (b"", b""),
    )
    monkeypatch.setattr(
        pdf.subprocess,
        "Popen",
        lambda command, **kwargs: (
            calls.append((command, kwargs))
            or process
        ),
    )
    fitz = types.SimpleNamespace(open=lambda _path: FakeDoc(page_count=1))

    with tempfile.TemporaryDirectory() as temp_dir:
        rendered = pdf._render_html_to_pdf(fitz, str(source), temp_dir)

    command, kwargs = calls[0]
    assert command[0] == "/browser"
    assert "--allow-file-access-from-files" in command
    assert "--no-pdf-header-footer" in command
    assert (
        f"--timeout={pdf._HTML_BROWSER_CAPTURE_TIMEOUT_MILLISECONDS}"
        in command
    )
    assert command[-1] == source.resolve().as_uri()
    assert any(item == f"--print-to-pdf={rendered}" for item in command)
    assert kwargs == {
        "start_new_session": True,
        "stdout": kwargs["stdout"],
        "stderr": kwargs["stderr"],
    }
    assert kwargs["stdout"] is not pdf.subprocess.PIPE
    assert kwargs["stderr"] is not pdf.subprocess.PIPE
    assert signals == [(999999, pdf.signal.SIGTERM)]


def test_render_html_to_pdf_adds_macos_browser_dialog_flags(
    monkeypatch, tmp_path
):
    source = tmp_path / "receipt.html"
    source.write_text("<p>receipt</p>")
    calls = []
    monkeypatch.setattr(pdf, "_find_html_browser", lambda: "/browser")
    monkeypatch.setattr(pdf.sys, "platform", "darwin")
    monkeypatch.setattr(
        pdf.os.path,
        "isfile",
        lambda path: Path(path).exists() or str(path).endswith(".pdf"),
    )
    monkeypatch.setattr(pdf.os.path, "getsize", lambda _path: 1)
    monkeypatch.setattr(
        pdf.subprocess,
        "Popen",
        lambda command, **_kwargs: (
            calls.append(command)
            or types.SimpleNamespace(
                returncode=0,
                pid=999999,
                poll=lambda: None,
                communicate=lambda **_kwargs: (b"", b""),
            )
        ),
    )
    fitz = types.SimpleNamespace(open=lambda _path: FakeDoc(page_count=1))

    with tempfile.TemporaryDirectory() as temp_dir:
        pdf._render_html_to_pdf(fitz, str(source), temp_dir)

    assert "--use-mock-keychain" in calls[0]
    assert "--disable-features=DialMediaRouteProvider" in calls[0]
    assert "--no-first-run" in calls[0]
    assert "--no-default-browser-check" in calls[0]


def test_render_html_to_pdf_does_not_add_macos_flags_elsewhere(
    monkeypatch, tmp_path
):
    source = tmp_path / "receipt.html"
    source.write_text("<p>receipt</p>")
    calls = []
    monkeypatch.setattr(pdf, "_find_html_browser", lambda: "/browser")
    monkeypatch.setattr(pdf.sys, "platform", "linux")
    monkeypatch.setattr(
        pdf.os.path,
        "isfile",
        lambda path: Path(path).exists() or str(path).endswith(".pdf"),
    )
    monkeypatch.setattr(pdf.os.path, "getsize", lambda _path: 1)
    monkeypatch.setattr(
        pdf.subprocess,
        "Popen",
        lambda command, **_kwargs: (
            calls.append(command)
            or types.SimpleNamespace(
                returncode=0,
                pid=999999,
                poll=lambda: None,
                communicate=lambda **_kwargs: (b"", b""),
            )
        ),
    )
    fitz = types.SimpleNamespace(open=lambda _path: FakeDoc(page_count=1))

    with tempfile.TemporaryDirectory() as temp_dir:
        pdf._render_html_to_pdf(fitz, str(source), temp_dir)

    assert "--use-mock-keychain" not in calls[0]
    assert "--disable-features=DialMediaRouteProvider" not in calls[0]


def test_render_html_to_pdf_verbose_includes_chrome_stderr(
    monkeypatch, tmp_path
):
    source = tmp_path / "receipt.html"
    source.write_text("<p>receipt</p>")
    calls = []
    monkeypatch.setattr(pdf, "_find_html_browser", lambda: "/browser")
    def popen(command, **kwargs):
        calls.append(command)
        kwargs["stderr"].write(b"Chrome diagnostic")
        return types.SimpleNamespace(
            returncode=1,
            poll=lambda: 1,
            communicate=lambda **_kwargs: (b"", b"Chrome diagnostic"),
        )

    monkeypatch.setattr(pdf.subprocess, "Popen", popen)

    with tempfile.TemporaryDirectory() as temp_dir:
        with pytest.raises(pdf.HtmlRenderError) as error:
            pdf._render_html_to_pdf(
                object(), str(source), temp_dir, verbose=True
            )

    assert "--enable-logging=stderr" in calls[0]
    assert "--v=1" not in calls[0]
    assert "Chrome command: /browser" in str(error.value)
    assert "Chrome diagnostic" in str(error.value)


def test_render_html_to_pdf_hides_chrome_stderr_without_verbose(
    monkeypatch, tmp_path
):
    source = tmp_path / "receipt.html"
    source.write_text("<p>receipt</p>")
    monkeypatch.setattr(pdf, "_find_html_browser", lambda: "/browser")
    monkeypatch.setattr(
        pdf.subprocess,
        "Popen",
        lambda *_args, **_kwargs: types.SimpleNamespace(
            returncode=1,
            poll=lambda: 1,
            communicate=lambda **_kwargs: (b"", b"Chrome diagnostic"),
        ),
    )

    with tempfile.TemporaryDirectory() as temp_dir:
        with pytest.raises(pdf.HtmlRenderError) as error:
            pdf._render_html_to_pdf(object(), str(source), temp_dir)

    assert str(error.value) == "browser failed to render HTML (exit 1)"


def test_render_html_to_pdf_timeout_stops_browser_process_group(
    monkeypatch, tmp_path
):
    source = tmp_path / "receipt.html"
    source.write_text("<p>receipt</p>")
    signals = []

    class TimedOutProcess:
        pid = 123
        returncode = None

        def __init__(self):
            self.calls = 0

        def poll(self):
            return None

        def communicate(self, **_kwargs):
            self.calls += 1
            if self.calls < 2:
                raise pdf.subprocess.TimeoutExpired("browser", 10)
            return (b"", b"Chrome timeout diagnostic")

    monkeypatch.setattr(pdf, "_find_html_browser", lambda: "/browser")
    def popen(*_args, **kwargs):
        kwargs["stderr"].write(b"Chrome timeout diagnostic")
        return TimedOutProcess()

    monkeypatch.setattr(pdf.subprocess, "Popen", popen)
    monkeypatch.setattr(
        pdf.os, "killpg", lambda pid, sig: signals.append((pid, sig))
    )
    monkeypatch.setattr(pdf, "_HTML_RENDER_TIMEOUT_SECONDS", 0)

    with tempfile.TemporaryDirectory() as temp_dir:
        with pytest.raises(pdf.HtmlRenderError, match="timed out") as error:
            pdf._render_html_to_pdf(
                object(), str(source), temp_dir, verbose=True
            )

    assert signals == [
        (123, pdf.signal.SIGTERM),
        (123, pdf.signal.SIGKILL),
    ]
    assert "Chrome timeout diagnostic" in str(error.value)
    assert "Chrome process stopped after SIGKILL" in str(error.value)


def test_render_html_to_pdf_rejects_missing_pdf_after_browser_success(
    monkeypatch, tmp_path
):
    source = tmp_path / "receipt.html"
    source.write_text("<p>receipt</p>")
    monkeypatch.setattr(pdf, "_find_html_browser", lambda: "/browser")
    monkeypatch.setattr(
        pdf.subprocess,
        "Popen",
        lambda *_args, **_kwargs: types.SimpleNamespace(
            returncode=0,
            poll=lambda: 0,
            communicate=lambda **_kwargs: (b"", b""),
        ),
    )

    with tempfile.TemporaryDirectory() as temp_dir:
        with pytest.raises(pdf.HtmlRenderError, match="did not create a PDF"):
            pdf._render_html_to_pdf(object(), str(source), temp_dir)


def test_render_html_to_pdf_rejects_unopenable_pdf(monkeypatch, tmp_path):
    source = tmp_path / "receipt.html"
    source.write_text("<p>receipt</p>")

    class Process:
        returncode = 0

        def __init__(self):
            self.polls = iter((None, 0))

        def poll(self):
            return next(self.polls)

    def popen(command, **_kwargs):
        output = next(arg.split("=", 1)[1] for arg in command
                      if arg.startswith("--print-to-pdf="))
        Path(output).write_bytes(b"not a PDF")
        return Process()

    monkeypatch.setattr(pdf, "_find_html_browser", lambda: "/browser")
    monkeypatch.setattr(pdf.subprocess, "Popen", popen)
    monkeypatch.setattr(pdf.time, "sleep", lambda _seconds: None)
    fitz = types.SimpleNamespace(
        open=lambda _path: (_ for _ in ()).throw(ValueError("bad PDF"))
    )

    with tempfile.TemporaryDirectory() as temp_dir:
        with pytest.raises(pdf.HtmlRenderError, match="invalid PDF"):
            pdf._render_html_to_pdf(fitz, str(source), temp_dir)


def test_render_html_to_pdf_rejects_pdf_that_never_stabilizes(
    monkeypatch, tmp_path
):
    source = tmp_path / "receipt.html"
    source.write_text("<p>receipt</p>")

    class Process:
        returncode = 0

        def __init__(self):
            self.polls = iter((None, 0))

        def poll(self):
            return next(self.polls)

    def popen(command, **_kwargs):
        output = next(arg.split("=", 1)[1] for arg in command
                      if arg.startswith("--print-to-pdf="))
        Path(output).write_bytes(b"PDF")
        return Process()

    sizes = iter((1, 2, 2))
    monkeypatch.setattr(pdf, "_find_html_browser", lambda: "/browser")
    monkeypatch.setattr(pdf.subprocess, "Popen", popen)
    monkeypatch.setattr(pdf.os.path, "getsize", lambda _path: next(sizes))
    monkeypatch.setattr(pdf.time, "sleep", lambda _seconds: None)
    fitz = types.SimpleNamespace(open=lambda _path: FakeDoc(page_count=1))

    with tempfile.TemporaryDirectory() as temp_dir:
        with pytest.raises(pdf.HtmlRenderError, match="stable PDF"):
            pdf._render_html_to_pdf(fitz, str(source), temp_dir)


def test_form_files_prepares_html_as_pdf_before_creating_result(
    fake_fitz, monkeypatch, tmp_path
):
    source = tmp_path / "receipt.htm"
    source.write_text("<p>receipt</p>")
    rendered = "/rendered-html.pdf"
    fake_fitz[rendered] = FakeDoc(pages=[FakePage(rect=FakeRect(100, 200))])
    monkeypatch.setattr(
        pdf.os.path, "exists", lambda path: Path(path).exists()
    )
    monkeypatch.setattr(
        pdf, "_render_html_to_pdf", lambda *_args, **_kwargs: rendered
    )

    assert pdf.form_files(
        [str(source)], str(tmp_path / "formed.pdf"), paper_format="a6",
        force_orientation="landscape", debug_fill=True,
        crop=["5%", "5%", "5%", "5%"],
    )

    page = fake_fitz["__created__"][0].new_pages[0]
    assert (page.width, page.height) == tuple(
        reversed(pdf._PAPER_FORMATS["a6"])
    )
    assert page.operations == ["draw_rect", "show_pdf_page"]


def test_form_files_rejects_html_pixel_crop_before_creating_result(
    fake_fitz, monkeypatch, tmp_path
):
    source = tmp_path / "receipt.html"
    source.write_text("<p>receipt</p>")
    rendered = "/rendered-html.pdf"
    fake_fitz[rendered] = FakeDoc()
    monkeypatch.setattr(
        pdf.os.path, "exists", lambda path: Path(path).exists()
    )
    monkeypatch.setattr(
        pdf, "_render_html_to_pdf", lambda *_args, **_kwargs: rendered
    )

    assert not pdf.form_files(
        [str(source)], str(tmp_path / "formed.pdf"), paper_format="a4",
        crop=["1px", "0", "0", "0"],
    )
    assert fake_fitz["__created__"] == []


def test_text_layout_wraps_long_words_and_adds_blank_page(fake_fitz):
    result = FakeDoc(page_count=0)
    width = 72.0
    pdf._render_text_pages(  # pylint: disable=W0212
        types.SimpleNamespace(
            Rect=lambda *values: values,
            Font=FakeFont,
            TextWriter=FakeTextWriter,
        ),
        result,
        "x" * 20,
        (width, 100.0),
    )

    rendered = [
        entry[1]
        for page in result.new_pages
        for entry in page.text_writers[0].appended
    ]
    assert rendered == ["xx"] * 10

    blank_result = FakeDoc(page_count=0)
    pdf._render_text_pages(  # pylint: disable=W0212
        types.SimpleNamespace(
            Rect=lambda *values: values,
            Font=FakeFont,
            TextWriter=FakeTextWriter,
        ),
        blank_result,
        "",
        pdf._PAPER_FORMATS["a4"],
    )
    assert len(blank_result.new_pages) == 1


def test_extract_images_uses_default_prefix_and_global_counter(
    monkeypatch, fake_fitz
):
    monkeypatch.setattr(
        pdf.os.path,
        "exists",
        lambda path: path == "/a.pdf",
    )
    fake_fitz["/a.pdf"] = FakeDoc(
        page_count=3,
        pages=[
            FakePage(images=[(11,), (12,)]),
            FakePage(images=[]),
            FakePage(images=[(31,)]),
        ],
        extracted_images={
            11: {"image": b"img-11", "ext": "png"},
            12: {"image": b"img-12", "ext": "jpeg"},
            31: {"image": b"img-31", "ext": "png"},
        },
    )
    written = []
    monkeypatch.setattr(
        pdf,
        "_write_extracted_image",
        lambda image_bytes, source_ext, target_path, output_type: (
            written.append(
                (image_bytes, source_ext, target_path, output_type)
            )
        ),
    )

    status = pdf.extract_images("/a.pdf", None)

    assert status is True
    assert written == [
        (b"img-11", "png", "/a_extracted_001.jpg", "jpg"),
        (b"img-12", "jpg", "/a_extracted_002.jpg", "jpg"),
        (b"img-31", "png", "/a_extracted_003.jpg", "jpg"),
    ]


def test_extract_images_respects_selected_page_order_and_output_type(
    monkeypatch, fake_fitz
):
    monkeypatch.setattr(
        pdf.os.path,
        "exists",
        lambda path: path == "/a.pdf",
    )
    fake_fitz["/a.pdf"] = FakeDoc(
        page_count=3,
        pages=[
            FakePage(images=[(11,)]),
            FakePage(images=[(22,), (23,)]),
            FakePage(images=[(33,)]),
        ],
        extracted_images={
            11: {"image": b"img-11", "ext": "png"},
            22: {"image": b"img-22", "ext": "png"},
            23: {"image": b"img-23", "ext": "png"},
            33: {"image": b"img-33", "ext": "png"},
        },
    )
    written = []
    monkeypatch.setattr(
        pdf,
        "_write_extracted_image",
        lambda image_bytes, source_ext, target_path, output_type: (
            written.append(
                (image_bytes, source_ext, target_path, output_type)
            )
        ),
    )

    status = pdf.extract_images(
        "/a.pdf",
        "/tmp/out.png",
        pages=[2, 1],
        output_type="png",
    )

    assert status is True
    assert written == [
        (b"img-22", "png", "/tmp/out_001.png", "png"),
        (b"img-23", "png", "/tmp/out_002.png", "png"),
        (b"img-11", "png", "/tmp/out_003.png", "png"),
    ]


def test_extract_images_returns_false_when_no_embedded_images(
    monkeypatch, fake_fitz
):
    monkeypatch.setattr(
        pdf.os.path,
        "exists",
        lambda path: path == "/a.pdf",
    )
    fake_fitz["/a.pdf"] = FakeDoc(
        page_count=2,
        pages=[FakePage(images=[]), FakePage(images=[])],
    )

    status = pdf.extract_images(
        "/a.pdf",
        None,
        verbose=True,
        rewrite=True,
    )

    assert status is False


def test_extract_images_rejects_invalid_type():
    with pytest.raises(ValueError, match="unsupported image type"):
        pdf.extract_images("/a.pdf", None, output_type="gif")


def test_extract_images_overwrites_collision_with_warning(
    monkeypatch, fake_fitz, caplog
):
    monkeypatch.setattr(
        pdf.os.path,
        "exists",
        lambda path: path in {"/a.pdf", "/a_extracted_001.jpg"},
    )
    fake_fitz["/a.pdf"] = FakeDoc(
        page_count=1,
        pages=[FakePage(images=[(11,)])],
        extracted_images={11: {"image": b"img-11", "ext": "png"}},
    )
    written = []
    monkeypatch.setattr(
        pdf,
        "_write_extracted_image",
        lambda *args: written.append(args),
    )

    status = pdf.extract_images(
        "/a.pdf",
        None,
        verbose=True,
        rewrite=True,
    )

    assert status is True
    assert written
    assert "overwriting existing output file: /a_extracted_001.jpg" in (
        caplog.text
    )


def test_extract_images_whole_page_mode_renders_selected_pages(
    monkeypatch, fake_fitz
):
    monkeypatch.setattr(
        pdf.os.path,
        "exists",
        lambda path: path == "/a.pdf",
    )
    fake_fitz["/a.pdf"] = FakeDoc(
        page_count=3,
        pages=[
            FakePage(images=[], rendered_bytes=b"page-1"),
            FakePage(images=[], rendered_bytes=b"page-2"),
            FakePage(images=[(31,)], rendered_bytes=b"page-3"),
        ],
        extracted_images={31: {"image": b"img-31", "ext": "png"}},
    )
    written = []
    monkeypatch.setattr(
        pdf,
        "_write_extracted_image",
        lambda image_bytes, source_ext, target_path, output_type: (
            written.append(
                (image_bytes, source_ext, target_path, output_type)
            )
        ),
    )

    status = pdf.extract_images(
        "/a.pdf",
        None,
        pages=[2, 1],
        output_type="png",
        whole_page=True,
    )

    assert status is True
    assert written == [
        (b"page-2", "png", "/a_extracted_001.png", "png"),
        (b"page-1", "png", "/a_extracted_002.png", "png"),
    ]
    assert fake_fitz["/a.pdf"].pages[1].pixmap_calls == [{"dpi": 300}]
    assert fake_fitz["/a.pdf"].pages[0].pixmap_calls == [{"dpi": 300}]


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (
            ["merge", "cover.pdf", "/tmp/body.pdf", "-o", "all.pdf"],
            {"inf": ["cover.pdf", "/tmp/body.pdf"], "out": "all.pdf"},
        ),
        (
            ["rotate", "scan.pdf", "-o", "/tmp/out.pdf", "-d", "left"],
            {"inf": "scan.pdf", "out": "/tmp/out.pdf", "dir": "left"},
        ),
        (
            ["delete", "scan.pdf", "-o", "out.pdf", "-p", "2", "4"],
            {"inf": "scan.pdf", "out": "out.pdf", "pages": [2, 4]},
        ),
        (
            ["split", "scan.pdf", "-o", "out.pdf", "-p", "3", "7"],
            {"inf": "scan.pdf", "out": "out.pdf", "pages": [3, 7]},
        ),
        (
            ["clean", "/tmp/scan.pdf", "-o", "clean.pdf"],
            {"inf": "/tmp/scan.pdf", "out": "clean.pdf"},
        ),
        (
            [
                "compress",
                "scan.pdf",
                "-o",
                "small.pdf",
                "--dpi",
                "200",
                "--quality",
                "60",
                "--grayscale",
            ],
            {
                "inf": ["scan.pdf"],
                "out": "small.pdf",
                "dpi": 200,
                "quality": 60,
                "grayscale": True,
            },
        ),
        (
            [
                "extract",
                "scan.pdf",
                "-o",
                "/tmp/page.png",
                "-p",
                "1",
                "3",
                "-t",
                "png",
                "-w",
            ],
            {
                "inf": "scan.pdf",
                "out": "/tmp/page.png",
                "pages": [1, 3],
                "type": "png",
                "whole_page": True,
            },
        ),
        (
            ["info", "/documents/scan.pdf", "-p", "2", "1"],
            {"inf": ["/documents/scan.pdf"], "pages": [2, 1]},
        ),
        (
            [
                "scale",
                "scan.pdf",
                "-o",
                "out.pdf",
                "-p",
                "2",
                "1",
                "--format",
                "a5",
            ],
            {
                "inf": "scan.pdf",
                "out": "out.pdf",
                "pages": [2, 1],
                "paper_format": "a5",
            },
        ),
    ],
)
def test_init_parser_pdf_accepts_positional_inputs_and_options(
    arguments, expected
):
    parser = argparse.ArgumentParser()
    photo_cli.init_parser_pdf(parser)

    namespace = parser.parse_args(arguments)

    for name, value in expected.items():
        assert getattr(namespace, name) == value
    assert not hasattr(namespace, "path")
    assert callable(namespace.func)


@pytest.mark.parametrize(
    "command",
    [
        "merge",
        "rotate",
        "delete",
        "split",
        "clean",
        "extract",
        "scale",
    ],
)
def test_init_parser_pdf_requires_input(command):
    parser = argparse.ArgumentParser()
    photo_cli.init_parser_pdf(parser)

    with pytest.raises(SystemExit):
        parser.parse_args([command])


@pytest.mark.parametrize("dpi", [72, 96])
def test_init_parser_pdf_accepts_low_compress_dpi(dpi):
    parser = argparse.ArgumentParser()
    photo_cli.init_parser_pdf(parser)

    namespace = parser.parse_args(
        ["compress", "scan.pdf", "--dpi", str(dpi)]
    )

    assert namespace.dpi == dpi


def test_init_parser_pdf_compress_defaults():
    parser = argparse.ArgumentParser()
    photo_cli.init_parser_pdf(parser)

    namespace = parser.parse_args(["compress", "scan.pdf"])

    assert namespace.dpi == 300
    assert namespace.quality == 80
    assert not hasattr(namespace, "rebuild")


def test_init_parser_pdf_rejects_removed_rebuild_flag():
    parser = argparse.ArgumentParser()
    photo_cli.init_parser_pdf(parser)

    with pytest.raises(SystemExit):
        parser.parse_args(["compress", "scan.pdf", "--rebuild"])


@pytest.mark.parametrize(
    ("command", "arguments"),
    [
        ("merge", ["first.pdf", "second.pdf"]),
        ("rotate", ["scan.pdf"]),
        ("delete", ["scan.pdf", "-p", "1"]),
        ("split", ["scan.pdf", "-p", "1"]),
        ("clean", ["scan.pdf"]),
        ("compress", ["scan.pdf"]),
        ("extract", ["scan.pdf"]),
        ("scale", ["scan.pdf"]),
    ],
)
def test_init_parser_pdf_accepts_rewrite_flag(command, arguments):
    parser = argparse.ArgumentParser()
    photo_cli.init_parser_pdf(parser)

    namespace = parser.parse_args([command, *arguments, "--rewrite"])

    assert namespace.rewrite is True


def test_init_parser_pdf_info_rejects_rewrite_flag():
    parser = argparse.ArgumentParser()
    photo_cli.init_parser_pdf(parser)

    with pytest.raises(SystemExit):
        parser.parse_args(["info", "scan.pdf", "--rewrite"])


@pytest.mark.parametrize("input_option", ["-i", "--inf"])
def test_init_parser_pdf_rejects_removed_input_options(input_option):
    parser = argparse.ArgumentParser()
    photo_cli.init_parser_pdf(parser)

    with pytest.raises(SystemExit):
        parser.parse_args(["info", input_option, "a.pdf"])


def test_init_parser_pdf_rejects_removed_root_option():
    parser = argparse.ArgumentParser()
    photo_cli.init_parser_pdf(parser)

    with pytest.raises(SystemExit):
        parser.parse_args(["info", "a.pdf", "--root", "/documents"])


@pytest.mark.parametrize("command", ["merge", "rotate", "delete"])
def test_init_parser_pdf_preserves_legacy_alias_arguments(command):
    parser = argparse.ArgumentParser()
    photo_cli.init_parser_pdf(
        parser,
        prefix="pdf-",
        commands=(command,),
        legacy=True,
    )
    input_files = ["a.pdf", "b.pdf"] if command == "merge" else ["a.pdf"]

    namespace = parser.parse_args(
        [f"pdf-{command}", "/documents", "-i", *input_files, "-W"]
    )

    assert namespace.path == "/documents"
    expected_input = input_files if command == "merge" else "a.pdf"
    assert namespace.inf == expected_input
    assert namespace.rewrite is True


@pytest.mark.parametrize("command", ["info", "merge"])
def test_init_parser_pdf_help_documents_positional_input(
    command, capsys
):
    parser = argparse.ArgumentParser()
    photo_cli.init_parser_pdf(parser)

    with pytest.raises(SystemExit) as exc_info:
        parser.parse_args([command, "--help"])

    assert exc_info.value.code == 0
    help_text = capsys.readouterr().out
    assert "INPUT" in help_text
    assert "--inf" not in help_text
    assert "--root" not in help_text


@pytest.mark.parametrize(
    ("command", "arguments", "expected_input"),
    [
        ("merge", ["first.pdf", "second.pdf"], ["first.pdf", "second.pdf"]),
        ("rotate", ["scan.pdf"], "scan.pdf"),
        ("delete", ["scan.pdf", "-p", "1"], "scan.pdf"),
        ("split", ["scan.pdf", "-p", "1"], "scan.pdf"),
        ("clean", ["scan.pdf"], "scan.pdf"),
        ("compress", ["scan.pdf"], ["scan.pdf"]),
        ("extract", ["scan.pdf"], "scan.pdf"),
        ("scale", ["scan.pdf"], "scan.pdf"),
    ],
)
def test_init_parser_pdf_passes_direct_input_and_no_output(
    monkeypatch, command, arguments, expected_input
):
    calls = []
    monkeypatch.setattr(
        helpers,
        f"command_pdf_{command}",
        lambda **kwargs: calls.append(kwargs),
    )
    parser = argparse.ArgumentParser()
    photo_cli.init_parser_pdf(parser)

    namespace = parser.parse_args([command, *arguments])
    namespace.func(namespace)

    assert calls[0]["root"] is None
    assert calls[0]["inf"] == expected_input
    assert calls[0]["out"] is None
    assert calls[0]["rewrite"] is False


def test_command_pdf_merge_preserves_direct_paths_and_omitted_output(
    monkeypatch,
):
    calls = []
    monkeypatch.setattr(
        pdf,
        "merge_files",
        lambda input_files, output_path, **kwargs: calls.append(
            (input_files, output_path, kwargs)
        )
        or True,
    )

    helpers.command_pdf_merge(
        None,
        None,
        ["body.pdf", "/documents/appendix.pdf"],
        verbose=True,
    )

    assert calls == [
        (
            ["body.pdf", "/documents/appendix.pdf"],
            None,
            {"rewrite": False, "rename_processed": False, "verbose": True},
        )
    ]


def test_command_pdf_clean_preserves_direct_paths_and_omitted_output(
    monkeypatch,
):
    calls = []
    monkeypatch.setattr(
        pdf,
        "clean_file",
        lambda input_file, output_path, **kwargs: calls.append(
            (input_file, output_path, kwargs)
        )
        or True,
    )

    helpers.command_pdf_clean(
        None,
        None,
        "scan.pdf",
        verbose=True,
        rewrite=True,
    )

    assert calls == [
        (
            "scan.pdf",
            None,
            {"rewrite": True, "rename_processed": False, "verbose": True},
        )
    ]


def test_inspect_pages_classifies_text_vector_empty_and_mixed(fake_fitz):
    fake_fitz["/a.pdf"] = FakeDoc(
        page_count=4,
        pages=[
            FakePage(text="hello"),
            FakePage(drawings=[object()]),
            FakePage(),
            FakePage(
                text="caption",
                images=[(41,)],
                image_rects={41: [FakeRect(100, 100)]},
            ),
        ],
        extracted_images={
            41: {"width": 400, "height": 400},
        },
    )

    rows = pdf.inspect_pages("/a.pdf")

    assert [row["type"] for row in rows] == [
        "text",
        "vector",
        "empty",
        "mixed",
    ]
    assert [row["layer_count"] for row in rows] == [1, 1, 0, 2]
    assert [row["resolution"] for row in rows[:3]] == ["-", "-", "-"]
    assert [row["image_size_px"] for row in rows[:3]] == ["-", "-", "-"]
    assert [row["quality"] for row in rows[:3]] == ["-", "-", "-"]
    assert [row["total_pages"] for row in rows] == [4, 4, 4, 4]


def test_inspect_pages_keeps_source_total_for_selected_pages(fake_fitz):
    fake_fitz["/selected.pdf"] = FakeDoc(
        page_count=12,
        pages=[FakePage() for _ in range(12)],
    )

    rows = pdf.inspect_pages("/selected.pdf", pages=[3])

    assert [(row["page"], row["total_pages"]) for row in rows] == [(3, 12)]


def test_inspect_pages_classifies_raster_and_formats_metadata(fake_fitz):
    page_rect = FakeRect(595, 842)
    fake_fitz["/scan.pdf"] = FakeDoc(
        page_count=1,
        pages=[
            FakePage(
                images=[(11,)],
                image_rects={11: [page_rect]},
                rect=page_rect,
            )
        ],
        extracted_images={
            11: {"width": 2480, "height": 3508},
        },
    )

    rows = pdf.inspect_pages("/scan.pdf")

    assert rows == [
        {
            "page": 1,
            "total_pages": 1,
            "type": "raster",
            "resolution": "300 dpi",
            "image_size_px": "2480x3508 px",
            "quality": "-",
            "orientation": "portrait",
            "page_size": "a4",
            "text": "-",
            "layer_count": 1,
        }
    ]


def test_inspect_pages_classifies_single_partial_image_as_raster(fake_fitz):
    fake_fitz["/scan.pdf"] = FakeDoc(
        page_count=1,
        pages=[
            FakePage(
                images=[(11,)],
                image_rects={11: [FakeRect(100, 100, x0=20, y0=20)]},
            )
        ],
        extracted_images={11: {"width": 400, "height": 400}},
    )

    assert pdf.inspect_pages("/scan.pdf")[0]["type"] == "raster"


def test_inspect_pages_formats_different_dpi_per_axis(fake_fitz):
    page_rect = FakeRect(72, 72)
    fake_fitz["/scan.pdf"] = FakeDoc(
        page_count=1,
        pages=[
            FakePage(
                images=[(11,)], image_rects={11: [page_rect]}, rect=page_rect
            )
        ],
        extracted_images={11: {"width": 300, "height": 200}},
    )

    rows = pdf.inspect_pages("/scan.pdf")

    assert rows[0]["resolution"] == "300x200 dpi"


def test_inspect_pages_estimates_dominant_jpeg_quality(fake_fitz):
    jpeg = io.BytesIO()
    Image.new("RGB", (100, 100)).save(jpeg, format="JPEG", quality=85)
    fake_fitz["/scan.pdf"] = FakeDoc(
        pages=[
            FakePage(
                images=[(11,), (12,)],
                image_rects={
                    11: [FakeRect(72, 72)],
                    12: [FakeRect(144, 144)],
                },
            )
        ],
        extracted_images={
            11: {"width": 100, "height": 100, "ext": "png"},
            12: {
                "width": 200,
                "height": 200,
                "ext": "jpeg",
                "image": jpeg.getvalue(),
            },
        },
    )

    row = pdf.inspect_pages("/scan.pdf")[0]

    assert row["type"] == "multi-raster"
    assert row["resolution"] == "100 dpi"
    assert row["image_size_px"] == "200x200 px"
    assert row["quality"] == "85"


def test_inspect_pages_uses_dash_for_unavailable_or_invalid_quality(fake_fitz):
    png = io.BytesIO()
    Image.new("RGB", (10, 10)).save(png, format="PNG")
    fake_fitz["/scan.pdf"] = FakeDoc(
        page_count=3,
        pages=[
            FakePage(images=[(11,)], image_rects={11: [FakeRect(72, 72)]}),
            FakePage(images=[(12,)], image_rects={12: [FakeRect(72, 72)]}),
            FakePage(images=[(13,)], image_rects={13: [FakeRect(72, 72)]}),
        ],
        extracted_images={
            11: {
                "width": 10,
                "height": 10,
                "ext": "png",
                "image": png.getvalue(),
            },
            12: {"width": 10, "height": 10, "ext": "jpeg"},
            13: {"width": 10, "height": 10, "ext": "jpeg", "image": b"bad"},
        },
    )

    rows = pdf.inspect_pages("/scan.pdf")

    assert [row["quality"] for row in rows] == ["-", "-", "-"]
    assert [row["resolution"] for row in rows] == [
        "10 dpi",
        "10 dpi",
        "10 dpi",
    ]


def test_inspect_pages_uses_visible_bbox_and_reused_xref_for_multi_raster(
    fake_fitz,
):
    fake_fitz["/multi.pdf"] = FakeDoc(
        page_count=1,
        pages=[
            FakePage(
                images=[(11,)],
                image_rects={
                    11: [FakeRect(100, 100), FakeRect(360, 360)],
                },
            )
        ],
        extracted_images={
            11: {"width": 1500, "height": 1500},
        },
    )

    rows = pdf.inspect_pages("/multi.pdf")

    assert rows == [
        {
            "page": 1,
            "total_pages": 1,
            "type": "multi-raster",
            "resolution": "300 dpi",
            "image_size_px": "1500x1500 px",
            "quality": "-",
            "orientation": "portrait",
            "page_size": "a4",
            "text": "-",
            "layer_count": 2,
        }
    ]


@pytest.mark.parametrize(
    ("visible", "hidden", "opacity", "expected"),
    [
        ("caption", "", 1, "text"),
        ("", "searchable", 1, "hidden"),
        ("caption", "searchable", 1, "mixed"),
        ("", "", 1, "-"),
        ("   ", "", 1, "-"),
        ("searchable", "", 0, "hidden"),
    ],
)
def test_inspect_pages_reports_text_status(
    tmp_path, monkeypatch, visible, hidden, opacity, expected
):
    pymupdf = pytest.importorskip("pymupdf")
    path = tmp_path / "scan.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 2, 2), 0)
        pixmap.clear_with(255)
        page.insert_image(page.rect, pixmap=pixmap)
        if visible:
            page.insert_text((40, 40), visible, fill_opacity=opacity)
        if hidden:
            page.insert_text((40, 60), hidden, render_mode=3)
        doc.save(path)

    monkeypatch.setattr(pdf.os.path, "exists", lambda name: Path(name).exists())
    rows = pdf.inspect_pages(str(path))

    assert rows[0]["text"] == expected
    for table in (False, True):
        for compact in (False, True):
            report = pdf.format_page_info_report(
                rows, table=table, compact=compact
            )
            lines = report.splitlines()
            row = lines[-2] if table else lines[-1]
            cell = row.split("|")[-2].strip() if table else row.split()[-1]
            assert cell == expected
            if not compact:
                header = lines[1] if table else lines[0]
                assert "Text" in header


def test_command_pdf_info_prints_report(monkeypatch, capsys):
    monkeypatch.setattr(
        pdf,
        "inspect_pages",
        lambda *_args, **_kwargs: [
            {
                "page": 1,
                "type": "empty",
                "resolution": "-",
                "image_size_px": "-",
                "quality": "85",
                "orientation": "portrait",
                "page_size": "210x297 mm",
            }
        ],
    )

    monkeypatch.setattr(helpers.os, "getcwd", lambda: "/root")

    helpers.command_pdf_info("/root", "a.pdf")

    output = capsys.readouterr().out
    assert output.startswith("a.pdf\n")
    assert "Page" in output
    assert "ImageSizePx" in output
    assert "Quality" in output
    assert "85" in output
    assert "empty" in output
    assert "210x297 mm" in output
    assert "XResolution" not in output
    assert "YResolution" not in output


@pytest.mark.parametrize(
    ("width_mm", "height_mm", "expected"),
    [
        (297, 420, "a3"),
        (420, 297, "a3"),
        (210, 297, "a4"),
        (297, 210, "a4"),
        (148, 210, "a5"),
        (210, 148, "a5"),
        (105, 148, "a6"),
        (148, 105, "a6"),
        (212, 297, "212x297 mm"),
    ],
)
def test_format_page_size_recognizes_iso_sizes_in_both_orientations(
    width_mm, height_mm, expected
):
    rect = FakeRect(width_mm * 72.0 / 25.4, height_mm * 72.0 / 25.4)

    assert pdf._format_page_size(rect) == expected  # pylint: disable=W0212
    if expected.startswith("a"):
        assert pdf._format_page_size(rect, pt=True) == expected  # pylint: disable=W0212


def test_format_page_info_report_supports_points_and_ascii_table():
    rows = [
        {
            "page": 2,
            "type": "raster",
            "resolution": "300x200 dpi",
            "image_size_px": "100x200 px",
            "quality": "85",
            "orientation": "portrait",
            "page_size": "612x792 pt",
        }
    ]

    report = pdf.format_page_info_report(rows, table=True)

    assert report.splitlines()[0].startswith("+")
    assert "| Page" in report
    assert "300x200 dpi" in report
    assert "85" in report
    assert "XResolution" not in report
    assert report.splitlines()[-1] == report.splitlines()[0]


def test_format_page_info_report_compact_omits_headers_and_formats_pages():
    rows = [
        {
            "page": 3,
            "total_pages": 12,
            "type": "raster",
            "resolution": "300 dpi",
            "image_size_px": "100x200 px",
            "quality": "85",
            "orientation": "portrait",
            "page_size": "a4",
        }
    ]

    report = pdf.format_page_info_report(rows, compact=True)

    assert report.startswith("03/12  raster")
    assert "85" in report
    assert "Page" not in report
    assert "\n" not in report


def test_format_page_info_report_compact_table_keeps_border_without_header():
    rows = [
        {
            "page": 3,
            "total_pages": 120,
            "type": "raster",
            "resolution": "300 dpi",
            "image_size_px": "100x200 px",
            "quality": "85",
            "orientation": "portrait",
            "page_size": "a4",
        }
    ]

    report = pdf.format_page_info_report(rows, table=True, compact=True)

    lines = report.splitlines()
    assert lines[0].startswith("+")
    assert lines[1].startswith("| 003/120")
    assert "Page" not in report
    assert len(lines) == 3
    assert lines[-1] == lines[0]


def test_init_parser_pdf_info_passes_display_options(monkeypatch):
    calls = []
    monkeypatch.setattr(
        helpers, "command_pdf_info", lambda **kwargs: calls.append(kwargs)
    )
    parser = argparse.ArgumentParser()
    photo_cli.init_parser_pdf(parser)

    namespace = parser.parse_args(
        ["info", "scan.pdf", "--pt", "-t", "--compact"]
    )
    namespace.func(namespace)

    assert calls == [
        {
            "root": None,
            "inf": ["scan.pdf"],
            "pages": None,
            "verbose": False,
            "pt": True,
            "table": True,
            "compact": True,
        }
    ]


def test_init_parser_pdf_info_passes_all_inputs_and_pages(monkeypatch):
    calls = []
    monkeypatch.setattr(
        helpers, "command_pdf_info", lambda **kwargs: calls.append(kwargs)
    )
    parser = argparse.ArgumentParser()
    photo_cli.init_parser_pdf(parser)

    namespace = parser.parse_args(
        [
            "info",
            "first.pdf",
            "nested/second.pdf",
            "-p",
            "1",
            "3",
            "--pt",
            "-t",
            "--compact",
        ]
    )
    namespace.func(namespace)

    assert calls == [
        {
            "root": None,
            "inf": ["first.pdf", "nested/second.pdf"],
            "pages": [1, 3],
            "verbose": False,
            "pt": True,
            "table": True,
            "compact": True,
        }
    ]


def test_init_parser_pdf_info_accepts_no_input_files(monkeypatch):
    calls = []
    monkeypatch.setattr(
        helpers, "command_pdf_info", lambda **kwargs: calls.append(kwargs)
    )
    parser = argparse.ArgumentParser()
    photo_cli.init_parser_pdf(parser)

    namespace = parser.parse_args(["info"])
    namespace.func(namespace)

    assert calls == [
        {
            "root": None,
            "inf": [],
            "pages": None,
            "verbose": False,
            "pt": False,
            "table": False,
            "compact": False,
        }
    ]


def test_command_pdf_info_expands_empty_input_to_current_directory(
    monkeypatch,
):
    inspected = []
    monkeypatch.setattr(
        helpers.glob, "glob", lambda _pattern: ["b.pdf", "a.pdf"]
    )
    monkeypatch.setattr(
        pdf,
        "inspect_pages",
        lambda path, **_kwargs: inspected.append(path) or None,
    )

    helpers.command_pdf_info(None, [])

    assert inspected == ["a.pdf", "b.pdf"]


def test_command_pdf_info_prints_named_reports_in_order(monkeypatch, capsys):
    calls = []

    def inspect_pages(input_path, **kwargs):
        calls.append((input_path, kwargs))
        if input_path.endswith("broken.pdf"):
            return None
        return [
            {
                "page": 1,
                "type": "empty",
                "resolution": "-",
                "image_size_px": "-",
                "quality": "-",
                "orientation": "portrait",
                "page_size": "a4",
            }
        ]

    monkeypatch.setattr(pdf, "inspect_pages", inspect_pages)
    monkeypatch.setattr(helpers.os, "getcwd", lambda: "/work")

    helpers.command_pdf_info(
        None,
        ["first.pdf", "/elsewhere/broken.pdf", "/work/nested/second.pdf"],
        pages=[1, 3],
        verbose=True,
        pt=True,
        table=True,
    )

    assert calls == [
        ("first.pdf", {"pages": [1, 3], "verbose": True, "pt": True}),
        (
            "/elsewhere/broken.pdf",
            {"pages": [1, 3], "verbose": True, "pt": True},
        ),
        (
            "/work/nested/second.pdf",
            {"pages": [1, 3], "verbose": True, "pt": True},
        ),
    ]
    output = capsys.readouterr().out
    assert output.startswith("first.pdf\n+")
    assert "../elsewhere/broken.pdf" not in output
    assert "\n\nnested/second.pdf\n+" in output
    assert not output.endswith("\n\n")


def test_command_pdf_info_compact_prints_reports_without_paths_or_blank_lines(
    monkeypatch, capsys
):
    def inspect_pages(input_path, **_kwargs):
        if input_path.endswith("broken.pdf"):
            return None
        return [
            {
                "page": 3,
                "total_pages": 12,
                "type": "empty",
                "resolution": "-",
                "image_size_px": "-",
                "quality": "-",
                "orientation": "portrait",
                "page_size": "a4",
            }
        ]

    monkeypatch.setattr(pdf, "inspect_pages", inspect_pages)

    helpers.command_pdf_info(
        None,
        ["first.pdf", "broken.pdf", "second.pdf"],
        compact=True,
    )

    assert capsys.readouterr().out == (
        "03/12  empty  -  -  -  portrait  a4  -\n"
        "03/12  empty  -  -  -  portrait  a4  -\n"
    )


def test_command_pdf_info_compact_uses_one_page_width_for_all_files(
    monkeypatch, capsys
):
    def inspect_pages(input_path, **_kwargs):
        total_pages = 3 if input_path == "short.pdf" else 120
        return [
            {
                "page": 3,
                "total_pages": total_pages,
                "type": "empty",
                "resolution": "-",
                "image_size_px": "-",
                "quality": "-",
                "orientation": "portrait",
                "page_size": "a4",
            }
        ]

    monkeypatch.setattr(pdf, "inspect_pages", inspect_pages)

    helpers.command_pdf_info(
        None, ["short.pdf", "long.pdf"], compact=True
    )

    assert capsys.readouterr().out == (
        "003/003  empty  -  -  -  portrait  a4  -\n"
        "003/120  empty  -  -  -  portrait  a4  -\n"
    )


def test_command_pdf_info_compact_table_shares_border_between_files(
    monkeypatch, capsys
):
    rows = [
        {
            "page": 1,
            "total_pages": 1,
            "type": "empty",
            "resolution": "-",
            "image_size_px": "-",
            "quality": "-",
            "orientation": "portrait",
            "page_size": "a4",
        }
    ]
    monkeypatch.setattr(pdf, "inspect_pages", lambda *_args, **_kwargs: rows)

    helpers.command_pdf_info(
        None, ["first.pdf", "second.pdf"], compact=True, table=True
    )

    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("+")
    assert lines[2] == lines[0]
    assert lines[-1] == lines[0]
    assert len(lines) == 5


@pytest.mark.parametrize(
    ("out", "expected_output"),
    [
        ("formed.pdf", "/root/formed.pdf"),
        (None, "/root/scan_formed.pdf"),
    ],
)
def test_command_pdf_form_reports_actual_output_after_success(
    monkeypatch, out, expected_output
):
    monkeypatch.setattr(pdf, "form_files", lambda *_args, **_kwargs: True)
    calls = []
    monkeypatch.setattr(
        helpers, "command_pdf_info", lambda root, inf, **kwargs: calls.append(
            (root, inf, kwargs)
        )
    )

    helpers.command_pdf_form("/root", out, ["scan.pdf"], paper_format="a4")

    assert calls == [
        (None, expected_output, {"verbose": False, "show_paths": False})
    ]


def test_command_pdf_form_does_not_report_failed_output(monkeypatch):
    monkeypatch.setattr(pdf, "form_files", lambda *_args, **_kwargs: False)
    calls = []
    monkeypatch.setattr(
        helpers, "command_pdf_info", lambda *_args, **_kwargs: calls.append(1)
    )

    helpers.command_pdf_form(
        "/root", "formed.pdf", ["scan.pdf"], paper_format="a4"
    )

    assert calls == []


def test_command_pdf_form_forwards_quality(monkeypatch):
    calls = []
    monkeypatch.setattr(
        pdf,
        "form_files",
        lambda *args, **kwargs: calls.append((args, kwargs)) or False,
    )

    helpers.command_pdf_form(
        "/root", "formed.pdf", ["scan.pdf"], paper_format="a4", quality=37
    )

    assert calls[0][1]["quality"] == 37


def test_command_pdf_form_forwards_debug_fill(monkeypatch):
    calls = []
    monkeypatch.setattr(
        pdf,
        "form_files",
        lambda *args, **kwargs: calls.append((args, kwargs)) or False,
    )

    helpers.command_pdf_form(
        "/root", "formed.pdf", ["scan.pdf"], paper_format="a4",
        debug_fill=True,
    )

    assert calls[0][1]["debug_fill"] is True


def test_command_pdf_form_forwards_crop(monkeypatch):
    calls = []
    monkeypatch.setattr(
        pdf,
        "form_files",
        lambda *args, **kwargs: calls.append((args, kwargs)) or False,
    )

    helpers.command_pdf_form(
        "/root", "formed.pdf", ["scan.pdf"], paper_format="a4",
        crop=["5%", "20px", "5%", "20px"],
    )

    assert calls[0][1]["crop"] == ["5%", "20px", "5%", "20px"]


def test_command_pdf_form_forwards_forced_orientation(monkeypatch):
    calls = []
    monkeypatch.setattr(
        pdf,
        "form_files",
        lambda *args, **kwargs: calls.append((args, kwargs)) or False,
    )

    helpers.command_pdf_form(
        "/root", "formed.pdf", ["scan.pdf"], paper_format="a4",
        force_orientation="landscape",
    )

    assert calls[0][1]["force_orientation"] == "landscape"


def test_command_pdf_form_forwards_rename_processed(monkeypatch):
    calls = []
    monkeypatch.setattr(
        pdf,
        "form_files",
        lambda *args, **kwargs: calls.append((args, kwargs)) or False,
    )

    helpers.command_pdf_form(
        "/root", "formed.pdf", ["scan.pdf"], paper_format="a4",
        rename_processed=True,
    )

    assert calls[0][1]["rename_processed"] is True


def test_scale_file_uses_default_output_name_and_a4_portrait(fake_fitz):
    fake_fitz["/a.pdf"] = FakeDoc(
        page_count=1,
        pages=[FakePage(rect=FakeRect(200, 400))],
    )

    status = pdf.scale_file("/a.pdf", None, paper_format="a4")

    assert status is True
    created = fake_fitz["__created__"][0]
    assert created.saved == [
        (
            "/a_scaled_a4.pdf",
            {"garbage": 3, "deflate": True, "clean": True},
        )
    ]
    assert len(created.new_pages) == 1
    new_page = created.new_pages[0]
    assert round(new_page.width, 3) == round(210.0 * 72.0 / 25.4, 3)
    assert round(new_page.height, 3) == round(297.0 * 72.0 / 25.4, 3)
    shown_rect, shown_doc, shown_idx, keep_proportion = new_page.shown[0]
    assert shown_doc is fake_fitz["/a.pdf"]
    assert shown_idx == 0
    assert keep_proportion is True
    a4_width = 210.0 * 72.0 / 25.4
    a4_height = 297.0 * 72.0 / 25.4
    scale = min(a4_width / 200.0, a4_height / 400.0)
    fitted_width = 200.0 * scale
    assert shown_rect == pytest.approx(
        (
            (a4_width - fitted_width) / 2.0,
            0.0,
            (a4_width + fitted_width) / 2.0,
            a4_height,
        )
    )


def test_scale_file_supports_a5_landscape(fake_fitz):
    fake_fitz["/landscape.pdf"] = FakeDoc(
        page_count=1,
        pages=[FakePage(rect=FakeRect(400, 200))],
    )

    status = pdf.scale_file("/landscape.pdf", "/out.pdf", paper_format="a5")

    assert status is True
    created = fake_fitz["__created__"][0]
    assert created.saved == [
        ("/out.pdf", {"garbage": 3, "deflate": True, "clean": True})
    ]
    new_page = created.new_pages[0]
    assert round(new_page.width, 3) == round(210.0 * 72.0 / 25.4, 3)
    assert round(new_page.height, 3) == round(148.0 * 72.0 / 25.4, 3)
    shown_rect = new_page.shown[0][0]
    a5_width = 210.0 * 72.0 / 25.4
    a5_height = 148.0 * 72.0 / 25.4
    scale = min(a5_width / 400.0, a5_height / 200.0)
    fitted_height = 200.0 * scale
    assert shown_rect == pytest.approx(
        (
            0.0,
            (a5_height - fitted_height) / 2.0,
            a5_width,
            (a5_height + fitted_height) / 2.0,
        )
    )


def test_scale_file_respects_page_selection_order(fake_fitz):
    fake_fitz["/a.pdf"] = FakeDoc(
        page_count=3,
        pages=[
            FakePage(rect=FakeRect(200, 400)),
            FakePage(rect=FakeRect(400, 200)),
            FakePage(rect=FakeRect(300, 300)),
        ],
    )

    status = pdf.scale_file("/a.pdf", "/out.pdf", pages=[2, 1])

    assert status is True
    created = fake_fitz["__created__"][0]
    assert [page.shown[0][2] for page in created.new_pages] == [1, 0]


def test_command_pdf_scale_passes_paths_and_format(monkeypatch):
    calls = []
    monkeypatch.setattr(
        pdf,
        "scale_file",
        lambda input_file, output_path, **kwargs: calls.append(
            (input_file, output_path, kwargs)
        )
        or True,
    )

    helpers.command_pdf_scale(
        "/root",
        "out.pdf",
        "a.pdf",
        pages=[2, 1],
        paper_format="a5",
        verbose=True,
    )

    assert calls == [
        (
            "/root/a.pdf",
            "/root/out.pdf",
            {
                "pages": [2, 1],
                "paper_format": "a5",
                "rewrite": False,
                "rename_processed": False,
                "verbose": True,
            },
        )
    ]


def test_compress_file_rebuild_renders_pages_and_inserts_full_page_images(
    fake_fitz,
):
    png_bytes = make_png_bytes()
    fake_fitz["/a.pdf"] = FakeDoc(
        page_count=2,
        pages=[
            FakePage(rect=FakeRect(595, 842), rendered_bytes=png_bytes),
            FakePage(rect=FakeRect(400, 200), rendered_bytes=png_bytes),
        ],
    )

    status = pdf.compress_file(
        "/a.pdf",
        "/out.pdf",
        200,
        rebuild=True,
    )

    assert status is True
    assert fake_fitz["/a.pdf"].rewritten == []
    assert fake_fitz["/a.pdf"].pages[0].pixmap_calls == [{"dpi": 200}]
    assert fake_fitz["/a.pdf"].pages[1].pixmap_calls == [{"dpi": 200}]
    created = fake_fitz["__created__"][0]
    assert created.saved == [
        ("/out.pdf", {"garbage": 3, "deflate": True, "clean": True})
    ]
    assert [
        (page.width, page.height) for page in created.new_pages
    ] == [(595, 842), (400, 200)]
    assert created.new_pages[0].inserted[0][0] == (0.0, 0.0, 595.0, 842.0)
    assert created.new_pages[1].inserted[0][0] == (0.0, 0.0, 400.0, 200.0)
    assert created.new_pages[0].inserted[0][2] is False
    assert created.new_pages[1].inserted[0][2] is False
    assert created.new_pages[0].inserted[0][1]
    assert created.new_pages[1].inserted[0][1]


def test_compress_file_rebuild_uses_default_output_name(fake_fitz):
    fake_fitz["/a.pdf"] = FakeDoc(
        page_count=1,
        pages=[
            FakePage(
                rect=FakeRect(595, 842),
                rendered_bytes=make_png_bytes(),
            )
        ],
    )

    status = pdf.compress_file("/a.pdf", None, 200, rebuild=True)

    assert status is True
    created = fake_fitz["__created__"][0]
    assert created.saved == [
        (
            "/a_compressed_200dpi.pdf",
            {"garbage": 3, "deflate": True, "clean": True},
        )
    ]


def test_command_pdf_compress_rebuilds_by_default(monkeypatch):
    calls = []
    monkeypatch.setattr(
        pdf,
        "compress_file",
        lambda input_file, output_path, dpi, **kwargs: calls.append(
            (input_file, output_path, dpi, kwargs)
        )
        or True,
    )

    helpers.command_pdf_compress(
        "/root",
        "out.pdf",
        "a.pdf",
        200,
        55,
        grayscale=True,
        verbose=True,
    )

    assert calls == [
        (
            "/root/a.pdf",
            "/root/out.pdf",
            200,
            {
                "quality": 55,
                "grayscale": True,
                "rebuild": True,
                "keep_text": False,
                "rewrite": False,
                "verbose": True,
                "rename_processed": False,
                "separate_dir": False,
                "protected_inputs": ("/root/a.pdf",),
            },
        )
    ]


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ([], ["explicit.pdf"]),
        (["-r"], ["explicit.pdf", "scans/a.PDF", "scans/sub/b.pdf"]),
        (["explicit.pdf", "scans", "."], ["explicit.pdf", "scans/a.PDF"]),
        (["-r", "scans", "scans/a.PDF"], ["scans/a.PDF", "scans/sub/b.pdf"]),
    ],
)
def test_pdf_compress_cli_expands_directories_and_mirrors_paths(
    tmp_path, monkeypatch, arguments, expected
):
    monkeypatch.chdir(tmp_path)
    for name in (
        "scans/a.PDF", "scans/sub/b.pdf", "scans/ignore.txt",
        "davo_pdf_compress/old.pdf", "explicit.pdf", "notes.txt",
    ):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()

    calls = []
    monkeypatch.setattr(
        pdf, "compress_file",
        lambda source, target, **options: calls.append(
            (source, Path(target).relative_to(tmp_path).as_posix(), options)
        ) or True,
    )
    parser = argparse.ArgumentParser()
    photo_cli.init_parser_pdf(parser)
    args = parser.parse_args(["compress", "-D", "-W", *arguments])
    args.func(args)

    assert [str(Path(source)) for source, _, _ in calls] == expected
    for source, target, options in calls:
        assert target == f"davo_pdf_compress/{Path(source)}"
        assert options["rewrite"]
        assert options["separate_dir"]


def test_pdf_compress_cli_requires_explicit_input_for_out(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    Path("only.pdf").touch()
    parser = argparse.ArgumentParser()
    photo_cli.init_parser_pdf(parser)
    args = parser.parse_args(["compress", "-o", "out.pdf"])

    with pytest.raises(helpers.errors.UserError, match="-o requires"):
        args.func(args)
    assert not Path("out.pdf").exists()


@pytest.mark.parametrize(
    ("inputs", "separate_dir"),
    [(["a.pdf", "b.pdf"], False), (["."], False), (["a.pdf"], True)],
)
def test_pdf_compress_rejects_ambiguous_output(inputs, separate_dir):
    with pytest.raises(helpers.errors.UserError, match="-o requires"):
        helpers.command_pdf_compress(
            None, "out.pdf", inputs, 300, 80, separate_dir=separate_dir
        )


def test_pdf_compress_protects_other_batch_inputs(fake_fitz, monkeypatch):
    source = "/a.pdf"
    target = "/a_compressed_300dpi.pdf"
    monkeypatch.setattr(pdf.os.path, "exists", lambda path: path in {source, target})
    assert not pdf.compress_file(
        source, None, 300, rewrite=True, protected_inputs=[target]
    )
    assert not fake_fitz["__created__"]


def test_pdf_compress_separate_dir_rewrite_and_partial_success(
    tmp_path, monkeypatch
):
    pymupdf = pytest.importorskip("pymupdf")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(pdf.os.path, "exists", lambda path: Path(path).exists())
    with pymupdf.open() as doc:
        doc.new_page().insert_text((40, 40), "sample")
        doc.save("a.pdf")
    output = tmp_path / "davo_pdf_compress" / "a.pdf"
    helpers.command_pdf_compress(None, None, "a.pdf", 72, 80, separate_dir=True)
    assert output.is_file()

    output.write_bytes(b"existing")
    helpers.command_pdf_compress(None, None, "a.pdf", 72, 80, separate_dir=True)
    assert output.read_bytes() == b"existing"

    Path("bad.pdf").write_bytes(b"invalid PDF")
    helpers.command_pdf_compress(
        None, None, ["bad.pdf", "a.pdf"], 72, 80,
        separate_dir=True, rewrite=True, rename_processed=True,
    )
    assert output.read_bytes().startswith(b"%PDF")
    assert Path("a_processed.pdf").exists()
    assert Path("bad.pdf").exists()


@pytest.mark.parametrize(
    ("rotation", "covered", "visible", "image_count"),
    [(0, False, False, 1), (90, False, True, 1), (0, True, True, 2)],
)
@pytest.mark.parametrize("keep_text_flag", ["-k", "--keep-text"])
def test_pdf_compress_keeps_searchable_text(
    tmp_path, monkeypatch, rotation, covered, visible, image_count, keep_text_flag
):
    pymupdf = pytest.importorskip("pymupdf")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(pdf.os.path, "exists", lambda name: Path(name).exists())
    with pymupdf.open() as doc:
        page = doc.new_page(width=200, height=300)
        page.insert_image(
            (0, 0, 100, 300), stream=make_png_bytes(), keep_proportion=False
        )
        if visible and covered:
            page.insert_text((105, 40), "Caption")
        page.insert_image(
            (100, 0, 200, 300), stream=make_png_bytes(), keep_proportion=False
        )
        if visible and not covered:
            page.insert_text((105, 40), "Caption")
        page.insert_text((20, 70), "Searchable", render_mode=3)
        page.set_cropbox((5, 5, 195, 295))
        page.set_rotation(rotation)
        doc.new_page().insert_text((40, 40), "Text only")
        doc.save("scan.pdf")

    parser = argparse.ArgumentParser()
    photo_cli.init_parser_pdf(parser)
    args = parser.parse_args(
        ["compress", keep_text_flag, "-D", "--dpi", "72", "scan.pdf"]
    )
    args.func(args)

    path = "davo_pdf_compress/scan.pdf"
    with pymupdf.open(path) as doc:
        page = doc[0]
        assert len(page.get_image_info()) == image_count
        assert page.rotation == rotation
        assert page.cropbox == pymupdf.Rect(5, 5, 195, 295)
        assert len(page.search_for("Searchable")) == 1
        assert page.get_text().count("Caption") == int(visible)
        assert doc[1].get_text().strip() == "Text only"
        assert not doc[1].get_image_info()
    assert pdf.inspect_pages(path)[0]["text"] == (
        "mixed" if visible else "hidden"
    )


def test_pdf_info_reports_raster_ocr_and_layer_counts(tmp_path, monkeypatch):
    pymupdf = pytest.importorskip("pymupdf")
    monkeypatch.setattr(pdf.os.path, "exists", lambda name: Path(name).exists())
    path = tmp_path / "layers.pdf"
    image = make_png_bytes()
    with pymupdf.open() as doc:
        for variant in ("full", "small", "extra", "vector", "visible", "reuse"):
            page = doc.new_page(width=200, height=300)
            bounds = (0, 0, 50, 50) if variant == "small" else page.rect
            xref = page.insert_image(
                bounds, stream=image, keep_proportion=False
            )
            if variant in ("extra", "reuse"):
                page.insert_image((10, 10, 40, 40), xref=xref)
            if variant != "reuse":
                page.insert_text((20, 60), "Searchable", render_mode=3)
            if variant == "visible":
                page.insert_text((20, 80), "Caption")
            if variant == "vector":
                page.draw_rect((20, 20, 70, 70))
            page.set_cropbox((5, 5, 195, 295))
            page.set_rotation(90)
        doc.save(path)

    rows = pdf.inspect_pages(str(path))
    assert [(row["type"], row["layer_count"]) for row in rows] == [
        ("raster+ocr", 2),
        ("mixed", 2),
        ("mixed", 3),
        ("mixed", 3),
        ("mixed", 3),
        ("multi-raster", 2),
    ]
    assert rows[0]["text"] == "hidden"
    for table in (True, False):
        for compact in (True, False):
            report = pdf.format_page_info_report(
                rows, table=table, compact=compact
            )
            assert "raster+ocr (2)" in report
            assert "multi-raster (2)" in report


def test_pdf_compress_keep_text_subsets_embedded_font(tmp_path, monkeypatch):
    pymupdf = pytest.importorskip("pymupdf")
    monkeypatch.setattr(pdf.os.path, "exists", lambda name: Path(name).exists())
    source = tmp_path / "source.pdf"
    output = tmp_path / "output.pdf"
    font = pymupdf.Font("helv").buffer
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_image(page.rect, stream=make_png_bytes())
        page.insert_font(fontname="Embedded", fontbuffer=font)
        page.insert_text((40, 40), "Caption", fontname="Embedded")
        page.insert_text(
            (40, 60), "Searchable", fontname="Embedded", render_mode=3
        )
        expected_text = page.get_text()
        doc.save(source)

    assert pdf.compress_file(
        str(source), str(output), 72, rebuild=True, keep_text=True
    )

    with pymupdf.open(output) as doc:
        page = doc[0]
        font_xref = page.get_fonts()[0][0]
        assert len(doc.extract_font(font_xref)[-1]) < len(font)
        assert page.get_text() == expected_text
        assert {span["type"] for span in page.get_texttrace()} == {0, 3}
        assert len(page.get_image_info()) == 1
