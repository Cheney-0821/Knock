# SPDX-License-Identifier: GPL-3.0-only
"""Keep LGPL-3.0 pystray modules replaceable in the onedir distribution."""

# PyInstaller otherwise embeds pystray's bytecode in the executable's PYZ.
module_collection_mode = 'py'
