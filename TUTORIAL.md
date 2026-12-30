# METEOR-X Overdrive: Windows setup and first reception

This guide covers METEOR-X 2027, build 2026.12.28.14, for Windows 64-bit. It receives and decodes Meteor-M LRPT imagery with a supported SDR. The installer and portable build bundle the RTL-SDR Blog V3/V4, Airspy Mini / R2, and HackRF One host libraries.

The clean portable ZIP opens in Classic green with blank station details. The flat world tracker shows M2-3's range ring in yellow and M2-4's in blue when out of range; either turns red when in range without image packets and green while receiving packets. Raw IQ replay follows the saved recording clock and orbit on the tracker, using recorded elevation and packet activity for those colours. Once replay ends, the tracker returns to the live positions. The IQ file needs its saved TLE and station details for an accurate replay path. The receiver, imagery, demodulator, spectrum, telemetry, and pass schedule remain available. Window and panel positions are saved for the next startup.

M2-3's plotted track is yellow and M2-4's is blue. A short alert sound plays once
when either satellite crosses above your home station's horizon, and when an IQ
replay begins. Starting the app while a satellite is already in range does not
sound a live arrival alert.

The header shows USRadioguy's published LRPT transmitter status and the channels
listed as transmitting for M2-3 and M2-4. Their names stay yellow and blue,
respectively. The header checks the report at startup and every six hours while
the app is open, and shows when the last check succeeded. This published report
is not live satellite telemetry; if the site cannot be reached, the header says
the check failed or the status is unavailable.

## 1. Download and install

- **Installer:** Download the `Setup-win64.exe` asset from the release and run it. An existing `meteorrx.ini` is copied to `meteorx.ini` during an upgrade.
- **Portable:** Download the `Portable-win64.zip` asset, extract the **whole** `METEOR-X Clean` folder to a writable location, and run `METEOR-X.exe` there. Keep the `_internal` and `drivers` folders beside the EXE.


If Windows has no WinUSB driver for your RTL-SDR, open **Drivers > Install the WinUSB USB driver** in METEOR-X and use Zadig for the correct RTL-SDR device. Do not replace a driver for another device. The app includes the RTL-SDR Blog DLL; **Drivers > RTL-SDR driver diagnostics** shows which DLL it loaded.

### If security software blocks the download

