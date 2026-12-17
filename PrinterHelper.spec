# PyInstaller spec (onedir). Build: .\build.ps1
a = Analysis(
    ['main.py'],
    pathex=['.'],
    datas=[('assets/printer.ico', 'assets')],
    hiddenimports=['pystray._win32', 'win32timezone', 'pythoncom', 'pywintypes', 'wmi', 'win32print'],
    excludes=['matplotlib', 'numpy'],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='PrinterHelper', console=False,
          icon='assets/printer.ico', upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name='PrinterHelper', upx=False)
