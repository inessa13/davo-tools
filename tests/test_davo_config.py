from types import SimpleNamespace

import pytest

from davo import cli, errors, settings
from davo.services import arch, common
from davo.services.s3sync import conf as s3_conf
from davo.services.s3sync import handlers as s3_handlers
from davo.utils import conf


def test_load_davo_config_deep_merges_and_resolves_each_layer(tmp_path):
    user = tmp_path / "user" / "davo-tools.yaml"
    project = tmp_path / "project" / settings.PROJECT_CONFIG_NAME
    user.parent.mkdir()
    project.parent.mkdir()
    user.write_text(
        "fns:\n  user_names:\n    global: Global\n"
        "s3:\n  IGNORE: [one]\n"
        "vpn:\n  accounts:\n    main:\n"
        "      url: ./global.ovpn\n      handler: openvpn\n",
        encoding="utf-8",
    )
    project.write_text(
        "fns:\n  user_names:\n    local: Local\n"
        "s3:\n  IGNORE: [two]\n"
        "vpn:\n  accounts:\n    main:\n      url: ./local.ovpn\n"
        "    work:\n      handler: openconnect\n",
        encoding="utf-8",
    )

    result, user_path, project_path = conf.load_davo_config(
        project.parent, user_path=user
    )

    assert user_path == user
    assert project_path == project
    assert result["fns"]["user_names"] == {
        "global": "Global",
        "local": "Local",
    }
    assert result["s3"]["IGNORE"] == ["two"]
    assert result["vpn"]["accounts"]["main"] == {
        "url": str(project.parent / "local.ovpn"), "handler": "openvpn"
    }
    assert result["vpn"]["accounts"]["work"] == {"handler": "openconnect"}


def test_load_davo_config_merges_all_project_levels(tmp_path):
    user = tmp_path / "user.yaml"
    project = tmp_path / "project"
    middle = project / "middle"
    nearest = middle / "nearest"
    nearest.mkdir(parents=True)
    user.write_text(
        "tool:\n  user: yes\n  shared: user\n  values:\n    user: 1\n",
        encoding="utf-8",
    )
    (project / settings.PROJECT_CONFIG_NAME).write_text(
        "tool:\n  shared: project\n  values:\n    project: 2\n"
        "  items: [project]\n  project_path: ./project.txt\n",
        encoding="utf-8",
    )
    (middle / settings.PROJECT_CONFIG_NAME).write_text(
        "tool:\n  shared: middle\n  values:\n    middle: 3\n"
        "  middle_path: ./middle.txt\n",
        encoding="utf-8",
    )
    nearest_config = nearest / settings.PROJECT_CONFIG_NAME
    nearest_config.write_text(
        "tool:\n  shared: nearest\n  values:\n    nearest: 4\n"
        "  items: [nearest]\n  nearest_path: ./nearest.txt\n",
        encoding="utf-8",
    )

    result, _user_path, project_path = conf.load_davo_config(
        nearest, user_path=user
    )

    assert project_path == nearest_config
    assert result["tool"] == {
        "user": True,
        "shared": "nearest",
        "values": {
            "user": 1,
            "project": 2,
            "middle": 3,
            "nearest": 4,
        },
        "items": ["nearest"],
        "project_path": str(project / "project.txt"),
        "middle_path": str(middle / "middle.txt"),
        "nearest_path": str(nearest / "nearest.txt"),
    }


def test_find_project_config_uses_nearest_section_source(tmp_path):
    project = tmp_path / "project"
    compare_root = project / "compare"
    fns_root = compare_root / "fns"
    nearest = fns_root / "nearest"
    nearest.mkdir(parents=True)
    s3_config = project / settings.PROJECT_CONFIG_NAME
    compare_config = compare_root / settings.PROJECT_CONFIG_NAME
    fns_config = fns_root / settings.PROJECT_CONFIG_NAME
    nearest_config = nearest / settings.PROJECT_CONFIG_NAME
    s3_config.write_text("s3:\n  BUCKET: bucket\n", encoding="utf-8")
    compare_config.write_text(
        "compare:\n  ignore: [.git]\n", encoding="utf-8"
    )
    fns_config.write_text("fns: {}\n", encoding="utf-8")
    nearest_config.write_text("vpn: {}\n", encoding="utf-8")

    assert conf.find_project_config(nearest) == nearest_config
    assert conf.find_project_config(nearest, section="s3") == s3_config
    assert (
        conf.find_project_config(nearest, section="compare")
        == compare_config
    )
    assert conf.find_project_config(nearest, section="fns") == fns_config
    assert conf.find_project_config(nearest, section="missing") is None


