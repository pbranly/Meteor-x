# METEOR-X 2027 source

Windows and Linux packages can be built from the **Actions** tab. See
[package build instructions](packaging/README.md) for downloads and limitations.

**Bias-T control:** The checkbox now saves the selected receiver profile and,
for RTL-SDR, Airspy and HackRF, switches antenna power during an active
reception. The RTL-SDR driver result is checked; a rejected command restores
the checkbox and shows the error. With the receiver stopped, the selection
applies when the next reception starts. Antenna power is turned off when the
receiver stops. SDRplay Bias-T changes apply on the next reception.

**Raw IQ replay:** Tick **Save raw IQ for replay** in the Satellite panel before
starting a pass (or before automatic scheduling arms it). METEOR-X saves the
pre-DSP SDR stream as 16-bit SigMF `.sigmf-data` and `.sigmf-meta` files beside the
pass products. Choose **Replay IQ…** in the Received image toolbar to run that recording through the
normal LRPT decoder and save a new `.cadu` and image products. Stop any live
reception first. The default is off because `ci16_le` uses four bytes per
complex sample: about 4.8 MB/s, or 4.3 GB for 15 minutes at 1.2 MS/s.
The metadata includes the recorded station position for Doppler replay; keep
the IQ pair private if the position is private. Replay never overwrites the
original recording.
During replay, the world tracker follows the recorded satellite position and
clock, then returns to live tracking when decoding finishes. The saved TLE and
station position are required to draw the recorded path accurately.
Classic green is the only interface look. The flat world tracker shows M2-3's
range ring in yellow and M2-4's in blue when they are out of range. A ring turns
red when its satellite is in range without image packets, and green while
receiving image packets from that satellite.
M2-3's plotted track is yellow and M2-4's is blue. The app plays a bundled
alert sound when either satellite rises above your home station's horizon or
an IQ replay begins.
It stays silent when the app starts with a satellite already in range.
The previous theme and day/night settings are reset to Classic green when the
app starts; station and receiver settings are preserved.

The Received image **View** dropdown includes **Night IR (Channel 4)** for
passes carrying channels 1, 2, and 4. It uses channel 4 infrared data because
channels 1 and 2 need daylight. A recording with only channels 1, 2, and 3
cannot show a night infrared picture.
The live viewer and saved-CADU viewer select Night IR automatically when the
visible signal is near the night noise floor; the View dropdown can still be
changed manually.

The Received image Enhancements menu has a **Pass watermark** checkbox. When
enabled, saved per-pass channel, RGB, and enhanced PNGs show a 40%-opaque
station/pass plaque centred over the bottom of the image. It uses the recorded
satellite, pass details, and received channels, plus the callsign and location
in `meteorx.ini`.
The clean internal image used to assemble daily mosaics is never stamped.

The empty Received image panel now draws a globe centred on the station
coordinates in the active `meteorx.ini`. Its marker follows the station
anywhere in the world, and the label uses the configured town, nearby town,
or callsign. The satellite, QFH antenna, SDRs, and downlink prompt remain visible.

The installer and portable package now include the Windows x64 libraries for
Airspy Mini / R2 and HackRF One. Receiver detection uses these bundled libraries
when no custom library folder is configured. The existing gain, Bias-T and
per-receiver profile controls apply to both devices.

The empty Received Image panel shows a larger satellite-to-QFH illustration
with a station-centred globe, Airspy Mini and RTL-SDR while retaining its downlink prompt. The
tracker's next-pass line and peak marker, plus the Next passes summary and every
table row, follow the satellite colour: yellow for M2-3 and blue for M2-4.

This is the Python source for build 2026.12.20.6. Opening a saved CADU now
shows decode progress, reuses existing decoded products, and prepares the
full-size view without blocking the window. The RF spectrum now shows a
blue-to-red power trace with a faint colour fill under the signal; the floor
slider and frequency markers work as before. The Image enhancements
dialog now includes **City text size**. It changes city labels and the home
callsign in the preview, and saves `recording/map_text_scale` in `meteorx.ini`.
The same setting is used for received images and daily mosaics.
City labels now use larger smooth bold text without a dark box or outline
when a full pass is fitted into the Received image panel.
Composite Enhancements has a separate city size control from 1 to 10. Level 1
uses the smallest labels, and daily composites use the saved composite setting.

