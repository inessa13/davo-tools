import argparse
import logging
import os
import shlex
import subprocess
import sys

import yaml

import davo
import davo.errors

logger = logging.getLogger(__name__)

CLR_HEADER = "\033[95m"
CLR_OKBLUE = "\033[94m"
CLR_OKGREEN = "\033[92m"
CLR_WARNING = "\033[93m"
CLR_FAIL = "\033[91m"
CLR_ENDC = "\033[0m"
CLR_BOLD = "\033[1m"
CLR_UNDERLINE = "\033[4m"

FLAG_OPTIONS = {
    "--cit-verbose": {"action": "store_true"},
    "--cit-search": {"action": "store_true", "help": "auto discover projects"},
    "--cit-all": {"action": "store_true", "help": "use all projects"},
    "--cit-help": {"action": "help", "help": "show wrapper help and exit"},
}
VALUE_OPTIONS = {
    "--cit-tag": {"action": "append", "help": "use projects with tag"},
    "--cit-work-dir": {"help": "set the workspace directory"},
    "--cit-exclude-dir": {
        "action": "append", "help": "exclude a directory by default on init"
    },
}


class CitError(davo.errors.BaseError):
    pass


def _init(conf, cwd, exclude):
    config_path = os.path.join(cwd, "cit.yml")
    if os.path.exists(config_path):
        raise CitError("Config already exists")

    conf["root"] = cwd
    for project in conf["projects"]:
        print("[{}{}{}]".format(CLR_WARNING, project["name"], CLR_ENDC))
        if exclude:
            project["default"] = project["path"] not in exclude
        else:
            project["default"] = True
        print("default: {}".format(project["default"]))

    with open(config_path, "w") as f:
        yaml.dump(conf, f)
    logger.warning("Config `cit.yml` created")


def _handler(args, argv):
    # logger.addHandler(logging.StreamHandler())
    # if args.verbose:
    #     logger.setLevel(logging.INFO)

    if os.path.exists("cit.yml"):
        with open("cit.yml") as f:
            conf = yaml.safe_load(f)
        logger.info("Config `cit.yml` loaded")
    else:
        conf = {}

    if args.work_dir:
        if os.path.exists(args.work_dir):
            cwd = args.work_dir
        else:
            raise CitError("Invalid path")
    elif conf.get("root"):
        if os.path.exists(conf["root"]):
            cwd = conf["root"]
        else:
            raise CitError("Invalid path")
    else:
        cwd = os.getcwd()

    logger.info("CWD: {}".format(cwd))

    if sum(map(bool, (args.search, args.tag, args.all))) > 1:
        raise CitError("Cannot use --cit-all/--cit-search/--cit-tag together")

    init = bool(argv) and argv[0] == "init"
    if args.search or init:
        logger.info("Searching for projects")
        conf["projects"] = []
        for f in os.listdir(cwd):
            if os.path.isdir(os.path.join(cwd, f)) and os.path.exists(
                os.path.join(cwd, f, ".git")
            ):
                conf["projects"].append(
                    {
                        "name": f,
                        "path": f,
                    }
                )

    if init:
        return _init(conf, cwd, args.exclude_dir)

    if not conf.get("projects"):
        raise CitError("There is no projects.")

    cmd = argv or ["st"]
    print(">{}{}{}".format(CLR_OKBLUE, shlex.join(["git", *cmd]), CLR_ENDC))
    last_result = 0
    for project in conf["projects"]:
        if args.tag:
            if not set(project["tags"]) & set(args.tag):
                continue
        elif not project.get("default") and not args.all:
            continue
        print("[{}{}{}]".format(CLR_WARNING, project["name"], CLR_ENDC))
        result = subprocess.run(
            ["git", "-C", os.path.join(cwd, project["path"]), *cmd],
            check=False,
        ).returncode
        if result and result == last_result:
            logger.error(
                "{}Repeating errors, breaking{}".format(CLR_FAIL, CLR_ENDC)
            )
            # break
        last_result = result


def init_parser(parser=None, *, prog=None):
    if parser is None:
        parser = argparse.ArgumentParser(
            prog=prog,
            add_help=False,
            allow_abbrev=False,
            usage="%(prog)s [wrapper options] [init | git arguments ...]",
        )
    for option, kwargs in (FLAG_OPTIONS | VALUE_OPTIONS).items():
        dest = option.removeprefix("--cit-").replace("-", "_")
        parser.add_argument(option, dest=dest, **kwargs)
    return parser


def _parse_args(parser, argv):
    end = 0
    while end < len(argv):
        option, equals, _ = argv[end].partition("=")
        if option in VALUE_OPTIONS:
            end += 1 if equals else 2
        elif option in FLAG_OPTIONS:
            end += 1
        else:
            break
    return parser.parse_args(argv[:end]), argv[end:]


def main(argv=None, *, prog=None):
    parser = init_parser(prog=prog)
    if argv is None:
        argv = sys.argv[1:]
    args, git_args = _parse_args(parser, argv)

    try:
        _handler(args, git_args)
    except CitError as e:
        logger.error(CLR_FAIL + e.args[0] + CLR_ENDC)


if __name__ == "__main__":
    main()
