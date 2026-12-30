Drivers bundled with MeteorRX
=============================
rtlsdr\rtlsdr.dll   RTL-SDR Blog driver library v1.3.6 (x64, official release, libusb built in,
                    supports RTL-SDR Blog V4, V3 and generic RTL2832U dongles). GPL-2.0+.
zadig\zadig.exe     Zadig 2.9 - installs the WinUSB USB driver (digitally signed by Akeo Consulting). GPL-3.0.
                    Started from MeteorRX: menu Drivers > Install the WinUSB USB driver.
airspy\*.dll       Airspy Mini / R2 host library and dependencies (x64). See airspy\SOURCE.txt.
hackrf\*.dll       HackRF One host library and dependencies (x64). See hackrf\SOURCE.txt.

The build verifies every driver library by SHA-256. See the SOURCE.txt file in each folder.

METEOR-X uses the bundled RTL-SDR Blog DLL for RTL-SDR V4, V3, and generic RTL2832U
receivers. The installer sets rtl_dll_dir to the installed drivers\rtlsdr folder;
the portable package sets it relative to the extracted METEOR-X.exe folder.
Menu Drivers > RTL-SDR driver diagnostics shows the actual DLL selected.
Airspy Mini / R2 and HackRF One are detected using the libraries in drivers\airspy and
drivers\hackrf. Keep these folders beside METEOR-X.exe when using the portable package.
