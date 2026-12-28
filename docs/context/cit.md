# Multi-repository Git

Both [entry points](../../README.md#multi-repository-git) use
[git_tools](../../davo/services/git_tools.py) to select repositories and
pass Git arguments to the [dispatcher](../../davo/services/cit_dispatch.py).

The dispatcher captures each parallel job's stdout and stderr separately.
For terminal stdout it sets `GIT_PAGER_IN_USE=true` in the child environment
so Git applies its pager color settings during capture. Interactive serial
jobs use a pseudo-terminal and relay input and output directly.

Completion advances the progress count even if a previous job is still
running. The dispatcher prints contiguous ready blocks in selection order,
then removes their files. On cancellation it skips gaps left by unfinished
jobs. [Terminal tests](../../tests/test_cit_dispatch.py) cover both paths.
