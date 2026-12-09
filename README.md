# Torque Measurements App

Windows GUI application for controlling the LinMot rotary and linear drives
(via `LinUDP.dll`), running the assembly/disassembly process, recording the
torque and position with the PseudoScope, and saving the results as CSV and PNG.

## Project structure

| File / folder | Purpose |
|---|---|
| `GUI.py` | Application entry point (tkinter GUI) |
| `process.py` | Assembly process logic used by the GUI |
| `main.py` | Command-line version of the process (optional) |
| `LinUDP_Commands.py` | Drive commands built on `LinUDP.dll` |
| `LinUDP_PseudoScope.py` | Continuous torque/position recording |
| `CSV_Graph.py` | Creates the torque/position graph from a CSV log |
| `sim_backend.py` | Simulated drives for testing without hardware (dev mode only) |
| `libs/LinUDP.dll` | LinMot communication library (bundled into the installer) |
| `ico/ypsn.ico` | Application icon |
| `installer.iss` | Inno Setup script that creates the installer |
| `.github/workflows/build-installer.yml` | CI pipeline that builds the installer |
| `requirements.txt` | Python dependencies |

## Running the program from source

Requirements: Windows, Python 3.12 or 3.13 (64-bit, or 32-bit if `LinUDP.dll` is
32-bit only).

```powershell
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python GUI.py
```

**Dev mode** (simulated drives and a "Show graph" button, no hardware needed):

```powershell
python GUI.py --dev
```

### Hardware setup

- The PC network adapter must be set to the host IP used by the app
  (default `192.168.1.3`).
- Rotary drive: `192.168.1.1`, linear drive: `192.168.1.2`.
- On first start Windows Firewall may ask to allow UDP traffic. Click **Allow**.

### Output files

Each run writes a CSV log and a PNG graph to the reports folder
(`REPORTS_DIR` in `process.py`). Files are named
`torque_log_YYYYMMDD_HHMMSS.csv` / `.png`.

## Creating the installation package

The package is built in two steps: **PyInstaller** bundles the app and Python
into a folder, then **Inno Setup** wraps that folder in a single `Setup.exe`.
The client needs to install nothing else (no Python, no libraries).

### Option A: build locally

Prerequisites:
- Python 3.12 or 3.13 with the venv from above
- [Inno Setup 6](https://jrsoftware.org/isinfo.php)

1. Install PyInstaller:
   ```powershell
   pip install pyinstaller
   ```
2. Build the app (PowerShell, one line):
   ```powershell
   pyinstaller --noconfirm --windowed --name TorqueMeasurementsApp --icon "ico\ypsn.ico" --add-data "ico\ypsn.ico;ico" --add-binary "libs\LinUDP.dll;libs" --hidden-import clr --collect-all pythonnet GUI.py
   ```
   Result: `dist\TorqueMeasurementsApp\TorqueMeasurementsApp.exe`.
   Test it before continuing.
3. Build the installer:
   ```powershell
   & "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" /DAppVersion=1.0.0 installer.iss
   ```
   (or open `installer.iss` in Inno Setup and press **Compile**).
   Result: `installer_output\TorqueMeasurementsApp_Setup.exe`.

Before building, delete old `build\` and `dist\` folders so nothing stale is packaged.

### Option B: build with the pipeline (GitHub Actions)

- **Manual run:** Actions tab -> *Build Windows installer* -> *Run workflow*.
  Download `TorqueMeasurementsApp_Setup` from the run's *Artifacts*.
- **Release:** push a version tag. The installer is built, stamped with that
  version and attached to a GitHub Release:
  ```powershell
  git tag v1.0.1
  git push origin v1.0.1
  ```

### Installing on the client PC

1. Run `TorqueMeasurementsApp_Setup.exe`.
2. Start **Torque Measurements App** from the Start Menu or desktop shortcut.

The installer needs no Python. The client PC needs Windows 10/11 (which includes
the .NET Framework used by `LinUDP.dll`) and a network connection to the drives.

## Release checklist

- Keep the same `AppId` in `installer.iss` for every version so installs upgrade cleanly.
- Test the installer on a clean PC/VM without Python.
- Unsigned installers show a Windows SmartScreen warning ("More info" -> "Run anyway").
  A code-signing certificate removes it.

## Troubleshooting

| Problem | Fix |
|---|---|
| "Bad image format" when loading `LinUDP.dll` | Python and the DLL bitness differ. Use 32-bit Python if the DLL is x86-only. |
| `clr` / `Python.Runtime` error in the built app | Rebuild with `--collect-all pythonnet`; use Python 3.12/3.13 instead of 3.14. |
| App does not start after install | Rebuild without `--windowed` to see the error in a console. |
| No connection to drives | Check the PC IP (`192.168.1.3`), cabling and firewall. |
| Icon not updated | Windows icon cache: rename the exe or restart Explorer. |

## Notes

- Check that the LinMot license allows redistributing `LinUDP.dll`.
- Do not commit generated folders (`build/`, `dist/`, `installer_output/`, `reports/`).
