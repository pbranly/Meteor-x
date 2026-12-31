"""Fake SoapySDR module for the tests.

It behaves like SoapySDRPlay3 for the gain (two stages, IFGR 20..59 and RFGR 0..9, both are reductions, and there is
no overall gain; IFGR is ignored while the AGC is on) and streams noise at the real rate. Every call is appended to
the file named by $FAKE_LOG. The SoapySDR worker uses it when METEORX_SOAPY_MODULE=fake_soapysdr:FakeS.
"""
import os
import time

import numpy as np


def log(*parts):
    with open(os.environ.get("FAKE_LOG", os.devnull), "a") as f:
        f.write(" ".join(map(str, parts)) + "\n")


class _Range:
    def __init__(self, low, high):
        self.low, self.high = low, high

    def minimum(self):
        return self.low

    def maximum(self):
        return self.high


class _Result:
    def __init__(self, ret):
        self.ret = ret


class FakeS:
    SOAPY_SDR_RX = 1
    SOAPY_SDR_CF32 = "CF32"
    SOAPY_SDR_TIMEOUT = -1
    SOAPY_SDR_OVERFLOW = -4

    @staticmethod
    def SoapySDR_errToStr(n):
        return f"err{n}"

    @staticmethod
    def SoapySDR_getLibVersion():
        return "0.8.1-fake"

    class Device:
        @staticmethod
        def enumerate(args=""):
            if isinstance(args, dict) and args.get("driver") not in (None, "sdrplay"):
                return ()
            return ({"driver": "sdrplay", "serial": "2405210760", "label": "SDRplay Dev0 RSP1B 2405210760"},)

        def __init__(self, args):
            self.rate, self.stage, self.agc, self.active = 0, {"IFGR": 40, "RFGR": 3}, True, False
            log("open", args)

        def listSampleRates(self, d, c):
            return [2e6, 2.4e6, 4e6]

        def setSampleRate(self, d, c, r):
            self.rate = r

        def getSampleRate(self, d, c):
            return self.rate

        def setBandwidth(self, d, c, b):
            pass

        def listAntennas(self, d, c):
            return ["Antenna A", "Antenna B", "Antenna C"]

        def setAntenna(self, d, c, a):
            log("antenna", a)

        def getAntenna(self, d, c):
            return "Antenna A"

        def setFrequency(self, d, c, f):
            log("freq", f)

        def getFrequency(self, d, c):
            return 137900000.0

        def getBandwidth(self, d, c):
            return 1536000.0

        def hasGainMode(self, d, c):
            return True

        def setGainMode(self, d, c, mode):
            self.agc = bool(mode)
            log("agc", self.agc)

        def listGains(self, d, c):
            return ["IFGR", "RFGR"]

        def getGainRange(self, d, c, name=None):
            return _Range(20, 68) if name is None else (_Range(20, 59) if name == "IFGR" else _Range(0, 9))

        def setGain(self, d, c, *a):
            if len(a) == 1:
                log("setGain OVERALL", a[0])                 # the default split of SoapySDR: meaningless here
                return
            name, value = a
            if name == "IFGR" and self.agc:
                log("IFGR ignored: AGC is enabled")
                return
            time.sleep(float(os.environ.get("FAKE_SLOW_GAIN", "0")))   # the real module waits for the receiver
            self.stage[name] = int(value)
            log("setGain", name, int(value), "(stream active)" if self.active else "(stored)")

        def getGain(self, d, c, name):
            return self.stage[name]

        def writeSetting(self, key, value):
            log("setting", key, value)

        def getHardwareKey(self):
            return "RSP1B"

        def getDriverKey(self):
            return "SDRplay"

        def setupStream(self, d, fmt, channels):
            return "stream"

        def activateStream(self, stream):
            self.active = True
            log("activate", dict(self.stage), "agc", self.agc)
            return 0

        def getStreamMTU(self, stream):
            return 8192

        def readStream(self, stream, buffers, n, flags=0, timeout=100000):
            time.sleep(n / self.rate)
            buffers[0][:n] = (np.random.randn(n) + 1j * np.random.randn(n)).astype(np.complex64) * 0.03
            return _Result(n)

        def deactivateStream(self, stream):
            self.active = False

        def closeStream(self, stream):
            pass
