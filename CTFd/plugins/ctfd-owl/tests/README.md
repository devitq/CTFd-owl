# Owl tests

Use Python 3.11 or newer with CTFd, the plugin dependencies and `pytest` installed
From the repository root, run:

```shell
CTFD_ROOT=/path/to/CTFd python -m pytest -q CTFd/plugins/ctfd-owl/tests
```

`CTFD_ROOT` points to a full CTFd checkout and can be omitted when CTFd is already importable
Set `OWL_TEST_DOCKER_ENDPOINT` to include the live Docker integration test:

```shell
CTFD_ROOT=/path/to/CTFd OWL_TEST_DOCKER_ENDPOINT=unix:///var/run/docker.sock \
  python -m pytest -q CTFd/plugins/ctfd-owl/tests
```
