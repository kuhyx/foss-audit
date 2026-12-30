"""What install commands ask for, from argv and from whole Bash lines."""

from __future__ import annotations

from pathlib import Path

import pytest

from foss_audit.banned import parse
from foss_audit.banned.parse import Invocation


def names(command: str, cwd: str = ".") -> list[str]:
    return [n for inv in parse.parse_command(command) for n in parse.request_for(inv, cwd).names]


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("pip install nvidia-cublas-cu12", ["nvidia-cublas-cu12"]),
        ("pip3.14 install -U 'cuda-python>=12' requests", ["cuda-python", "requests"]),
        (".venv/bin/pip install nvidia-cufft", ["nvidia-cufft"]),
        ("python -m pip install nvidia-cufft", ["nvidia-cufft"]),
        ("/usr/bin/python3.14 -m pip install --no-input nvidia-nvtx==13.0", ["nvidia-nvtx"]),
        ("uv pip install cuda-python", ["cuda-python"]),
        ("uv add nvidia-nccl-cu13", ["nvidia-nccl-cu13"]),
        ("uv tool install cuda_bindings", ["cuda_bindings"]),
        ("uvx --from nvidia-cudnn-cu13 tool", ["nvidia-cudnn-cu13"]),
        ("uv run --with nvidia-nvtx,requests script.py", ["nvidia-nvtx", "requests"]),
        ("uv run --with-editable .[randr,evening] --with pytest==9.2.0 pytest", ["pytest"]),
        ("uv run --with requests[socks,security],nvidia-nvtx x.py", ["requests", "nvidia-nvtx"]),
        ("uv run --with 'nvidia-nvtx>=2,<3,requests' x.py", ["nvidia-nvtx", "requests"]),
        ("pipx install cuda_bindings", ["cuda_bindings"]),
        ("pipx inject app nvidia-nvtx", ["nvidia-nvtx"]),
        ("pipx run cowsay hi", ["cowsay"]),
        ("poetry add nvidia-cudnn-cu13", ["nvidia-cudnn-cu13"]),
        ("sudo pacman -S --noconfirm python-pytorch cuda", ["python-pytorch", "cuda"]),
        ("yay -S extra/cuda", ["cuda"]),
        ("pacman -U /tmp/cuda-12.4-1-x86_64.pkg.tar.zst", ["cuda"]),
        ("cd x && FOO=1 sudo -u me env A=b pip install nvidia-nvtx", ["nvidia-nvtx"]),
        ("bash -c 'pip install nvidia-nvtx'", ["nvidia-nvtx"]),
        ("echo $(pip install nvidia-nvtx)", ["nvidia-nvtx"]),
        ("timeout 5 pip install nvidia-nvtx", ["nvidia-nvtx"]),
        ("pip install ./local/pkg ../x git+https://h/r.git", []),
        ("pip install nvidia_nvtx-1.0-py3-none-any.whl", ["nvidia_nvtx"]),
        ("pip install cuda-python-1.0.tar.gz", ["cuda-python"]),
    ],
)
def test_install_commands(command: str, expected: list[str]) -> None:
    assert names(command) == expected


@pytest.mark.parametrize(
    "command",
    [
        "pip list",
        "pip show nvidia-nvtx",
        "pacman -Qi nvidia-utils",
        "pacman -Ss cuda",
        "pacman -Rns cuda",
        "echo hi",
        "ls",
        "uv run script.py",
        "uv pip list",
        "pipx list",
        "poetry show",
        "pacman -Sc",
        "yay -Si cuda",
        "pip install",
    ],
)
def test_reads_fetch_nothing(command: str) -> None:
    assert names(command) == []


def test_nested_requirements_files(tmp_path: Path) -> None:
    (tmp_path / "base.txt").write_text("cuda-python==1\n")
    (tmp_path / "req.txt").write_text("# c\nrequests  # tail\n-r base.txt\n--index-url x\n-e .\n")
    assert names("pip install -r req.txt", str(tmp_path)) == ["requests", "cuda-python"]
    assert names("uv pip sync req.txt", str(tmp_path)) == ["requests", "cuda-python"]
    assert names("pip install -r missing.txt", str(tmp_path)) == []


def test_index_options() -> None:
    req = parse.parse_pip_like(
        "pip", ["install", "torch", "--index-url", "U1", "-iU2", "--extra-index-url=U3"]
    )
    assert req.names == ["torch"]
    assert req.indexes == ["U1", "U2", "U3"]
    assert parse.parse_pip_like("uv", ["pip", "install", "torch", "--torch-backend", "cpu"]).indexes == [
        "torch-backend:cpu"
    ]
    assert parse.parse_pip_like("pip", ["install", "--timeout"]).names == []


def test_unbalanced_quote_still_finds_the_install() -> None:
    assert names("pip install nvidia-nvtx 'oops") == ["nvidia-nvtx", "oops"]


def test_helpers() -> None:
    assert parse.program("/x/pip3.14") == "pip"
    assert parse.program("python3.14") == "python"
    assert parse.spec_name("-r x") is None
    assert parse.spec_name("") is None
    assert parse.spec_name("pkg[extra]>=1") == "pkg"
    assert parse.spec_name("pkg @ https://x/y") == "pkg"
    assert parse.pacman_name("core/cuda>=12") == "cuda"
    assert parse.pacman_name("/x/notapkg.pkg.tar.zst") is None
    assert parse.invocation([]) is None
    assert parse.invocation(["git", "status"]) is None
    assert parse.invocation(["uvx", "tool"]) == Invocation("uvx", ["tool"])


def test_a_spec_with_two_extras_or_two_bounds_reaches_the_resolver_whole() -> None:
    argv = ["run", "--with", "requests[socks,security]>=2,<3,nvidia-nvtx", "x.py"]
    req = parse.request_for(parse.Invocation("uv", argv), ".")
    assert req.specs == ["requests[socks,security]>=2,<3", "nvidia-nvtx"]
