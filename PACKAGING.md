# Building Distribution Packages

SlopForge uses PyInstaller to create standalone executables. You need to build on the target platform — a Mac build won't run on Windows, etc.

## Quick build (any platform)

```bash
pip install -r requirements.txt
pip install pyinstaller
python build_package.py
```

Output goes to `packages/slopforge-v1.0-{platform}.zip`.

## Platform notes

### Mac (M1/M2 or Intel)
Platform is auto-detected. Produces `slopforge-v1.0-mac-arm64.zip` or `slopforge-v1.0-mac-intel.zip`.

### Windows
Same as above, produces `slopforge-v1.0-windows.zip`.

### Linux
Same, produces `slopforge-v1.0-linux.zip`.

## What's in the package

```
slopforge (or slopforge.exe)
examples/cube.obj
output/
USAGE.md
README.md
```

## Package sizes

Around 25–35MB per platform — this is normal, it includes the Python runtime plus NumPy, trimesh, and friends.

## Distributing

Upload ZIPs to GitHub Releases (preferred), KSP Forums, or SpaceDock.

## Troubleshooting

**Build fails on import errors** — make sure you've run `pip install -r requirements.txt` and your virtualenv is active if using one.

**Permission error running on Mac/Linux** — the build script sets the executable bit, but if it's missing: `chmod +x slopforge`

**scipy.sparse warnings at runtime** — harmless, the tool falls back gracefully.
