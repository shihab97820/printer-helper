# Printer Helper

Small Windows 10/11 (64-bit) tray app for office use: plug in a USB printer, confirm, and it finds the driver, installs it, adds the printer and makes it the default.

- **Download:** `https://github.com/shihab97820/printer-helper/releases/latest/download/PrinterHelper-Setup.exe`
- **Driver lookup order:** Windows driver store → saved `drivers\` folder → Windows Update → Microsoft Update Catalog → manufacturer link (`sources.json`).
- **Tray menu:** printers (click = default), Find Network Printers, Share Printer, Fix Printer, Clear Print Queue, Clean Up Printers, Print Test Page, Backup Drivers, Open Driver Folder, View Log, Check for Updates, Exit.
- **Popups:** Bangla. Status alerts for paper out / jam / cover open / toner.
- **Pendrive:** Backup Drivers writes a `drivers` folder next to PrinterHelper-Setup.exe; the installer copies it in automatically.
- **One installer** for 64-bit and 32-bit Windows 10/11.
- **Log:** `C:\ProgramData\PrinterHelper\PrinterHelper.log`
- **Auto-update:** checks the latest GitHub release at start and daily.

## Build

```powershell
.\build.ps1            # builds dist\PrinterHelper-Setup.exe
.\build.ps1 -Publish   # also replaces the GitHub release
```

Needs Python 3.12 (64-bit and 32-bit, via the `py` launcher; build.ps1 installs them if missing) and Inno Setup 6. Bump `ph/__init__.py` version before each release.
