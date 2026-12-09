#pkg update

pkg install git python3 rust libacl vim uv

#export ANDROID_API_LEVEL=24        # NOT $(getprop) — Termux targets API 24

#export RUSTFLAGS="-C link-arg=-lpython3.14"   # fix dlopen: PyLong_Type

ANDROID_API_LEVEL=24 RUSTFLAGS="-C link-arg=-lpython3.14" uv sync --no-dev --extra agent --no-build-isolation-package rpds-py --no-build-isolation-package jiter --extra agent --python 3.14
