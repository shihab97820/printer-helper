# Printer Helper

Small Windows 10/11 (64-bit) tray app for office use: plug in a USB printer, confirm, and it finds the driver, installs it, adds the printer and makes it the default.

- **Download:** `https://github.com/shihab97820/printer-helper/releases/latest/download/PrinterHelper-Setup.exe`
- **Driver lookup order:** Windows driver store → saved `drivers\` folder → Windows Update → Microsoft Update Catalog → manufacturer link (`sources.json`).
- **Tray menu:** printers (click = default), Fix Printer, Print Test Page, Open Driver Folder, View Log, Check for Updates, Exit.
- **Log:** `C:\ProgramData\PrinterHelper\PrinterHelper.log`
- **Auto-update:** checks the latest GitHub release at start and daily.

## Build

```powershell
.\build.ps1            # builds dist\PrinterHelper-Setup.exe
.\build.ps1 -Publish   # also replaces the GitHub release
```

Needs Python 3.12 and Inno Setup 6. Bump `ph/__init__.py` version before each release.
