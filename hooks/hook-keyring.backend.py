"""Collect keyring backend entry points for frozen desktop builds."""
from PyInstaller.utils.hooks import collect_entry_point

datas, hiddenimports = collect_entry_point("keyring.backends")
