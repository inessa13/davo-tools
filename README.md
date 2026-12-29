# davo-tools

Personal CLI utilities (`davo`, `cit`, `davo-photo`, `davo-s3sync`). Package metadata, dependencies, scripts, and tool config live in **`pyproject.toml`**.

## Installation

Use Python 3.12 by default. Python 3.11 is also supported.
On Linux, OpenCV requires the system OpenGL library (`libgl1` on Debian).

Basic installation, without deps for keepass and other optional and heavy deps

```bash
uv tool install --python 3.12 "davo-tools @ https://github.com/inessa13/davo-tools/archive/refs/heads/master.tar.gz"
```

Full installation with all functional deps (except dev deps)

```bash
sudo apt-get install libgl1 libxslt1.1
uv tool install --python 3.12 "davo-tools[full] @ https://github.com/inessa13/davo-tools/archive/refs/heads/master.tar.gz"
```

### Updating davo-tools

If you installed from the `master` archive above, update your existing
installation with the same source and extras.

```bash
uv tool upgrade davo-tools
```

Repeating the original install command can report `already installed`
because the archive URL stays the same. Add `-U` (`--upgrade`) to install
or update the full version in one step.

```bash
uv tool install -U --python 3.12 "davo-tools[full] @ https://github.com/inessa13/davo-tools/archive/refs/heads/master.tar.gz"
```

Run `davo --version` to check the installed version.

## Development

Use a **virtual environment** so tests and editable install do not touch system Python.

