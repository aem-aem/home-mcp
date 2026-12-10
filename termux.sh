#pkg update

pkg install git python3 rust libacl vim uv python-cryptography

# cryptography comes from Termux (not compiled): the venv must be able to see system packages.
# An existing .venv made without this option must be deleted first: rm -rf .venv
uv venv --system-site-packages --allow-existing

#export ANDROID_API_LEVEL=24        # NOT $(getprop) — Termux targets API 24

#export RUSTFLAGS="-C link-arg=-lpython3.14"   # fix dlopen: PyLong_Type

ANDROID_API_LEVEL=24 RUSTFLAGS="-C link-arg=-lpython3.14" uv sync --compile-bytecode --no-build-isolation-package rpds-py --no-build-isolation-package jiter

# --compile-bytecode: the .pyc files are written now, so that the first launch does not compile
# every module of every server (several seconds on a phone).
# To launch the agent, skip `uv run` (it checks the project every time):
#   .venv/bin/home-chat          or          uv run --no-sync home-chat
echo "Installation terminée. Lancer : .venv/bin/home-chat"
