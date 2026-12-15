import os

import pytest
from PIL import Image, ImageFile

from davo import cli
from davo.services.photo import helpers, utils


def _truncated_panorama(path):
    Image.new("RGB", (7001, 3), "red").save(path)
    path.write_bytes(path.read_bytes()[:-2])


def _convert(path, **kwargs):
    helpers.command_convert(
        root=str(path),
        replace=kwargs.get("replace"),
        recursive=kwargs.get("recursive", False),
        thumbnail=kwargs.get("thumbnail"),
        skip_no_exif=False,
        drop_alpha=False,
        dry_run=kwargs.get("dry_run", False),
        rewrite=kwargs.get("rewrite", False),
        separate_dir=kwargs.get("separate_dir", False),
        verbose=kwargs.get("verbose", False),
    )


def test_image_convert_dry_run_accepts_truncated_jpeg(tmp_path, monkeypatch):
    source = tmp_path / "panorama.jpg"
    destination = tmp_path / "thumbnail.jpg"
    _truncated_panorama(source)
    source_data = source.read_bytes()
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", False)

    utils.image_convert(
        str(source), str(destination), thumbnail=1600, commit=False
    )

    assert source.read_bytes() == source_data
    assert not destination.exists()
    assert not ImageFile.LOAD_TRUNCATED_IMAGES


def test_image_convert_saves_thumbnail_from_truncated_jpeg(
    tmp_path, monkeypatch
):
    source = tmp_path / "panorama.jpg"
    destination = tmp_path / "thumbnail.jpg"
    _truncated_panorama(source)
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", False)

    utils.image_convert(
        str(source), str(destination), thumbnail=1600, commit=True
    )

    with Image.open(destination) as thumbnail:
        assert thumbnail.size == (1600, 1)
    assert not ImageFile.LOAD_TRUNCATED_IMAGES


def test_command_convert_writes_converted_copy_by_default(tmp_path):
    source = tmp_path / "photo.jpg"
    Image.new("RGB", (8, 8), "red").save(source)
    source_data = source.read_bytes()

    _convert(source)

    output = tmp_path / "photo_converted.jpg"
    assert output.read_bytes() == source_data
    assert source.read_bytes() == source_data


def test_command_convert_dry_run_does_not_write(tmp_path):
    source = tmp_path / "photo.jpg"
    Image.new("RGB", (8, 8), "red").save(source)

    _convert(source, dry_run=True)

    assert source.exists()
    assert not (tmp_path / "photo_converted.jpg").exists()


def test_command_convert_skips_existing_output_without_rewrite(tmp_path):
    source = tmp_path / "photo.jpg"
    Image.new("RGB", (8, 8), "red").save(source)
    output = tmp_path / "photo_converted.jpg"
    output.write_bytes(b"existing")

    _convert(source)

    assert output.read_bytes() == b"existing"


def test_command_convert_rewrite_replaces_default_output(tmp_path):
    source = tmp_path / "photo.jpg"
    Image.new("RGB", (8, 8), "blue").save(source)
    output = tmp_path / "photo_converted.jpg"
    output.write_bytes(b"existing")

    _convert(source, rewrite=True)

    assert output.read_bytes() == source.read_bytes()
    assert output.read_bytes() != b"existing"


def test_command_convert_never_rewrites_custom_pattern(tmp_path):
    source = tmp_path / "photo.jpg"
    Image.new("RGB", (8, 8), "green").save(source)
    output = tmp_path / "photo_copy.jpg"
    output.write_bytes(b"existing")

    _convert(source, replace="[source]_copy.[Ext]", rewrite=True)

    assert output.read_bytes() == b"existing"


def test_command_convert_logs_relative_destination(
    tmp_path, monkeypatch, caplog
):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "photo.jpg"
    Image.new("RGB", (8, 8), "red").save(source)
    caplog.set_level("INFO")

    _convert(source, dry_run=True)
    default_line = next(
        record.getMessage()
        for record in caplog.records
        if record.getMessage().startswith("photo.jpg")
    )
    assert default_line.split()[-1] == "photo_converted.jpg"
    assert str(tmp_path) not in default_line

    caplog.clear()
    _convert(source, dry_run=True, separate_dir=True)
    separate_line = next(
        record.getMessage()
        for record in caplog.records
        if record.getMessage().startswith("photo.jpg")
    )
    assert separate_line.split()[-1] == "davo_im_convert/photo.jpg"
    assert str(tmp_path) not in separate_line


