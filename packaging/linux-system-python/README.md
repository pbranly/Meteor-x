# Debian package on the system Python (SoapySDR, AGC, all-parameters window)

`packaging/build-deb.sh` (used by the GitHub workflow) builds a PyInstaller bundle. This folder builds a different
`.deb`: the program runs on the **system Python 3.12+** in a virtual environment created at install time
(`/opt/meteor-x/venv`, needs access to PyPI). It is the variant to use when **SoapySDR** is wanted, because the
SoapySDR Python bindings (`python3-soapysdr`) belong to the system Python and cannot be bundled.

    sh packaging/linux-system-python/build-deb.sh            # -> meteor-x_<version>_all.deb
    sudo apt install ./meteor-x_*_all.deb python3-soapysdr soapysdr-tools   # + the SoapySDR module of the receiver

Both packages are called `meteor-x`: install one or the other.

Notes
- No `meteorx.ini` is installed: the program creates its own at first start, so upgrades keep the user's settings.
- `meteor-x-soapy-check driver=sdrplay` opens a SoapySDR receiver the ways METEOR-X does and prints the details that
  explain a failure (library used, modules found, error of each attempt).
- SoapySDR runs in a worker process (`meteorrx/soapy_worker.py`): a faulty SoapySDR module can no longer close the
  program, and only the module of the driver in use is loaded.
- Packaged (PyInstaller) builds do not offer SoapySDR; the application says so instead of failing.