Run `make venv` to create a Python 3.12 environment and install the test and
lint dependencies. It uses [uv](https://docs.astral.sh/uv/) when available,
or `python3.12 -m venv` and pip. When migrating an existing 3.11 environment,
move `.venv` aside first. To use 3.11 explicitly, run
`make venv PYTHON_VERSION=3.11`.

```bash
make              # or: make help — lists targets
make venv         # .venv + editable install with test + lint extras
make test         # pytest, uses .venv/bin/python when present
make test-lib     # pytest for configured supported python versions
make coverage     # pytest + coverage for davo/ (report in terminal + htmlcov/)
make lint         # ruff, isort (check-only), pylint
```

With an activated venv: `source .venv/bin/activate`, then `make test` or `python -m pytest`.

## Multi-repository Git

`cit` and `davo cit` are equivalent. From a workspace containing Git
repositories, run `cit init` or `davo cit init` to discover them and create
`cit.yml`. Use `cit --cit-exclude-dir child init` to keep a discovered
repository out of the default selection. Only a leading `init` after wrapper
options is setup; `cit commit -m init` uses `init` as the commit message.

Put wrapper options before the first Git argument. No separator is needed:

```bash
cit branch -d merged_branch
davo cit --cit-all add -A
cit commit -m "some message with spaces"
cit -c color.ui=false log -- "path with spaces"
```

Existing scripts must migrate wrapper flags: `-V`/`--verbose` →
`--cit-verbose`, `-S`/`--search` → `--cit-search`, `-a`/`--all` →
`--cit-all`, `-T`/`--tag` → `--cit-tag`, `-C`/`--work-dir` →
`--cit-work-dir`, and `-X`/`--exclude-dir` → `--cit-exclude-dir`.
The old spellings are now passed to Git. Use `--cit-help` for wrapper help;
`--help` is Git's help flag. With no Git arguments, the wrapper runs `git st`
as before.

The first selected repository runs once before any others start. If Git
clearly rejects the invocation (for example, an unknown command or flag),
`cit` stops launching commands. Repository-specific failures, such as a
missing branch, don't stop the run.

The remaining repositories run up to four at a time by default. Set
`cit.workers` to a positive integer in the Davo user config or a
`.davo-tools.yaml` at or above the invocation directory. Set it to `1` for
interactive Git commands (prompts, editors, and pagers), or if commands
share a Git target. This setting doesn't change `cit.yml` or repo selection.

Each repository's output appears as a block as soon as it finishes and all
earlier repositories in selection order have printed. Git stdout and stderr
stay on their respective streams. In a terminal, the command is blue and
repository names are yellow. Git controls its own colors.

When both streams go to a terminal, the progress bar below the results counts
all completed repositories, including failures and those waiting to print.
It pauses while serial Git commands use the terminal.
Ctrl+C cancels queued and running work without rolling back changes and
keeps completed results. Both entry points exit with `0` on success, `1`
on Git or dispatch failure, or `130` on interruption.

## Configuration

`davo` reads an optional `~/Dropbox/etc/davo-tools.yaml` for settings shared
between devices, then every `.davo-tools.yaml` from the filesystem root to the
current directory. Mappings merge recursively from upper to lower levels;
lists and scalar values are replaced. The user file supplies the
lowest-priority defaults. Paths beginning with `./` are resolved relative to
the file that defines them.

For example, a project can define S3 settings in its upper-level
`.davo-tools.yaml`:

```yaml
s3:
  BUCKET: my-bucket
  IGNORE: [".git"]
```

A nested directory can add its own `.davo-tools.yaml` without changing the S3
root:

```yaml
compare:
  dest_path: ./backup
  ignore: [".git"]
```

Commands use the nearest file that explicitly declares their block as the
working root. In this example S3 paths remain relative to the upper project,
while `file compare` uses the nested directory. Other supported blocks can be
defined at either level:

```yaml
fns:
  user_names:
    "ООО «Интернет Решения»": Озон
vpn:
  keepass_db_path: ./pwd.kdbx
  default_account: work
  accounts:
    work:
      handler: openvpn
      config_path: ./work.ovpn
```

Move the contents of legacy `s3sync.yaml`, `.s3sync`, `vpn.yaml`, and
`.dtconf` manually into the corresponding `s3`, `vpn`, `fns`, and `compare`
blocks. Root-level `dest_path` and `ignore` also move into `compare`. Legacy
files are not read. `davo s3 init BUCKET` creates or updates the current
project's `.davo-tools.yaml` with `s3.BUCKET`.

### Refreshing the S3 cache

Run `davo s3 cache-update` to refresh the whole bucket. To refresh an object
or a directory subtree, pass a path relative to your current directory
within the S3 project.

```bash
davo s3 cache-update photos/cover.jpg
davo s3 cache-update photos/2026
```

## Server operations

Run `davo ops map init` to create a server map in
`~/Dropbox/etc/davo-tools.yaml`. The command adds one inactive example
and preserves existing settings and comments. If any configuration already
declares `ops.map`, it prints the nearest such file and leaves all files
unchanged. Edit the YAML manually and set `active: true` on the example
when it is ready.

```yaml
ops:
  map:
    ws-ru1:
      address: 192.0.2.10
      aliases: [ru1, ws-ru]
      user: root
      key: ~/.ssh/ws-ru1
    ws-eu1:
      address: example.com
      port: 2222
    ws-old:
      address: 192.0.2.20
      active: false
```

Only `address` is required. Each server is active by default. Primary names
and additional aliases must be unique across the merged map, including
inactive servers. See [the example configuration](davo-tools.example.yaml).

`davo ops map list` shows the nearest file declaring `ops.map` and the
active servers sorted by primary name, with an optional Profile column. Use `davo ops map list -a` or
`--all` to include inactive servers and see each server's status.

A project can override individual fields in `.davo-tools.yaml` using the
[configuration hierarchy](#configuration). For example, this changes the
login for `ws-ru1` while keeping both aliases and disables `ws-eu1` locally.

```yaml
ops:
  map:
    ws-ru1:
      user: deployer
    ws-eu1:
      active: false
```

Overriding `aliases` replaces the entire list. A key path beginning with
`./` is relative to the file defining that key. A leading `~/` refers to
the current user's home directory. Keep private key files on each machine.

### Connect by SSH

```bash
davo ops ssh ws-ru1
davo ops ssh ru1
davo ops ssh ws-ru
```

All three names select the same server. The command prints the map path
before starting the system SSH client. Review project overrides in unfamiliar
directories because they can change the destination. An unknown name or an
inactive server stops the command before SSH starts.

The optional `user`, `port` (1–65535) and `key` fields set SSH's login,
port and identity file. Omit them to use normal SSH settings, including
`~/.ssh/config`, the SSH agent and password prompts. The session inherits
the terminal and preserves host verification and the SSH exit status.

### Check and prepare a deployment host

Use an active alias and verify the server fingerprint independently before
adding it to your SSH known_hosts. Host commands require a trusted host key,
noninteractive SSH authentication and Python 3.6 or later at
`/usr/bin/python3` on the target. Python 3.6–3.8 produces a warning.
Host commands recommend 3.9 or later and leave system Python unchanged.

```bash
davo ops host check ws-public -p deployer
davo ops host prepare ws-public -p deployer --public-key ~/.ssh/ws-public-deploy.pub
davo ops host creds ws-public
davo ops host check ws-public --public-key ~/.ssh/ws-public-deploy.pub
```

For a new CI key, replace `--public-key ~/.ssh/ws-public-deploy.pub` on
the prepare command with `--generate-key ~/.ssh/ws-public-deploy`. This
creates a local Ed25519 pair without a passphrase. Only the public key
goes to the host. Keep the private file secure and use the `.pub` file
with `--public-key` on subsequent runs.

Starting with 1.12.0, host and project commands require a profile from
`-p/--profile` or the server's `ops.map` record, in that order. A successful
host preparation saves a missing profile. Map and SSH commands still work
without one. Use `host creds` for public keys, CI fingerprints and known_hosts.
The credentials report works before preparation.

Preparation requires root or passwordless sudo on Ubuntu LTS with systemd.
Choose `deployer` for rootless Docker, Compose, Buildx and uv under a
deployment account with service directory `/opt/www`. Choose `proxy` for
system Docker, Compose and `/opt/reverse-proxy`. Use `--path` for a custom
host directory. Review existing state before resuming with `--force`.
For proxy hosts, `--force` can also [transfer a verified running checkout](docs/context/ops.md#transfer-an-existing-reverse-proxy-checkout)
from the SSH operator to deployer, including its Git metadata.
Profile conversion is forbidden. Proxy CI remains disabled pending a
separately reviewed deployment handler.

### Prepare a checkout

Configure [ops.projects](davo-tools.example.yaml) in the same YAML hierarchy.
Register the outgoing public key from `davo ops host creds HOST` with
the Git provider. For a first SSH connection, `project prepare` verifies
GitHub or Bitbucket Cloud against a published Ed25519 host key and saves
it for deployer after a successful repository read. No interactive SSH
login to the server is needed. Changed keys require independent review.

```bash
davo ops project check ws-public ws2 --environment public-site
davo ops project prepare ws-public ws2 --environment public-site
```

Preparation preserves clean existing revisions, creates missing templates
and reports remaining application inputs separately. It never deploys.
See [the operator guide](docs/context/ops.md#project-preparation) for
project requirements and exit codes.

### Install a prepared proxy

Register the server key in Bitbucket and verify preparation first. An
explicit install authorizes root execution of the current reviewed master
on the server. See [installation and recovery](docs/context/ops.md#project-installation).

```bash
davo ops project prepare proxy reverse-proxy
davo ops project install proxy reverse-proxy
davo ops project check proxy reverse-proxy
```

## S3 and Unicode filenames

S3 synchronization uses Unicode NFC as the canonical form for object keys and
newly downloaded local paths. This avoids false create/delete/rename results
when macOS exposes a filename in decomposed NFD form while Linux or Windows
uses the equivalent composed NFC form. The exact local path is still used for
filesystem reads, so an existing NFD filename on macOS remains accessible.

Before ordinary sync, audit an existing bucket prefix for legacy non-NFC keys:

```bash
davo s3 unicode check [PATH]
davo s3 unicode fix [PATH]
```

`PATH` defaults to the current directory and both commands scan recursively
using live S3 data rather than the local cache. `check` exits non-zero when it
finds issues. `fix` copies safely verifiable objects to NFC, verifies the copy,
then deletes the old key; it also removes verified NFC/NFD duplicates. Conflicts
are left untouched and keep the command's exit status non-zero. Verification
is intentionally conservative: automatic deletion requires equal size and a
matching single-part MD5 ETag, so multipart-upload ETags are reported as
unverifiable. Regular `diff` and `update` stop with a repair hint if their
selected prefix still contains a non-NFC S3 key.

`davo s3 update` continues independent actions if an individual upload,
download, delete, or rename fails, then reports succeeded, failed, and skipped
counts. Any failed action makes the command exit with status 1; rerun the
command to retry after correcting the underlying problem. Downloads are first
written to a temporary file beside the destination and checked against the S3
object size before an atomic replacement. An interrupted new download leaves
no destination file, while a failed `--replace-download` keeps the existing
file unchanged.

## FNS receipts

`davo arch fns-extract` converts the JSON export from the FNS service into
standalone receipt HTML files by default, or PDF files with `-t/--type pdf`.
PDF generation uses a locally installed Chrome or Chromium. FNS aliases come
from the effective davo-tools configuration; output is written to the current
directory unless `-o/--out-dir` is supplied.

```bash
davo arch fns-extract extract.json
davo arch fns-extract extract.json -t pdf
davo arch fns-extract extract.json -A
davo arch fns-extract extract.json -o receipts -0
davo arch fns-config init-map extract.json
davo arch fns-config init-map --local extract.json
davo arch fns-config init-map -v extract.json
davo arch fns-config init-map -n extract.json
davo arch fns-config init-map -0 extract.json
davo arch fns-config init-map -e extract.json
davo arch fns-config show-map
davo arch fns-dedup -d incoming -r archive
davo arch fns-dedup -d incoming -r archive -D -0
```

Seller aliases live in the `fns` block and are optional. Keys are the exact FNS
`user` values. `init-map` updates the user configuration by default; use
`--local` to update the nearest project configuration (or create one in the
current directory):

`fns-dedup` recursively compares candidate directories (`-d`) with read-only
reference archives (`-r`) using `fn`, `fd`, and `fp`. It recognizes FNS JSON
exports, original FNS HTML, and HTML/PDF generated by `fns-extract`. By
default it only reports duplicates. `-D` deletes duplicate candidate files;
combine it with `-0` to preview deletion. Reference files are never changed.

```yaml
fns:
  user_names:
    "ООО «Интернет Решения»": Озон
```

Unknown sellers use a safe normalized version of `user`; legal forms and
quotes are removed, and recognized personal names become `ИП <Фамилия>`.
`init-map` adds exact users with an empty alias by default, so their seller
name is omitted from generated filenames. `--normalise` pre-fills those
aliases instead. Neither option replaces existing aliases. With `-v/--verbose`,
it reports each distinct seller as `added` or `existing` and shows its
resulting name; `-0/--dry-run` reports the same plan without writing a config.
Use `-e/--extra-meta` to add comments for new sellers with every distinct
`retailPlace`, `userInn`, `retailPlaceAddress`, and `sellerAddress` found in
the export. `-n/--normalise` and `-0/--dry-run` also have short forms.
Generated names include `REC`
and `autogen`, for example `20260730 REC Озон autogen 1.html`; use `-A` or
`--no-autogen` to omit that filename component. Receipts with
the same date and seller are numbered. Existing unrelated files are never
overwritten; the next free suffix is used instead.

Each generated file contains its fiscal identity and a PNG QR code. HTML stores
the identity in a comment and PDF stores it in PDF keywords. A later run scans
direct children of the selected type for those markers: already-present receipts
are left alone, missing receipts are added, and a fully repeated export fails
explicitly. HTML and PDF exports are tracked independently. `-0/--dry-run`
performs the same validation and naming,
logs `would create …`, and writes nothing. `fns-rename` uses the same aliases
and `REC` filename marker for externally supplied individual FNS HTML files,
but does not mark them as autogenerated. Use `davo arch fns-rename -0` to
review its copy or `-R/--rename` plan without changing files.

## PDF page formatting

## Safe derived files

PDF output commands, `davo vid compress`, and `davo im convert` create a new
file and keep their source by default.  Their generated output can be rebuilt
with `-W/--rewrite`; an explicit `-o/--out` or custom image pattern is never
overwritten.  Use `-R/--rename-processed` to mark sources after success.
See [docs/file-safety.md](docs/file-safety.md) for the full contract.

## PDF compression

`davo pdf compress` scans the current directory for PDFs. Use `-r` to
include subdirectories, or pass files and directories to select the inputs.
`-D/--separate-dir` preserves relative paths and filenames under
`./davo_pdf_compress/`. To choose a single output with `-o`, pass one input
file and omit `-D`.

```bash
davo pdf compress
davo pdf compress -D -r
davo pdf compress -o small.pdf scan.pdf
```

## Image conversion

`davo im convert` accepts any number of files and directories. With no
arguments it scans the current directory. Use `-r` to include subdirectories.
Inputs are processed in argument order, with each directory sorted by path.
Each source is converted once. If two sources map to the same output, the
first takes that path, including with `-W`. Counters such as `[CCC]` use
the same sequence across all inputs. A skipped output keeps its number.

By default, each copy is saved beside its source as
`<stem>_converted<extension>`. With `-D/--separate-dir` the command writes
`davo_im_convert/<relative-path-from-cwd>` using the original filename
instead of a suffix. Execution is the default; use `-0/--dry-run` to report
the plan without writing files. Existing automatic outputs are skipped unless
`-W/--rewrite` is provided. A custom `-P/--replace-pattern` is never
overwritten, including with `-W`. `-R/--rename-processed` marks sources after
a successful write. After writing files it reports total original and result
sizes and the percentage reduction. With `-v/--verbose` each file line also
ends with `(NN.NN% reduction)`.

Use `--width PX` or `--height PX` to reduce one side while preserving
proportions. These options never upscale and are mutually exclusive with
each other and `-t/--thumbnail`. Use `--format EXT` to select a Pillow output
format and replace the final filename extension, including with `-D` or `-P`.
Extensions are case-insensitive and may start with a dot. Use `--drop-alpha`
to save a transparent image as JPEG.

Use `-q/--quality 0..100` to reencode with an explicit quality. JPEG and WebP
use this setting. By default, conversions keep the encoder's default quality,
and files that require no conversion are copied as-is.

```bash
davo im convert photo.jpg
davo im convert -f webp a.jpg b.png
davo im convert -q 65 photo.jpg
davo im convert -0 photo.jpg
davo im convert -W photo.jpg
davo im convert -D photo.jpg
davo im convert -v photo.jpg
davo im convert -t 800 photo.jpg
davo im convert --width 1200 photo.jpg
davo im convert --height 800 --format webp photo.png
davo im convert -H 800 -f webp photo.png
davo im convert -D --format webp photos/photo.png
davo im convert --format webp -P '[source:name]_small.jpg' photo.png
```

`davo pdf form` creates a PDF from PDF, JPEG, PNG, BMP, TXT, and HTML inputs, fitting each
page onto the requested paper size without cropping.  A source page's
orientation is preserved; use `-W` to replace an existing output file.
Use `--force-landscape` or `--force-portrait` to use that orientation for
every output sheet. These mutually exclusive flags do not rotate source
content.

```bash
davo pdf form -4M file.jpg
davo pdf form -5 *.pdf
davo pdf form -s 21 29.7 -o result.pdf *.jpg
davo pdf form -4 --debug-fill file.jpg
davo pdf form -4 -R file.jpg
davo pdf form -4 --force-landscape file.jpg
```

The image-DPI presets are `-H` (400), `-Q` (300), `-M` (200), `-l` (150), and
`-L` (96); `-d/--dpi N` accepts values from 72 to 800. Raster inputs are reduced
to that DPI at their placed size (never enlarged); `-q/--quality 0..100`
controls JPEG quality and defaults to 80.
Use `--debug-fill` to fill each output page with magenta before source content
is placed, making margins and transparent PNG areas visible.
Use `-R/--rename-processed` to rename every unique source after the PDF is
successfully saved, for example `file.jpg` to `file_processed.jpg`. Inputs
already marked this way, existing processed targets, and processed targets that
would conflict with the output PDF are rejected before creating the PDF.

TXT input is decoded as UTF-8 (with or without a BOM), then Windows-1251.
Text is selectable Courier at 10 pt with 1 cm margins: line endings are
normalized, tabs become four spaces, blank lines are retained, words wrap to
new lines, and long unbroken fragments wrap hard. Empty files create one blank
sheet. For TXT, `--crop`, DPI, and JPEG quality do not affect text; the chosen
paper size (and any forced orientation) is used directly. `davo pdf merge`
also accepts TXT and inserts its pages in input order on A4 portrait sheets.

HTML and HTM input is printed to a temporary PDF by a system Chrome or
Chromium installation, so browser text, CSS, tables, and vector graphics stay
native PDF content. Install Chromium if no compatible browser is found. In
`davo pdf merge`, HTML pages are fitted to A4 portrait sheets in input order;
rendering errors are skipped unless shown with `-v`. In `davo pdf form`, HTML
is handled as PDF after printing, so paper size, forced orientation,
percentage crop, and debug fill apply. Pixel crop is not supported for HTML,
and DPI/JPEG quality do not alter browser PDF content.

## Image merging

`davo im merge` places image files in the supplied order without resizing or
rotating them. Choose exactly one direction: `-V` for a vertical stack or `-H`
for a horizontal row. Smaller images are centred in the unused cross-axis area.

```bash
davo im merge -V first.png second.png
davo im merge -H -o panorama.jpg left.jpg right.jpg
davo im merge -V --debug-fill -o review.png *.png
davo im merge -V -S screenshot-1.png screenshot-2.png
```

Without `-o`, the output is named from the first input (for example,
`first_merged.png`). `--debug-fill` paints unused and transparent areas
magenta. `-S/--smart` detects a strong edge overlap between each adjacent
pair, allowing a small sideways shift and a uniform scale difference of up to
10%. It preserves all outer edges on a transparently padded canvas (or a white
one for JPEG output).

## Image metadata

`davo im info` reads image metadata without changing the source files. It
accepts one or more direct image paths in the supplied order.
Without paths, it inspects the current directory as if `*` had been passed.

```bash
davo im info photo.jpg
davo im info -e photo.jpg                 # Date and Camera columns
davo im info --exif-full photo.jpg        # all readable EXIF tags
```

## Media metadata

`davo vid info` reads video and audio container metadata without changing the
source file. By default its compact summary shows practical codec, bitrate, and
quality information; duration is rounded to seconds and FPS to one decimal.
`-d/--detailed` restores all quality columns and full duration/FPS precision.
`--meta` prints every non-empty raw MediaInfo field. For files with multiple
video or audio tracks, the normal report also prints a basic block for each
track.

```bash
davo vid info movie.mp4
davo vid info --detailed movie.mp4
davo vid info --meta movie.mp4
```

## Video compression

`davo vid compress` scans the current directory for videos and writes
H.264-compressed copies beside them. Use `-r` to include subdirectories,
or pass files and directories to select the inputs.

```bash
davo vid compress movie.mov
davo vid compress first.mp4 second.mkv --crf 20
davo vid compress
davo vid compress -r
davo vid compress --mp4 movie.mov
davo vid compress -D --mp4 clips/a.mov
davo vid compress -R movie.mov
davo vid compress -0 movie.mov
davo vid compress -W movie.mov
davo vid compress -H 720 movie.mov
```

The default output is `<stem>_compressed<extension>` (`.mp4` with `--mp4`).
`-D/--separate-dir` mirrors paths under `./davo_vid_compress/` and keeps the
source stem. For example, `-D --mp4 clips/a.mov` writes
`davo_vid_compress/clips/a.mp4`. This mode skips its output directory and
sources outside the current directory. If several inputs map to one output,
the first takes that path, even with `-W`. Use `-0` to preview the paths.

Use `-H/--height` to limit the output height from 144 to 2160 pixels (for
example, `-H 240`, `-H 360`, or `-H 720`). The width is calculated
automatically without changing the aspect ratio; videos already shorter than
the requested height are not enlarged. Odd heights are rounded down to an even
value.
Existing outputs are skipped unless `-W/--rewrite` is provided.
Each successful file reports its original and compressed size and the percentage
reduction; multiple successes also print a total. `-R/--rename-processed`
renames a source to `<stem>_processed<extension>` only after compression
succeeds.

## Bank statements

`davo pa sber2csv`, `davo pa tbank2csv`, `davo pa ozon2csv`, and
`davo pa revo2csv` convert their supported PDF statements to CSV. Each accepts
PDF paths or directories, `-o/--out`, `-0/--dry-run`, `-v/--verbose`, and
`-W/--rewrite`; automatic output is named after its PDF. The first three use
the common expenses format, and `-O/--original-comment` adds an `Оригинал`
column with the unmodified bank description.

`revo2csv` accepts Russian and English Revolut current-account statements and
writes the Russian Revolut V3 importer schema in UTF-8 without a BOM. PDF dates
are emitted at `00:00:00` because statements contain no transaction time. The
converter reconciles summary totals and every running balance before any file
in the batch is written.

T-Bank supports the text-based English `Bank Statement` / `TBANK` template.
All converters validate statement totals before writing and reject the entire
batch if description rules leave any `Операция` value empty. Description rules
live under `pa.sber2csv.rules`, `pa.tbank2csv.rules`, or `pa.ozon2csv.rules` in
the configuration; the example configuration documents their shared actions.