The **Edit > Crop displayed image…** command exports a crop with its pass plaque
and displays the result in the Received image panel. The source picture stays
available on disk.
When cropping a Precipitation view, the relative colour key appears
in the crop selector and is redrawn on the exported crop.

The **View** dropdown includes **Precipitation**. Its on-image bar uses a
SatDump-inspired cloud display: neutral gray and white, then green, yellow,
red, and dark tones for stronger relative image features. This is a visual
cloud proxy, not a rainfall measurement.
It also includes **Snow/Ice Contrast (Experimental)** for daylight LRPT passes
with channels 1, 2 and 3. Cyan marks possible snow or ice; ice clouds can produce
similar colours. Channel 4 is not used because its daytime thermal and reflected
signals made the result unreliable on a test pass.

Received-image and composite enhancement selections are saved separately in
`meteorx.ini` and restored when the app starts. The existing `data/window.json`
preferences are used when upgrading. Switching to a composite view that cannot
use infrared enhancement temporarily skips it without clearing the selection.

The View menu also includes MSU-MR 421 False Color, Vegetation Contrast
(Relative), and 3.9 µm Colour Palette (Relative). These display products use
only channels received in a pass. The vegetation and shortwave colour views
are visual comparisons, not calibrated measurements.

Received images offer every three-channel RGB ordering supported by the channels
in the pass. Daily composites offer those orderings and every named product that
their stored channels can render. Nighttime channel 4 composites also offer the
shortwave, precipitation proxy, and MCIR views when their source and map data
are available.
For live decodes and opened CADU files, the Received image View menu greys out
RGB recipes, products, and individual channels that cannot use the transmitted
channels. RGB 123 stays listed and is available only when channel 3 was sent.

The weather header shows the town, region, and country beside the temperature.
It refreshes local weather every 10 minutes and at startup, switching between
day and night imagery using the weather service's day/night flag. By default,
the temperature is an Open-Meteo model estimate. Set `[weather] bom_observation`
in `meteorx.ini` to a nearby BOM station feed code to show its measured
temperature, station name, and local observation time instead. An unavailable
or stale observation falls back to the labeled model estimate. When BOM also
reports sky or wind, the header uses those observations rather than the model
estimate. Realistic condition artwork shows sun, moon, cloud, rain, snow, or hail.
It uses the nearest populated place to the station coordinates in
`meteorx.ini`. A place more than 25 km away is prefixed with `Near`. The optional
`station/town` INI value overrides the town name; blank uses the nearby place.
The lookup uses bundled GeoNames data and does not require a geocoding request.

TLEs refresh when the cache reaches its configured age, including while the app
stays open. An older downloaded TLE cannot replace a newer cached one. In a
read-only install folder, the app copies the bundled INI to
`%LOCALAPPDATA%\MeteorRX\meteorx.ini` on first run. An existing `meteorrx.ini`
is copied to the new name so its settings are preserved. The status-bar tooltip and
startup log identify the active INI path.

Each successful live pass or saved CADU decode now writes a readable decode
report in `Documents/MeteorRX/Measurements`. The report records available
frame and packet counts, channels, pass details, and the saved products path.
It is separate from the signal-generator calibration reports in that folder.
Measurement `.txt` reports can be selected from Open `.cadu` or through the
Calibrate menu and are opened in Notepad.

**Calibrate > Auto calibrate signal level** measures an idle noise baseline for
the connected receiver, selected gain and preamp state. Leave the antenna
connected and run it between passes. The saved value is a relative dBFS
reference, not an absolute dBm calibration. The Calibrate menu also retains
the signal-generator procedure for absolute receiver and preamp calibration.

`meteor_x_main.py` is the entry point. `METEOR-X.spec` is the full PyInstaller
build specification, with Python requirements in `requirements-build.txt`.

The Windows build uses a PyInstaller application folder. Run
`build_installer.ps1` to build the app and installer, then
`tools/package_clean_portable.py` for the portable ZIP. Sign public releases
with a trusted publisher certificate using the script's `-SignTool` and
`-CertificateThumbprint` parameters. `patch_frozen_station.py` is an older
one-file archive utility and is not part of this build.

The public source archive includes the application code and assets used by the
portable app and installer. Station settings and local receiver data are not
included.
