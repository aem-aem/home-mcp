pkg update

pkg install git python3 rust libacl vim uv

export ANDROID_API_LEVEL=24        # NOT $(getprop) — Termux targets API 24

export RUSTFLAGS="-C link-arg=-lpython3.14"   # fix dlopen: PyLong_Type

uv pip install pydantic-core==2.50.5 --index-url https://termux-user-repository.github.io/pypi/

uv sync --no-dev --extra agent --no-build-isolation-package rpds-py
