from pathlib import Path

import pytest

from davo import cli
from davo.services.photo import clients


def run_compress(*arguments):
    args = cli.init_parser().parse_args(["vid", "compress", *arguments])
    args.func(args)


@pytest.fixture(name="ffmpeg")
def mock_ffmpeg(mocker):
    def encode(command, **_kwargs):
        source = Path(command[command.index("-i") + 1])
        Path(command[-1]).write_bytes(b"encoded " + source.read_bytes())

    return mocker.patch.object(
        clients.concur, "run_subproc", side_effect=encode
    )


@pytest.mark.parametrize(
    ("arguments", "outputs"),
    [
        ([], ["top_compressed.mov"]),
        (["-r"], ["clips/a_compressed.MKV", "top_compressed.mov"]),
        (["clips"], ["clips/a_compressed.MKV"]),
        (
            ["-D", "-r"],
            ["davo_vid_compress/clips/a.MKV", "davo_vid_compress/top.mov"],
        ),
    ],
)
def test_compress_selects_inputs(
    tmp_path, monkeypatch, ffmpeg, arguments, outputs
):
    monkeypatch.chdir(tmp_path)
    Path("clips").mkdir()
    for name in ("top.mov", "clips/a.MKV", "notes.txt"):
        Path(name).touch()

    run_compress(*arguments)

    paths = [
        Path(call.args[0][-1]).resolve() for call in ffmpeg.call_args_list
    ]
    assert paths == [tmp_path / name for name in outputs]
    assert all(path.is_file() for path in paths)


def test_separate_dir_dry_run(tmp_path, monkeypatch, ffmpeg, caplog):
    monkeypatch.chdir(tmp_path)
    Path("clips").mkdir()
    source = Path("clips/a.mov")
    source.touch()
    caplog.set_level("INFO")

    run_compress("-D", "--mp4", "-0", "-R", str(source))

    assert str(tmp_path / "davo_vid_compress/clips/a.mp4") in caplog.text
    ffmpeg.assert_not_called()
    assert list(source.parent.iterdir()) == [source]
    assert not Path("davo_vid_compress").exists()


def test_separate_dir_skips_output_tree_and_external_sources(
    tmp_path, monkeypatch, ffmpeg, caplog
):
    root = tmp_path / "work"
    root.mkdir()
    monkeypatch.chdir(root)
    old = Path("davo_vid_compress/clips/old.mp4")
    old.parent.mkdir(parents=True)
    old.touch()
    outside = tmp_path / "outside.mov"
    outside.touch()
    Path("outside-link.mov").symlink_to(outside)
    Path("output-link.mp4").symlink_to(old)
    Path("clips.mov").touch()

    run_compress("-D", "-r", str(outside), str(old), ".")

    ffmpeg.assert_called_once()
    assert Path("davo_vid_compress/clips.mov").is_file()
    assert "source outside cwd" in caplog.text
    assert str(outside) in caplog.text


def test_separate_dir_rewrite_skips_link_back_to_source(
    tmp_path, monkeypatch, ffmpeg
):
    monkeypatch.chdir(tmp_path)
    source = Path("a.mov")
    source.write_bytes(b"source")
    target = Path("davo_vid_compress/a.mov")
    target.parent.mkdir()
    target.symlink_to(source.resolve())

    run_compress("-D", "-W", "-R", str(source))

    ffmpeg.assert_not_called()
    assert source.read_bytes() == b"source"


def test_separate_dir_rewrites_existing_output_only_with_flag(
    tmp_path, monkeypatch, ffmpeg
):
    monkeypatch.chdir(tmp_path)
    source = Path("a.mov")
    source.write_bytes(b"source")
    target = Path("davo_vid_compress/a.mov")
    target.parent.mkdir()
    target.write_bytes(b"old")

    run_compress("-D", "-R", str(source))

    ffmpeg.assert_not_called()
    assert target.read_bytes() == b"old"
    assert source.exists()

    run_compress("-D", "-W", str(source))

    ffmpeg.assert_called_once()
    assert "-y" in ffmpeg.call_args.args[0]
    assert target.read_bytes() == b"encoded source"
    assert source.read_bytes() == b"source"


@pytest.mark.parametrize("flags", [[], ["-W"]])
def test_separate_dir_mp4_collision(
    tmp_path, monkeypatch, ffmpeg, caplog, flags
):
    monkeypatch.chdir(tmp_path)
    Path("clips").mkdir()
    first = Path("clips/a.mov")
    second = Path("clips/a.mkv")
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    target = Path("davo_vid_compress/clips/a.mp4")

    run_compress("-D", "--mp4", "-R", *flags, str(first), str(second))

    ffmpeg.assert_called_once()
    assert target.read_bytes() == b"encoded first"
    assert first.with_stem("a_processed").read_bytes() == b"first"
    assert not first.exists()
    assert second.read_bytes() == b"second"
    assert "output already selected" in caplog.text
    assert str(second) in caplog.text
