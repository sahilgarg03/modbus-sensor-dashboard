"""
PyInstaller Build Configuration for ESP Wi-Fi Configurator
Produces a single standalone .exe for Windows.
"""

import os
import subprocess
import sys


def build_executable():
    print("=" * 60)
    print("  Building Standalone Windows Executable (.exe)")
    print("=" * 60)

    # Check if pyinstaller is installed
    try:
        import PyInstaller
        print("[*] PyInstaller is detected.")
    except ImportError:
        print("[*] PyInstaller not found. Installing PyInstaller via pip...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--name=ESP_WiFi_Configurator",
        "--onefile",
        "--noconsole",  # Hide command prompt window for clean GUI experience
        "--clean",
        "gui_app.py"
    ]

    print(f"[*] Running PyInstaller build command: {' '.join(cmd)}")
    subprocess.check_call(cmd)

    dist_dir = os.path.join(os.getcwd(), "dist")
    exe_path = os.path.join(dist_dir, "ESP_WiFi_Configurator.exe")
    print("=" * 60)
    print(f"[✓] BUILD SUCCESSFUL!")
    print(f"Standalone executable created at: {exe_path}")
    print("You can distribute this .exe directly to any Windows PC without needing Python installed.")
    print("=" * 60)


if __name__ == "__main__":
    build_executable()