def test_section_merges_across_levels_but_uses_nearest_source(tmp_path):
    project = tmp_path / "project"
    nested = project / "nested"
    current = nested / "current"
    current.mkdir(parents=True)
    upper = project / settings.PROJECT_CONFIG_NAME
    lower = nested / settings.PROJECT_CONFIG_NAME
    (current / settings.PROJECT_CONFIG_NAME).write_text(
        "compare: {}\n", encoding="utf-8"
    )
    upper.write_text(
        "s3:\n  BUCKET: inherited\n  IGNORE: [upper]\n",
        encoding="utf-8",
    )
    lower.write_text(
        "s3:\n  IGNORE: [lower]\n", encoding="utf-8"
    )

    result, _user_path, _project_path = conf.load_davo_config(
        current, user_path=tmp_path / "missing-user.yaml"
    )

    assert result["s3"] == {"BUCKET": "inherited", "IGNORE": ["lower"]}
    assert conf.find_project_config(current, section="s3") == lower


@pytest.mark.parametrize(
    ("level", "contents"),
    [
        ("upper", "key: [unterminated\n"),
        ("upper", "[]\n"),
        ("lower", "key: [unterminated\n"),
        ("lower", "[]\n"),
    ],
)
def test_load_davo_config_rejects_invalid_project_layer(
    tmp_path, level, contents
):
    project = tmp_path / "project"
    lower = project / "lower"
    lower.mkdir(parents=True)
    configs = {
        "upper": project / settings.PROJECT_CONFIG_NAME,
        "lower": lower / settings.PROJECT_CONFIG_NAME,
    }
    configs["upper"].write_text("upper: true\n", encoding="utf-8")
    configs["lower"].write_text("lower: true\n", encoding="utf-8")
    configs[level].write_text(contents, encoding="utf-8")

    with pytest.raises(errors.UserError, match=str(configs[level])):
        conf.load_davo_config(
            lower, user_path=tmp_path / "missing-user.yaml"
        )


@pytest.mark.parametrize(
    "contents", ["- item\n", "key: [unterminated\n"]
)
def test_load_davo_config_rejects_invalid_yaml_or_non_mapping(
    tmp_path, contents
):
    user = tmp_path / "davo-tools.yaml"
    user.write_text(contents, encoding="utf-8")

    with pytest.raises(errors.UserError, match="Invalid config"):
        conf.load_davo_config(tmp_path, user_path=user)


@pytest.mark.parametrize(
    "arguments",
    [
        ["arch", "fns-rename", "--config", "config.yaml"],
        ["arch", "fns-extract", "--config", "config.yaml"],
        [
            "arch", "fns-config", "init-map", "--config", "config.yaml",
            "in.json",
        ],
        ["arch", "fns-config", "show-map", "--config", "config.yaml"],
    ],
)
def test_fns_cli_rejects_removed_config_option(arguments):
    with pytest.raises(SystemExit):
        cli.init_parser().parse_args(arguments)


def test_fns_init_map_writes_user_or_local_config(tmp_path, monkeypatch):
    user = tmp_path / "user.yaml"
    source = tmp_path / "in.json"
    source.write_text(
        '[{"ticket": {"document": {"receipt": {"user": "Shop"}}}}]',
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "CONFIG_PATH_DAVO_TOOLS", str(user))
    monkeypatch.chdir(tmp_path)

    arch.command_fns_config_init_map(source)

    assert "Shop: ''" in user.read_text(encoding="utf-8")
    arch.command_fns_config_init_map(source, local=True)
    assert "Shop: ''" in (tmp_path / settings.PROJECT_CONFIG_NAME).read_text(
        encoding="utf-8"
    )


def test_s3_uses_nearest_s3_config_for_project_root(tmp_path):
    project = tmp_path / "project"
    nested = project / "nested"
    nested.mkdir(parents=True)
    s3_config = project / settings.PROJECT_CONFIG_NAME
    s3_config.write_text(
        "s3:\n  BUCKET: inherited\n  LOAD_SECRETS: false\n",
        encoding="utf-8",
    )
    (nested / settings.PROJECT_CONFIG_NAME).write_text(
        "compare: {}\n", encoding="utf-8"
    )

    result = s3_conf.load_config(
        nested, load_secrets=False, mask=False
    )

    assert result["BUCKET"] == "inherited"
    assert result["PROJECT_ROOT"] == str(project)
    assert result["LOCAL_CONFIG"] == str(s3_config)


def test_s3_config_local_displays_nearest_s3_source(
    tmp_path, monkeypatch, capsys
):
    project = tmp_path / "project"
    nested = project / "nested"
    nested.mkdir(parents=True)
    s3_config = project / settings.PROJECT_CONFIG_NAME
    s3_config.write_text("s3:\n  BUCKET: inherited\n", encoding="utf-8")
    (nested / settings.PROJECT_CONFIG_NAME).write_text(
        "compare: {}\n", encoding="utf-8"
    )
    monkeypatch.chdir(nested)

    s3_handlers.on_config(SimpleNamespace(local=True))

    output = capsys.readouterr().out
    assert str(s3_config) in output
    assert "'BUCKET': 'inherited'" in output


