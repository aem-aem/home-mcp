#pkg update

pkg install git python3 rust libacl vim uv python-cryptography

# cryptography comes from Termux (not compiled): the venv must be able to see system packages.
# An existing .venv made without this option must be deleted first: rm -rf .venv
uv venv --python 3.14 --system-site-packages --allow-existing

#export ANDROID_API_LEVEL=24        # NOT $(getprop) — Termux targets API 24

#export RUSTFLAGS="-C link-arg=-lpython3.14"   # fix dlopen: PyLong_Type

ANDROID_API_LEVEL=24 RUSTFLAGS="-C link-arg=-lpython3.14" uv sync --no-dev --extra agent --no-build-isolation-package rpds-py --no-build-isolation-package jiter --extra agent --python 3.14