def test_command_convert_separate_dir_writes_original_name(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "photo.jpg"
    Image.new("RGB", (8, 8), "red").save(source)
    source_data = source.read_bytes()

    _convert(source, separate_dir=True)

    output = tmp_path / "davo_im_convert" / "photo.jpg"
    assert output.read_bytes() == source_data
    assert not (tmp_path / "photo_converted.jpg").exists()
    assert source.read_bytes() == source_data


def test_command_convert_separate_dir_mirrors_relative_path(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "photos" / "a.jpg"
    source.parent.mkdir()
    Image.new("RGB", (8, 8), "red").save(source)

    _convert(source, separate_dir=True)

    output = tmp_path / "davo_im_convert" / "photos" / "a.jpg"
    assert output.exists()
    assert not (tmp_path / "photos" / "a_converted.jpg").exists()


def test_command_convert_separate_dir_dry_run_does_not_create_dir(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "photo.jpg"
    Image.new("RGB", (8, 8), "red").save(source)

    _convert(source, separate_dir=True, dry_run=True)

    assert not (tmp_path / "davo_im_convert").exists()
    assert not (tmp_path / "photo_converted.jpg").exists()


def test_command_convert_separate_dir_skips_existing_without_rewrite(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "photo.jpg"
    Image.new("RGB", (8, 8), "red").save(source)
    output = tmp_path / "davo_im_convert" / "photo.jpg"
    output.parent.mkdir()
    output.write_bytes(b"existing")

    _convert(source, separate_dir=True)

    assert output.read_bytes() == b"existing"


def test_command_convert_separate_dir_rewrite_replaces_output(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "photo.jpg"
    Image.new("RGB", (8, 8), "blue").save(source)
    output = tmp_path / "davo_im_convert" / "photo.jpg"
    output.parent.mkdir()
    output.write_bytes(b"existing")

    _convert(source, separate_dir=True, rewrite=True)

    assert output.read_bytes() == source.read_bytes()
    assert output.read_bytes() != b"existing"


def test_command_convert_separate_dir_skips_files_in_output_dir(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    output_dir = tmp_path / "davo_im_convert"
    output_dir.mkdir()
    inside = output_dir / "photo.jpg"
    Image.new("RGB", (8, 8), "red").save(inside)
    inside_data = inside.read_bytes()

    _convert(inside, separate_dir=True)
    _convert(output_dir, separate_dir=True, recursive=True)

    assert inside.read_bytes() == inside_data
    assert list(output_dir.iterdir()) == [inside]


def test_command_convert_logs_total_size_without_per_file(tmp_path, caplog):
    source = tmp_path / "photo.jpg"
    Image.new("RGB", (8, 8), "red").save(source)
    caplog.set_level("INFO")

    _convert(source)

    messages = [record.getMessage() for record in caplog.records]
    assert any(message.startswith("total:") for message in messages)
    name_lines = [
        message
        for message in messages
        if message.startswith("photo.jpg") and "photo_converted.jpg" in message
    ]
    assert name_lines
    assert not any("reduction)" in message for message in name_lines)


def test_command_convert_logs_per_file_size_when_verbose(tmp_path, caplog):
    source = tmp_path / "photo.jpg"
    Image.new("RGB", (8, 8), "red").save(source)
    caplog.set_level("INFO")

    _convert(source, verbose=True)

    messages = [record.getMessage() for record in caplog.records]
    name_lines = [
        message
        for message in messages
        if message.startswith("photo.jpg") and "photo_converted.jpg" in message
    ]
    assert len(name_lines) == 1
    assert name_lines[0].endswith("reduction)")
    assert "->" not in name_lines[0]
    assert not any(
        message.startswith("photo.jpg:") for message in messages
    )
    assert any(message.startswith("total:") for message in messages)


def test_command_convert_dry_run_does_not_log_sizes(tmp_path, caplog):
    source = tmp_path / "photo.jpg"
    Image.new("RGB", (8, 8), "red").save(source)
    caplog.set_level("INFO")

    _convert(source, dry_run=True, verbose=True)

    messages = [record.getMessage() for record in caplog.records]
    assert not any("reduction)" in message for message in messages)
    assert not any(message.startswith("total:") for message in messages)


def _run_convert(*arguments):
    args = cli.init_parser().parse_args(["im", "convert", *arguments])
    args.func(args)


def test_convert_cli_two_explicit_files(tmp_path, monkeypatch, caplog):
    monkeypatch.chdir(tmp_path)
    for name in ("a.jpg", "b.png", "other.jpg"):
        Image.new("RGB", (8, 8)).save(name)
    caplog.set_level("INFO")

    _run_convert("-f", "webp", "a.jpg", "b.png")

    assert sorted(p.name for p in tmp_path.glob("*.webp")) == [
        "a_converted.webp", "b_converted.webp"
    ]
    for path in tmp_path.glob("*.webp"):
        with Image.open(path) as result:
            assert result.format == "WEBP"
    assert caplog.messages.count("converted: 2") == 1
    assert sum(line.startswith("total:") for line in caplog.messages) == 1


@pytest.mark.parametrize("recursive", [False, True])
def test_convert_cli_defaults_to_cwd(tmp_path, monkeypatch, recursive):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sub").mkdir()
    for name in ("top.png", "sub/nested.png"):
        Image.new("RGB", (8, 8)).save(name)

    _run_convert(*(["-r"] if recursive else []))

    assert (tmp_path / "top_converted.png").is_file()
    assert (tmp_path / "sub/nested_converted.png").is_file() == recursive


def test_convert_cli_numbers_unique_mixed_inputs(
    tmp_path, monkeypatch, caplog
):
    monkeypatch.chdir(tmp_path)
    album = tmp_path / "album"
    album.mkdir()
    for name, width in [("z.png", 3), ("a.png", 1), ("b.png", 2)]:
        Image.new("RGB", (width, 8)).save(album / name)
    arguments = [
        "-D", "-R", "-P", "[CCC].webp", "-f", "webp",
        "album/z.png", "album", "./album/a.png",
    ]
    caplog.set_level("INFO")

    _run_convert("-0", *arguments)

    output = tmp_path / "davo_im_convert"
    assert not output.exists()
    assert not list(album.glob("*_processed.png"))
    expected = [("z", 3), ("a", 1), ("b", 2)]
    for index, (stem, _) in enumerate(expected, 1):
        target = f"davo_im_convert/album/{index:03}.webp"
        assert any(
            line.split() == [f"{stem}.png", target]
            for line in caplog.messages
        )

    _run_convert(*arguments)

    for index, (stem, width) in enumerate(expected, 1):
        with Image.open(output / "album" / f"{index:03}.webp") as result:
            assert result.size == (width, 8)
        assert (album / f"{stem}_processed.png").is_file()
        assert not (album / f"{stem}.png").exists()


def test_convert_cli_skipped_files_do_not_block_later_numbers(
    tmp_path, monkeypatch, caplog
):
    monkeypatch.chdir(tmp_path)
    for name in ("a.png", "c.png"):
        Image.new("RGB", (8, 8)).save(name)
    (tmp_path / "b.png").write_bytes(b"invalid image")
    first_output = tmp_path / "001.webp"
    first_output.write_bytes(b"existing")
    caplog.set_level("INFO")

    _run_convert("-R", "-f", "webp", "-P", "[CCC].webp",
                 "a.png", "b.png", "c.png")

    assert first_output.read_bytes() == b"existing"
    assert not (tmp_path / "002.webp").exists()
    with Image.open(tmp_path / "003.webp") as result:
        assert result.format == "WEBP"
    assert (tmp_path / "a.png").exists()
    assert (tmp_path / "b.png").exists()
    assert (tmp_path / "c_processed.png").exists()
    assert caplog.messages.count("converted: 1") == 1


def test_convert_cli_keeps_first_output_with_rewrite(
    tmp_path, monkeypatch, caplog
):
    monkeypatch.chdir(tmp_path)
    Image.new("RGB", (10, 8)).save("same.png")
    Image.new("RGB", (20, 8)).save("same.jpg")
    arguments = ["-W", "-R", "-f", "webp", "same.png", "same.jpg"]
    output = tmp_path / "same_converted.webp"

    _run_convert("-0", *arguments)
    assert not output.exists()
    assert "output already selected" in caplog.text
    caplog.clear()

    _run_convert(*arguments)
    with Image.open(output) as result:
        assert result.size == (10, 8)
    assert "output already selected" in caplog.text
    assert (tmp_path / "same_processed.png").is_file()
    assert (tmp_path / "same.jpg").is_file()


@pytest.mark.parametrize("hard_link", [False, True])
def test_convert_cli_rewrite_protects_batch_inputs(
    tmp_path, monkeypatch, hard_link
):
    monkeypatch.chdir(tmp_path)
    Image.new("RGB", (10, 8)).save("a.png")
    target = tmp_path / "a_converted.png"
    Image.new("RGB", (20, 8)).save(target)
    original = target.read_bytes()
    selected = target
    if hard_link:
        selected = tmp_path / "b.png"
        selected.hardlink_to(target)

    _run_convert("-W", "a.png", str(selected))

    assert target.read_bytes() == original
    assert selected.with_stem(f"{selected.stem}_converted").is_file()


@pytest.mark.parametrize(
    ("source_size", "option", "limit", "expected"),
    [
        ((101, 61), "--width", "50", (50, 30)),
        ((61, 101), "--height", "50", (30, 50)),
        ((61, 101), "--width", "100", (61, 101)),
        ((7001, 3), "--width", "100", (100, 1)),
    ],
)
def test_convert_cli_resize(tmp_path, source_size, option, limit, expected):
    source = tmp_path / "photo.png"
    Image.new("RGB", source_size).save(source)
    args = cli.init_parser().parse_args(
        ["im", "convert", option, limit, str(source)]
    )
    args.func(args)

    with Image.open(tmp_path / "photo_converted.png") as result:
        assert result.size == expected
        assert result.format == "PNG"


@pytest.mark.parametrize(
    ("options", "output"),
    [
        ([], "photos/photo_converted.webp"),
        (["-D"], "davo_im_convert/photos/photo.webp"),
        (["-P", "[source:name]_small.jpg"], "photos/photo_small.webp"),
    ],
)
def test_convert_cli_format(tmp_path, monkeypatch, options, output):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "photos" / "photo.png"
    source.parent.mkdir()
    Image.new("RGBA", (80, 60), (255, 0, 0, 128)).save(source)
    parser = cli.init_parser()
    arguments = [
        "im",
        "convert",
        "--format",
        ".WeBP",
        "--height",
        "30",
        "--quality",
        "65",
        *options,
        "photos/photo.png",
    ]
    destination = tmp_path / output
    args = parser.parse_args([*arguments, "--dry-run"])
    args.func(args)
    assert not destination.exists()
    assert not (tmp_path / "davo_im_convert").exists()

    args = parser.parse_args(arguments)
    args.func(args)
    with Image.open(destination) as result:
        assert result.format == "WEBP"
        assert result.size == (40, 30)
        assert result.getpixel((0, 0))[3] == 128


def test_convert_cli_quality_reencodes_same_format(tmp_path):
    source = tmp_path / "photo.jpg"
    reference = tmp_path / "reference.jpg"
    with Image.new("RGB", (32, 24), "red") as image:
        image.save(source, quality=95)
        image.save(reference, quality=0)
    source_data = source.read_bytes()
    destination = tmp_path / "photo_converted.jpg"
    parser = cli.init_parser()
    arguments = ["im", "convert", "-q", "0", str(source)]

    args = parser.parse_args([*arguments, "--dry-run"])
    args.func(args)
    assert not destination.exists()

    args = parser.parse_args(arguments)
    args.func(args)

    with Image.open(destination) as result, Image.open(reference) as expected:
        assert result.format == "JPEG"
        assert result.size == (32, 24)
        assert result.quantization == expected.quantization
    assert source.read_bytes() == source_data


@pytest.mark.parametrize(
    ("pattern", "can_rewrite"),
    [
        ([], True),
        (["-P", "[source:name]_converted.jpg"], False),
        (["-P", "[source]_converted.[Ext]"], False),
    ],
)
def test_convert_cli_format_collision(tmp_path, pattern, can_rewrite):
    source = tmp_path / "photo.png"
    Image.new("RGB", (8, 8)).save(source)
    destination = tmp_path / "photo_converted.webp"
    destination.write_bytes(b"existing")
    parser = cli.init_parser()
    arguments = ["im", "convert", "--format", "webp", *pattern, str(source)]

    args = parser.parse_args(arguments)
    args.func(args)
    assert destination.read_bytes() == b"existing"

    args = parser.parse_args([*arguments, "-W"])
    args.func(args)
    if can_rewrite:
        with Image.open(destination) as result:
            assert result.format == "WEBP"
    else:
        assert destination.read_bytes() == b"existing"


def test_convert_cli_jpeg_preserves_exif_and_mtime(tmp_path):
    source = tmp_path / "photo.png"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGBA", (80, 60), (255, 0, 0, 128)).save(source, exif=exif)
    mtime = 1_700_000_000
    os.utime(source, (mtime, mtime))
    args = cli.init_parser().parse_args(
        [
            "im",
            "convert",
            "--format",
            "jpeg",
            "--width",
            "40",
            "--drop-alpha",
            "--rename-processed",
            str(source),
        ]
    )
    args.func(args)

    destination = tmp_path / "photo_converted.jpeg"
    with Image.open(destination) as result:
        assert result.format == "JPEG"
        assert result.mode == "RGB"
        assert result.size == (40, 30)
        assert result.getexif()[274] == 6
    assert destination.stat().st_mtime == mtime
    assert not source.exists()
    assert (tmp_path / "photo_processed.png").exists()
