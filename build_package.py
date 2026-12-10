#!/usr/bin/env python3
"""
Cross-platform packaging script for SlopForge
Creates distributable packages for Windows, Mac, and Linux
"""

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
import platform
from typing import Tuple


def get_platform_info() -> Tuple[str, str]:
    """Get platform-specific information for packaging."""
    system = platform.system().lower()
    machine = platform.machine().lower()

    if system == "darwin":
        if machine in ["arm64", "aarch64"]:
            return "mac-arm64", "slopforge"
        else:
            return "mac-intel", "slopforge"
    elif system == "windows":
        return "windows", "slopforge.exe"
    elif system == "linux":
        return "linux", "slopforge"
    else:
        return f"{system}-{machine}", "slopforge"


def clean_build() -> bool:
    """Clean previous build artifacts."""
    print("🧹 Cleaning previous build artifacts...")

    dirs_to_clean = ["build", "dist", "__pycache__"]
    for dir_name in dirs_to_clean:
        if os.path.exists(dir_name):
            shutil.rmtree(dir_name)
            print(f"   Removed {dir_name}/")

    # Clean .pyc files
    for root, dirs, files in os.walk("."):
        for file in files:
            if file.endswith(".pyc"):
                os.remove(os.path.join(root, file))

    print("✅ Build artifacts cleaned!")
    return True


def build_executable() -> bool:
    """Build the standalone executable using PyInstaller."""
    print("🔨 Building standalone executable...")

    try:
        subprocess.run(
            [sys.executable, "-m", "PyInstaller", "--clean", "slopforge.spec"],
            check=True,
            capture_output=True,
            text=True,
        )

        print("✅ Executable built successfully!")
        return True

    except subprocess.CalledProcessError as e:
        print(f"❌ Build failed: {e}")
        print("STDOUT:", e.stdout)
        print("STDERR:", e.stderr)
        return False


def create_package() -> bool:
    """Create the final distribution package."""
    platform_name, exe_name = get_platform_info()
    package_name = f"slopforge-v1.0-{platform_name}"

    print(f"📦 Creating package: {package_name}...")

    # Create package directory
    package_dir = Path("packages") / package_name
    package_dir.mkdir(parents=True, exist_ok=True)

    # Copy executable
    exe_source = Path("dist") / exe_name
    exe_dest = package_dir / exe_name

    if exe_source.exists():
        shutil.copy2(exe_source, exe_dest)
        # Make executable on Unix-like systems
        if platform.system() != "Windows":
            os.chmod(exe_dest, 0o755)
        print(f"   ✅ Copied {exe_name}")
    else:
        print(f"   ❌ Executable not found: {exe_source}")
        return False

    # Copy documentation
    docs_to_copy = ["USAGE.md", "README.md"]
    for doc in docs_to_copy:
        if Path(doc).exists():
            shutil.copy2(doc, package_dir / doc)
            print(f"   ✅ Copied {doc}")

    # Create examples directory with sample files
    examples_dir = package_dir / "examples"
    examples_dir.mkdir(exist_ok=True)

    # Copy example OBJ files
    example_files = ["icosahedron.obj"]
    for example in example_files:
        if Path(example).exists():
            shutil.copy2(example, examples_dir / example)
            print(f"   ✅ Copied example: {example}")

    # Create output directory
    output_dir = package_dir / "output"
    output_dir.mkdir(exist_ok=True)
    print("   ✅ Created output/ directory")

    # Create simple README for the package
    package_readme = package_dir / "README.txt"
    with open(package_readme, "w", encoding="utf-8") as f:
        f.write(f"""SlopForge v1.0 - {platform_name}
=================================

Quick Start:
1. Open terminal/command prompt
2. Navigate to this directory
3. Run: ./{exe_name} -i examples/icosahedron.obj -s 0.1 -o test.craft
4. Check output/ folder for your KSP craft file!

For detailed usage instructions, see USAGE.md

Examples:
  ./{exe_name} -i your_mesh.obj -s 0.1 -o my_craft.craft
  ./{exe_name} -i ship.obj -s 0.05 --scale 2.0 -o big_ship.craft
  ./{exe_name} --help

Support: Created with ❤️ for the KSP community
""")
    print("   ✅ Created README.txt")

    # Create ZIP package
    zip_path = Path("packages") / f"{package_name}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
        for root, dirs, files in os.walk(package_dir):
            for file in files:
                file_path = Path(root) / file
                arc_path = file_path.relative_to(package_dir.parent)
                zipf.write(file_path, arc_path)

    print(f"📦 Package created: {zip_path}")
    print(f"📏 Package size: {zip_path.stat().st_size / 1024 / 1024:.1f} MB")

    return True


def main() -> None:
    """Main packaging workflow."""
    print("🚀 SlopForge Packaging Script")
    print("=" * 40)

    # Ensure we're in the right directory
    if not Path("slopforge.py").exists():
        print("❌ Error: Run this script from the SlopForge root directory")
        sys.exit(1)

    # Check if we're in a virtual environment
    if not hasattr(sys, "real_prefix") and not (
        hasattr(sys, "base_prefix") and sys.base_prefix != sys.prefix
    ):
        print(
            "⚠️  Warning: Not in a virtual environment. Make sure dependencies are installed."
        )

    # Workflow steps
    steps = [
        ("Cleaning build artifacts", clean_build),
        ("Building executable", build_executable),
        ("Creating package", create_package),
    ]

    for step_name, step_func in steps:
        print(f"\n{step_name}...")
        if not step_func():
            print(f"❌ Failed at step: {step_name}")
            sys.exit(1)

    print("\n🎉 Packaging complete!")
    print("\nNext steps:")
    print("1. Test the package on your platform")
    print("2. Build on other platforms (Windows/Mac/Linux)")
    print("3. Upload packages for distribution")


if __name__ == "__main__":
    main()
