pkg update

pkg install git python3 rust libacl vim uv

uv venv --python 3.14

export ANDROID_API_LEVEL=24        # NOT $(getprop) — Termux targets API 24

export RUSTFLAGS="-C link-arg=-lpython3.14"   # fix dlopen: PyLong_Type

uv pip install pydantic-core==2.50.2 --index-url https://termux-user-repository.github.io/pypi/

uv sync --no-dev --extra agent --no-build-isolation-package rpds-py --no-build-isolation-package jiter --extra agent --python 3.14
