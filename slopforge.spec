# -*- mode: python ; coding: utf-8 -*-

"""
PyInstaller spec file for SlopForge
Creates a standalone executable with all dependencies bundled
"""

import sys
from pathlib import Path

block_cipher = None

# Define the main script
main_script = 'slopforge.py'

# Data files to include
added_files = [
    ('tools/panel_frame.json', 'tools'),  # Configuration file
    ('USAGE.md', '.'),                    # User documentation
]

# Hidden imports for packages that PyInstaller might miss
hidden_imports = [
    'trimesh',
    'trimesh.repair',
    'trimesh.visual',
    'trimesh.exchange',
    'numpy',
    'json',
    'tempfile',
    'pathlib',
    'argparse',
    'dataclasses',
    'typing',
    'PIL',
    'PIL.Image',
    'Pillow',
]

a = Analysis(
    [main_script],
    pathex=[],
    binaries=[],
    datas=added_files,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Exclude unnecessary packages to reduce size
        'matplotlib',
        'tkinter',
        'PyQt5',
        'PyQt6',
        'IPython',
        'jupyter',
        'notebook',
        'scipy.stats',
        'scipy.sparse',
        'test',
        'tests',
        'unittest',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='slopforge',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,                    # Keep console for CLI tool
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,                       # Could add an icon later
)