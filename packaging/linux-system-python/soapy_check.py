#!/usr/bin/env python3
"""meteor-x-soapy-check [driver=sdrplay[,serial=...]]

Opens a SoapySDR receiver the ways METEOR-X does and prints what happens, with the details that explain a failure:
which SoapySDR library the Python bindings really use, the modules found, the errors of every attempt.
Run it the way you run METEOR-X (same user), receiver connected, METEOR-X closed."""
import glob
import os
import subprocess
import sys
import time


def import_soapy():
    try:
        import SoapySDR as S  # noqa: N813
        return S
    except ImportError:
        pass
    minor = sys.version_info.minor
    dirs = ["/usr/lib/python3/dist-packages", "/usr/local/lib/python3/dist-packages",
            f"/usr/lib/python3.{minor}/dist-packages", f"/usr/local/lib/python3.{minor}/dist-packages"]
    dirs += sorted(glob.glob("/usr/lib/*/python3/dist-packages"))
    for d in dirs:
        if os.path.isfile(os.path.join(d, "SoapySDR.py")):
            sys.path.append(d)
            try:
                import SoapySDR as S  # noqa: N813
                return S
            except ImportError:
                pass
            finally:
                sys.path.remove(d)
    sys.exit("SoapySDR Python bindings not found (sudo apt install python3-soapysdr)")


def kw(r):
    return {str(k): str(r[k]) for k in r.keys()}


def child(mode: str, argtext: str):
    S = import_soapy()
    args = {}
    for part in argtext.split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            args[k.strip()] = v.strip()
    drv = args.get("driver", "sdrplay")
    args.setdefault("driver", drv)
    print(f"  user={os.getuid()} python={sys.executable}")
    print(f"  SoapySDR.py : {S.__file__}")
    try:
        S.setLogLevel(S.SOAPY_SDR_DEBUG)
    except Exception:  # noqa: BLE001
        pass
    if mode == "restricted":
        import tempfile
        want = drv.lower()
        files = [str(f) for f in S.listModules() if want in os.path.basename(str(f)).lower()]
        if files:
            tmp = tempfile.mkdtemp(prefix="meteorx-check-")
            for f in files:
                os.symlink(f, os.path.join(tmp, os.path.basename(f)))
            os.environ["SOAPY_SDR_PLUGIN_PATH"] = tmp
            os.environ["SOAPY_SDR_ROOT"] = os.path.join(tmp, "none")
            print(f"  modules kept: {', '.join(os.path.basename(f) for f in files)}")
    t0 = time.monotonic()
    try:
        found = [kw(r) for r in S.Device.enumerate(args)]
    except Exception as e:  # noqa: BLE001
        found = []
        print(f"  enumerate ERROR: {e}")
    print(f"  enumerate({args}) -> {len(found)} device(s) in {time.monotonic() - t0:.1f}s: {found[:2]}")
    # which libSoapySDR is really loaded, and the modules that loaded or not
    try:
        libs = sorted({ln.split()[-1] for ln in open("/proc/self/maps") if "libSoapySDR" in ln})
        print(f"  libSoapySDR : {', '.join(libs)}  (version {S.SoapySDR_getLibVersion()}, ABI {S.SoapySDR_getABIVersion()})")
        facts, errs = [], {}
        for m in S.listModules():
            res = kw(S.getLoaderResult(str(m)))          # {factory: error text ('' = loaded)}
            facts += sorted(res)
            errs.update({f"{os.path.basename(str(m))}:{k}": v for k, v in res.items() if v})
            if not res:
                errs[os.path.basename(str(m))] = "registered nothing"
        print(f"  factories registered: {', '.join(sorted(set(facts))) or 'none'}")
        print(f"  module load errors  : {errs if errs else 'none'}")
    except Exception as e:  # noqa: BLE001
        print(f"  (library info unavailable: {e})")
    s = ",".join(f"{k}={v}" for k, v in args.items())
    variants = [("string (like SoapySDRUtil)", s), ("dict", dict(args)), ("driver only", f"driver={drv}")]
    if found:
        variants.append(("enumerated result", found[0]))
    ok = False
    for name, a in variants:
        t0 = time.monotonic()
        try:
            dev = S.Device(a)
            print(f"  open {name:<26} OK in {time.monotonic() - t0:.1f}s  ({dev.getDriverKey()} / {dev.getHardwareKey()})")
            ok = True
            del dev
            break
        except Exception as e:  # noqa: BLE001
            print(f"  open {name:<26} FAILED in {time.monotonic() - t0:.1f}s: {e}")
    print("  RESULT:", "OK" if ok else "FAILED")
    sys.stdout.flush()
    os._exit(0 if ok else 1)


def main():
    if len(sys.argv) >= 3 and sys.argv[1] in ("restricted", "unrestricted"):
        child(sys.argv[1], sys.argv[2])
    argtext = sys.argv[1] if len(sys.argv) > 1 else "driver=sdrplay"
    results = {}
    for mode in ("restricted", "unrestricted"):
        print(f"\n=== {mode} ({'only the module of the driver' if mode == 'restricted' else 'every installed module'}) ===")
        sys.stdout.flush()
        try:
            r = subprocess.run([sys.executable, os.path.abspath(__file__), mode, argtext], timeout=90)
            results[mode] = "OK" if r.returncode == 0 else f"FAILED (exit {r.returncode})"
        except subprocess.TimeoutExpired:
            results[mode] = "TIMEOUT after 90 s"
            print("  no answer within 90 s")
    print("\nSummary:", "; ".join(f"{m}: {r}" for m, r in results.items()))


if __name__ == "__main__":
    main()
