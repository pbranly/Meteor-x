# METEOR-X — community fork

This repository is a **fork of [Stephan's METEOR-X](https://github.com/fubarzi/Meteor-x)** (9H2WB / F5OWB).
It is maintained independently at [pbranly/Meteor-x](https://github.com/pbranly/Meteor-x).
The fork adds SoapySDR reception, more receiver controls, a configuration editor
and additional Linux packaging. Upstream remains the source of the original
application and retains its authorship.

METEOR-X is a desktop receiver and decoder for Meteor-M LRPT weather satellite
imagery. It combines SDR reception, satellite tracking, image decoding and
display in a Python / Qt application.

## What differs from upstream

The comparison below uses the upstream **2027, build 2026.12.28.14** full source
archive as the imported baseline. Later upstream changes are outside this
comparison. The existing native receiver and image-processing features remain
part of the application.

### Receivers and reception

- **SoapySDR support.** Discover and open receivers through installed SoapySDR
  modules, including devices such as BladeRF, USRP and SoapyRemote when their
  modules and hardware are available. Native RTL-SDR, SDRplay, HackRF, Airspy,
  LimeSDR and PlutoSDR paths remain available. Native devices are normally
  omitted from the Soapy list to avoid duplicates; `soapy_list_native` or
  explicit device arguments can expose them.
- **Configurable Soapy devices.** Set device arguments, sample rate, antenna,
  bandwidth, overall gain, named gain stages, AGC and driver-specific settings.
  Settings include module selection and remote-device arguments. The receiver
  reports available gain stages and ranges; sample rate and gain are adjusted
  to the device's reported capabilities where applicable.
  Device opening can retry with a less specific driver selection, so check
  the log when several receivers of the same type are connected.
- **Separate Soapy worker.** Device enumeration and streaming run in a child
  process. A failing native module can end that worker without necessarily
  closing the desktop application. The worker can restrict loaded modules,
  report driver errors and stream overflows, and log signal level, peak and
  invalid or zero samples. Explicit module selection is available through
  `soapy_modules`.
- **Receiver profiles and calibration.** Soapy device identity, connection
  arguments and receiver settings are included in per-receiver profiles.
  Calibration keys include Soapy gain stages, antenna and sample rate.
- **Linux RTL-SDR discovery.** The library search also recognizes
  `librtlsdr.so.2` alongside the previous library names.

### Gain controls and interface

For SDRplay receivers, **Automatic LNA using SNR** starts at LNA state 4
(or the closest supported state). During satellite reception it compares
neighbouring states using two-second measurements and keeps improvements of
at least 0.5 dB. It returns to the initial state after five seconds without
signal. The display shows the current state and the best measured SNR.
The receiver's IF AGC remains a separate setting. Disable automatic LNA
to use the manual LNA slider. The same control is available through
SoapySDR when the SDRplay driver exposes its RFGR stage.

- **SDRplay AGC control.** The receiver panel exposes an AGC checkbox for
  native SDRplay and SDRplay through SoapySDR. It can be switched during
  reception. With AGC active, IF reduction is controlled automatically while
  LNA state remains manual. Turning AGC off restores the manual settings.
- **Live gain changes.** SDRplay IF/LNA changes avoid resending unchanged
  values. Soapy gain stages are constrained to reported ranges and read back
  when supported. Rapid gain updates are combined so that the newest values
  are applied without a long queue of obsolete commands.
- **Editable gain fields.** Gain sliders now have synchronized numeric fields
  with keyboard, wheel and up/down controls for precise entry. Gain changes
  are saved after a short pause and can be applied while receiving.
- **All parameters window.** Open **Settings → All parameters…** or press
  **Ctrl+,** to edit configuration values in one table. Search names, values
  and descriptions, filter changed values, inspect defaults, reset selected
  values and open the active INI file. The editor checks basic numeric,
  Boolean and listed-choice values before saving. Satellite entries retain
  their separate format and are excluded from this table.
- **Localized controls.** The new settings window is available in English,
  French, Italian, Spanish, German and Portuguese. SoapySDR and AGC labels
  were added to the existing interface translations.

### Pass selection and image display

- The satellite selector offers METEOR-M2 3, METEOR-M2 4, or both. When predicted reception windows overlap, automatic scheduling keeps the pass with the highest maximum elevation. Manual reception remains available separately.
- Upcoming passes refresh while the application is open, and expired passes disappear from the list.
- Receiver controls and live signal plots have a resizable divider. The waterfall stays visible below the controls, which can scroll independently.
- **Enhance** offers 0°, 90°, 180° and 270° rotation. Map labels are drawn horizontally in the displayed orientation.
- Rotation is applied to the displayed image after its automatic north-up orientation. Select 0° to keep that orientation.
- The audio button enables a live FM-discriminator monitor of the selected channel. LRPT is a digital signal, so the monitor sounds like noise rather than speech. Windows uses the default sound output. Linux requires `paplay` or `aplay` and uses the default output. Audio errors are shown in the application.
- Banner visibility and size, station callsign visibility and size, and coastline thickness can be adjusted in the image settings. Coastline colour remains independently configurable.

### Packages and releases

- **Manual GitHub Actions release.** The **Build Windows and Linux packages**
  workflow asks for a three-part numeric version, builds the Windows installer
  and Linux package, creates a version tag and publishes a release. The source
  ZIP is generated from the versioned tag commit and attached to the release.
  The selected branch is left unchanged.
- **Direct package downloads.** The workflow uploads the Windows `.exe` and
  Linux `.deb` artifacts without wrapping them in an additional ZIP. Release
  assets include both packages and a separate `Source.zip`.
- **Version reminder.** The workflow form contains a link to the latest
  release and a version hint. Its hint is static. The run summary reports the
  current latest release. For a live reminder before entering a version, run
  `packaging/request-release.ps1` with GitHub CLI (`gh`) installed.
- **Windows installer builds.** The CI packaging script stages the libraries
  present in the repository. RTL-SDR and Zadig binaries are optional in the
  installer specification when absent from the source tree.
- **Two Linux packaging options.** The workflow builds a PyInstaller-based
  amd64 `.deb`. A separate `packaging/linux-system-python/` recipe builds an
  architecture-independent `.deb` that creates a virtual environment using
  the distribution's Python. This second variant is intended for SoapySDR.
  Both packages use the name `meteor-x`; install only one at a time.
- **Linux diagnostics.** The system-Python package includes
  `meteor-x-soapy-check` to report SoapySDR device and module discovery
  details. Its installation downloads Python dependencies from PyPI.
- **Automated tests.** The fork adds a fake SoapySDR implementation and
  tests for device identification, worker behavior, gain/AGC handling and
  the settings editor without requiring a physical receiver.

## Downloads

See the [latest release](https://github.com/pbranly/Meteor-x/releases/latest)
for the published Windows installer, Linux package and source ZIP. Earlier
releases retain their original code and files. The
[Actions page](https://github.com/pbranly/Meteor-x/actions) shows build runs.

**Important for SoapySDR:** the PyInstaller application does not use the
system's SoapySDR bindings. Use the source tree or the system-Python Debian
package for SoapySDR. The latter is built separately and is not included by
the current release workflow. Native receiver support depends on the
appropriate libraries and vendor runtimes being installed.

## Run from source

Use Python 3.12 and install the dependencies from
[`requirements-build.txt`](requirements-build.txt).

On Linux

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-build.txt
python meteor_x_main.py
```

For SoapySDR on a compatible Debian/Ubuntu distribution, install
`python3-soapysdr`, `soapysdr-tools` and the module for your receiver. Use a
virtual environment based on the distribution's Python so its bindings
match the interpreter. Select **SoapySDR** in the receiver panel and enter
device arguments if needed. The worker also searches the distribution's
Python package directories.

On Windows, with Python 3.12 installed

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe meteor_x_main.py
```

If no configuration exists, the application creates `meteorx.ini` on first
launch. Set the station coordinates and
callsign before scheduling passes. Receiver settings and other preferences
can be edited in the application or in the INI file. See
[`TUTORIAL.md`](TUTORIAL.md) for reception and image-viewing instructions.

## Linux system-Python package

On a compatible Debian/Ubuntu build host

```sh
sh packaging/linux-system-python/build-deb.sh
sudo apt install ./meteor-x_*_all.deb
```

The package requires Python 3.12 or later and Internet access during
installation. Install the SoapySDR bindings and the module for your receiver
as needed. For example, `meteor-x-soapy-check driver=sdrplay` prints
diagnostic information. See
[`packaging/linux-system-python/README.md`](packaging/linux-system-python/README.md).

## Build and publish

In **Actions → Build Windows and Linux packages → Run workflow**, select
`main` and enter a new version such as `2027.1.0` without the leading `v`.
The workflow rejects an existing tag. The release tag points to a commit
with the requested version and UTC build number.

To see the latest release before entering the version, run
`./packaging/request-release.ps1` from PowerShell in a local checkout.
The helper requires `gh` and launches the workflow after the prompt.
See [packaging instructions](packaging/README.md) for build details and
distribution limitations.

## Attribution and license

The original METEOR-X application is copyright © 2026 Stephan, 9H2WB / F5OWB
and distributed under **GNU GPL version 3**. See [LICENSE](LICENSE) and
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the license text,
third-party components and data attribution. The fork is independently
maintained and does not imply endorsement by the upstream author.