Use the release's published SHA-256 checksum to verify the installer or portable ZIP after downloading. If the browser or antivirus blocks the file before it can be saved, record the product name, detection name, and file name, then report them to the project maintainer. Do not disable antivirus protection to install the app. The maintainer can submit the exact release file to the antivirus vendor for review. For Microsoft Defender or SmartScreen, use [Microsoft's developer file submission portal](https://www.microsoft.com/en-us/wdsi/filesubmission). A checksum confirms the downloaded bytes match the release; it does not prove that a file is safe.

The Windows installer and app should be signed with a trusted publisher certificate for public releases. The build script accepts `-SignTool` and `-CertificateThumbprint` and verifies both signatures. An unsigned build can still trigger warnings or false positives.

## 2. Set your station

Close METEOR-X, then edit `meteorx.ini` beside the EXE. Under `[station]`, replace the placeholder `latitude`, `longitude`, `altitude_m`, and `callsign` values with your own. Latitude and longitude are decimal degrees; altitude is metres. Leave `town` blank to show the nearest town from those coordinates, or enter a town name to override it. Save the file and reopen the app. The globe in the empty Received image panel centres on these coordinates and marks your station; its label uses `town` when set, otherwise the nearest town or your callsign.

If the install folder is read-only, METEOR-X uses `%LOCALAPPDATA%\MeteorRX\meteorx.ini` instead. Hover over the status bar to see which INI is active, then edit that file. Older `meteorrx.ini` settings are copied to the new file on first run.

The supplied defaults contain `latitude = 0`, `longitude = 0`, and `callsign = GROUND STATION` only as examples. The default image output folder is `Documents\MeteorRX`.

The weather header uses these coordinates to update local conditions at startup
and every 10 minutes. The temperature is an Open-Meteo model estimate unless
`[weather] bom_observation` names a nearby Bureau of Meteorology feed code.
When set, the header uses the station's recent observed temperature, sky and
wind where those values are available, along with the station and time. Missing
observations use a labeled Open-Meteo estimate; a reading over 75 minutes old
also falls back to the estimate. Artwork changes with the observed sky when
available and the reported day/night state. The tracker shares the receiver's
TLE cache, which is refreshed by the receiver at the configured interval.


## 3. Connect and configure the receiver

Connect the antenna and SDR, then use **Detect** in METEOR-X to select the receiver. Choose a suitable gain for your antenna setup. The package defaults to automatic RTL gain and **Bias-T off**. Enable Bias-T only if your connected preamp needs power from the SDR and is rated for it. Your saved receiver settings may differ from the package defaults.

The **Bias-T (LNA)** checkbox saves a setting for the selected receiver profile.
When stopped, it takes effect on the next reception; antenna power is off
while stopped. For RTL-SDR, Airspy and HackRF you can switch it during a
reception. METEOR-X reports whether the driver accepted the command and
restores the checkbox if the driver rejected it. SDRplay changes take effect
on the next reception. If you have multiple dongles, select the profile of
the one feeding your antenna before starting.

For **Airspy Mini**, connect it, press **Detect**, and select the Airspy profile. The supplied 3 MS/s rate and sensitivity gain 10 are starting points. For **HackRF One**, install its WinUSB USB driver if Windows has not already done so, then press **Detect** and select the HackRF profile. The bundled library runs it at 2.4 MS/s by default.

The included example tuner centre is 137.500 MHz, keeping 137.900 MHz clear of the tuner centre spike. Check the active satellite and frequency before a pass; frequencies and operating modes can change. Keep TLE data current so the pass predictions are useful.

## 4. Receive a pass

Select a predicted Meteor-M pass and press **Start**. The RF spectrum shows all received energy, including local interference. The Signal light requires a candidate LRPT carrier while the satellite is above the horizon; decoding begins when the Viterbi and frame indicators lock. A tall spectrum trace alone does not guarantee a picture. If those indicators stay dark during a pass, check the antenna and preamp connections, receiver selection, gain, Bias-T, and frequency.

For automatically scheduled passes, a satellite entry set to `auto` in the INI
uses the Mode chosen in the app (`[decoder] mode`). A satellite entry fixed at
`72k` or `80k` keeps that explicit mode. An SDR sample-drop warning reports an
interruption in the sample stream, which can also happen while the app is
rendering images or composites; it does not measure your PC's overall capacity.

The Received image pane automatically scales a picture down to show the whole image as it grows or when the pane is resized. Use the mouse wheel to inspect details; **Fit** restores the whole-image view. The saved image retains its original resolution.

Choose **Precipitation** in the View list for a SatDump-inspired cloud display
using gray, white, green, yellow, red, and dark tones. Its colour key represents
relative image features; it does not measure rainfall.

With a 1.2 MS/s receiver tuned for the 137.900 MHz downlink, set `center_mhz` to `137.500` in the active receiver profile to keep the downlink away from the tuner's centre-frequency DC spur.

Automatic scheduling is **off** in the supplied settings. Enable it in the app's configuration when you want unattended passes, and leave the app and receiver running. After a pass, look in the output folder for saved images and `.cadu` data.

For a night pass that carries channels **1, 2, and 4**, choose **Night IR (Channel 4)** in the Received image **View** dropdown. It shows the infrared information from channel 4; channels 1 and 2 are visible-light channels and are dark at night. If a pass carries only channels 1, 2, and 3, no night infrared picture is available from that recording.

## Record and replay raw IQ

Before a pass, tick **Save raw IQ for replay** in the Satellite panel. The
setting applies from the next reception. METEOR-X writes a `.sigmf-data` file
and its `.sigmf-meta` companion in the pass folder, starting with the first SDR
block. At 1.2 MS/s the file grows by about 4.8 MB/s; allow roughly 4.3 GB for a
15-minute pass. The default is off. The metadata contains the station position
used for Doppler correction, so review it before sharing a recording.

After the pass, choose **Replay IQ…** in the Received image toolbar. Select
either SigMF file. The demodulator and spectrum show replay progress, and decoded
CADUs and images are saved in a new reception folder. The selected LRPT mode
and current decoder settings are used, so you can change them before replay.
Stop a live reception before opening an IQ file. **Stop** also ends a replay.

Raw `cf32` IQ is not supported in this build.

## Pass watermark

In the Received image panel, select **Enhance…** and tick **Pass watermark** to
show the translucent station/pass plaque on the image and on saved per-pass
PNGs. Untick it to save images without the plaque. The choice is stored as
`recording/pass_watermark` in `meteorx.ini`; it applies to future saved passes
and CADU replays. Daily mosaics use clean source images and are not stamped.

## Crop an image

Open or receive an image, then choose **Edit > Crop displayed image…**. Drag a
rectangle over the image; the mouse wheel zooms for accurate selection. Select
at least 320 × 320 pixels, then choose **Crop and save PNG…**. The cropped PNG
gets a fresh translucent station/pass watermark at its bottom and appears in
the Received image panel. The source image remains available.

## Composite city names

Open a composite, select **Enhance…**, and set **Town name size** from 1 to 10.
Level 1 is the smallest. This setting is saved separately from the Received
image city size and is used for future daily composite rebuilds.

## Automatic signal calibration

With a receiver detected and no pass running, choose **Calibrate > Auto
calibrate signal level**. Leave the antenna and preamp connected in their
normal setup, and run the action between passes. METEOR-X saves an idle noise
baseline for that receiver and its current gain and preamp state. The receiver
panel shows the relative baseline; the S-meter tooltip compares current noise
with it. This does not produce absolute dBm or correct USB sample loss. For
absolute dBm, use **Calibrate > Absolute calibration with signal generator**.

## Image repair in this build

Build 2026.12.10.1 adds a second repair pass for overlapping gaps in the two visible image channels. It can reduce a broad black band caused by missing packets. Repaired pixels are estimates and can show streaking; the original `.cadu` capture remains the source for exact reprocessing. This repair cannot restore data that was never received.

## Checksums

The release notes list SHA-256 checksums for the installer, portable ZIP, and source ZIP. In PowerShell, run `Get-FileHash -Algorithm SHA256 .\<downloaded-file>` and compare the result before installing.

See the package's `LICENSE`, `THIRD_PARTY_NOTICES.md`, and driver `SOURCE.txt` files for licensing and attribution.