def test_s3_init_writes_current_directory_despite_inherited_s3(
    tmp_path, monkeypatch
):
    project = tmp_path / "project"
    nested = project / "nested"
    nested.mkdir(parents=True)
    inherited = project / settings.PROJECT_CONFIG_NAME
    inherited.write_text("s3:\n  BUCKET: inherited\n", encoding="utf-8")
    monkeypatch.chdir(nested)

    s3_handlers.on_init(SimpleNamespace(bucket="current"))

    current = nested / settings.PROJECT_CONFIG_NAME
    assert "BUCKET: current" in current.read_text(encoding="utf-8")
    assert "BUCKET: inherited" in inherited.read_text(encoding="utf-8")


def test_fns_init_map_local_updates_nearest_fns_source(
    tmp_path, monkeypatch
):
    project = tmp_path / "project"
    nested = project / "nested"
    nested.mkdir(parents=True)
    fns_config = project / settings.PROJECT_CONFIG_NAME
    fns_config.write_text(
        "fns:\n  user_names:\n    Existing: Existing\n",
        encoding="utf-8",
    )
    unrelated = nested / settings.PROJECT_CONFIG_NAME
    unrelated.write_text("compare: {}\n", encoding="utf-8")
    source = nested / "in.json"
    source.write_text(
        '[{"ticket": {"document": {"receipt": {"user": "Shop"}}}}]',
        encoding="utf-8",
    )
    monkeypatch.chdir(nested)

    arch.command_fns_config_init_map(source, local=True)

    assert "Shop: ''" in fns_config.read_text(encoding="utf-8")
    assert unrelated.read_text(encoding="utf-8") == "compare: {}\n"


def test_fns_show_map_merges_layers_and_reports_nearest_fns_source(
    tmp_path, monkeypatch, caplog
):
    caplog.set_level("INFO", logger="davo.services.arch")
    project = tmp_path / "project"
    nested = project / "nested"
    current = nested / "current"
    current.mkdir(parents=True)
    (project / settings.PROJECT_CONFIG_NAME).write_text(
        "fns:\n  user_names:\n    Upper: One\n", encoding="utf-8"
    )
    nearest_fns = nested / settings.PROJECT_CONFIG_NAME
    nearest_fns.write_text(
        "fns:\n  user_names:\n    Lower: Two\n", encoding="utf-8"
    )
    (current / settings.PROJECT_CONFIG_NAME).write_text(
        "compare: {}\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        settings,
        "CONFIG_PATH_DAVO_TOOLS",
        str(tmp_path / "missing-user.yaml"),
    )
    monkeypatch.chdir(current)

    arch.command_fns_config_show_map()

    assert "fns-config: {}".format(nearest_fns) in caplog.text
    assert "Upper: One" in caplog.text
    assert "Lower: Two" in caplog.text


def test_fns_explicit_invalid_section_is_selected_and_rejected(tmp_path):
    project = tmp_path / "project"
    nested = project / "nested"
    nested.mkdir(parents=True)
    (project / settings.PROJECT_CONFIG_NAME).write_text(
        "fns:\n  user_names: {}\n", encoding="utf-8"
    )
    invalid = nested / settings.PROJECT_CONFIG_NAME
    invalid.write_text("fns:\n", encoding="utf-8")

    assert conf.find_project_config(nested, section="fns") == invalid
    with pytest.raises(errors.UserError, match="Invalid fns"):
        arch.load_fns_user_names(nested)


def test_file_compare_uses_nearest_compare_source_as_root(
    tmp_path, monkeypatch, capsys
):
    project = tmp_path / "project"
    nested = project / "nested"
    nested.mkdir(parents=True)
    compare_config = project / settings.PROJECT_CONFIG_NAME
    compare_config.write_text("compare: {}\n", encoding="utf-8")
    (nested / settings.PROJECT_CONFIG_NAME).write_text(
        "s3: {}\n", encoding="utf-8"
    )
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.chdir(nested)
    monkeypatch.setattr(
        common.davo.utils.path, "compare_dirs", lambda *_args, **_kwargs: {}
    )
    monkeypatch.setattr(
        common.davo.utils.path, "count_diff", lambda *_args, **_kwargs: None
    )
    namespace = cli.init_parser().parse_args(
        ["file", "compare", str(nested), str(other), "-v"]
    )

    namespace.func(namespace)

    assert "config root: {}/".format(project) in capsys.readouterr().out
