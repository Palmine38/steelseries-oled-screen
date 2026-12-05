"""Mesures système : CPU (usage, fréquence, température Lenovo), GPU NVIDIA, RAM et processus."""
import ctypes
import logging
import os
import time
from collections import deque
from ctypes import wintypes as wt

import psutil

log = logging.getLogger(__name__)


class _Pdh:
    """Compteurs de performance Windows via pdh.dll (noms anglais, indépendants de la langue)."""

    class _Value(ctypes.Structure):
        _fields_ = [("CStatus", wt.DWORD), ("doubleValue", ctypes.c_double)]

    def __init__(self, paths):
        self.dll = ctypes.WinDLL("pdh")
        self.query = ctypes.c_void_p()
        if self.dll.PdhOpenQueryW(None, None, ctypes.byref(self.query)):
            raise OSError("PdhOpenQuery")
        self.counters = []
        for p in paths:
            h = ctypes.c_void_p()
            if self.dll.PdhAddEnglishCounterW(self.query, p, None, ctypes.byref(h)):
                raise OSError(f"PdhAddEnglishCounter {p}")
            self.counters.append(h)
        self.dll.PdhCollectQueryData(self.query)

    def read(self):
        if self.dll.PdhCollectQueryData(self.query):
            return None
        out = []
        for h in self.counters:
            v = self._Value()
            if self.dll.PdhGetFormattedCounterValue(h, 0x200, None, ctypes.byref(v)):
                return None
            out.append(v.doubleValue)
        return out


class _LenovoTemp:
    """Température CPU lue par le BIOS Lenovo (WMI LENOVO_GAMEZONE_DATA). Demande les droits admin."""

    def __init__(self):
        self.obj = None
        self.retry_at = 0.0
        self.logged = False

    def read(self):
        now = time.monotonic()
        if self.obj is None:
            if now < self.retry_at:
                return None
            try:
                from comtypes.client import CreateObject
                svc = CreateObject("WbemScripting.SWbemLocator", dynamic=True).ConnectServer(".", "root\\WMI")
                self.obj = svc.ExecQuery("SELECT * FROM LENOVO_GAMEZONE_DATA").ItemIndex(0)
            except Exception as e:
                log.info("Température CPU indisponible (admin requis ?) : %s", e)
                self.retry_at = now + 120
                return None
        try:
            v = int(self.obj.ExecMethod_("GetCPUTemp").Properties_.Item("Data").Value)
        except Exception as e:
            log.info("Lecture température CPU impossible : %s", e)
            self.obj = None
            self.retry_at = now + 120
            return None
        if not self.logged:
            log.info("Température CPU lue via le BIOS Lenovo : %s °C", v)
            self.logged = True
        return v if 0 < v < 125 else None


class Cpu:
    def __init__(self, history=128):
        self.hist = deque([0.0] * history, maxlen=history)
        self.cores = []
        self.pct = 0.0
        self.mhz = None
        self.temp = None
        self.temp_min = self.temp_max = None  # depuis le lancement (ou la remise à zéro)
        # Le démarrage de l'appli fait lui-même un pic de chauffe : on l'ignore pour le min/max.
        self._minmax_from = time.monotonic() + 15
        self._temp_src = _LenovoTemp()
        self._temp_at = 0.0
        try:
            self._pdh = _Pdh([
                r"\Processor Information(_Total)\Processor Frequency",
                r"\Processor Information(_Total)\% Processor Performance",
            ])
        except Exception as e:
            log.info("Fréquence CPU indisponible : %s", e)
            self._pdh = None
        psutil.cpu_percent(percpu=True)

    def poll(self, with_temp=False):
        self.cores = psutil.cpu_percent(percpu=True)
        self.pct = sum(self.cores) / len(self.cores) if self.cores else 0.0
        self.hist.append(self.pct)
        if self._pdh:
            v = self._pdh.read()
            if v:
                self.mhz = v[0] * v[1] / 100
        now = time.monotonic()
        if with_temp and now >= self._temp_at:
            self._temp_at = now + 2
            self.temp = self._temp_src.read()
            if self.temp is not None and now >= self._minmax_from:
                self.temp_min = self.temp if self.temp_min is None else min(self.temp_min, self.temp)
                self.temp_max = self.temp if self.temp_max is None else max(self.temp_max, self.temp)

    def reset_minmax(self):
        self.temp_min = self.temp_max = self.temp


class _NvUtil(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


class _NvMem(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


class Gpu:
    """GPU NVIDIA via nvml.dll. Interrogé seulement quand la page GPU est affichée,
    pour ne pas empêcher le GPU d'un portable de se mettre en veille."""

    def __init__(self, history=128):
        self.hist = deque([0.0] * history, maxlen=history)
        self.ok = False
        self.name = ""
        self.util = self.temp = self.power = self.clock = None
        self.mem_used = self.mem_total = 0
        self._nv = None
        self._h = ctypes.c_void_p()

    def _init(self):
        if self._nv is not None:
            return self.ok
        try:
            self._nv = ctypes.WinDLL(os.path.join(os.environ["SystemRoot"], "System32", "nvml.dll"))
            if self._nv.nvmlInit_v2() or self._nv.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(self._h)):
                raise OSError("nvmlInit")
            buf = ctypes.create_string_buffer(96)
            self._nv.nvmlDeviceGetName(self._h, buf, 96)
            self.name = buf.value.decode(errors="ignore")
            self.ok = True
        except Exception as e:
            log.info("GPU NVIDIA indisponible : %s", e)
            self._nv = self._nv or False
            self.ok = False
        return self.ok

    def poll(self):
        if not self._init():
            return
        nv, h = self._nv, self._h
        u, m, t, p, c = _NvUtil(), _NvMem(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint()
        self.util = u.gpu if nv.nvmlDeviceGetUtilizationRates(h, ctypes.byref(u)) == 0 else None
        self.temp = t.value if nv.nvmlDeviceGetTemperature(h, 0, ctypes.byref(t)) == 0 else None
        self.power = p.value / 1000 if nv.nvmlDeviceGetPowerUsage(h, ctypes.byref(p)) == 0 else None
        self.clock = c.value if nv.nvmlDeviceGetClockInfo(h, 0, ctypes.byref(c)) == 0 else None
        if nv.nvmlDeviceGetMemoryInfo(h, ctypes.byref(m)) == 0:
            self.mem_used, self.mem_total = m.used, m.total
        self.hist.append(self.util or 0)


# Processus Windows qu'on n'affiche pas : on ne peut (ni ne doit) les terminer.
HIDDEN = {
    "system idle process", "system", "registry", "memory compression", "secure system",
    "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe",
    "lsaiso.exe", "svchost.exe", "dwm.exe", "fontdrvhost.exe", "msmpeng.exe",
    "securityhealthservice.exe", "sihost.exe", "ctfmon.exe", "audiodg.exe", "spoolsv.exe",
    "wudfhost.exe", "conhost.exe", "dllhost.exe", "runtimebroker.exe", "taskhostw.exe",
    "nissrv.exe", "searchindexer.exe", "lsm.exe", "vmmem", "vmmemws",
}
# Affichés mais protégés : les tuer casserait le bureau ou cet écran.
PROTECTED = {"explorer.exe", "steelseriesgg.exe", "steelseriesengine.exe", "steelseriesggclient.exe"}


def ram():
    vm = psutil.virtual_memory()
    return vm.total - vm.available, vm.total


_ntdll = ctypes.WinDLL("ntdll")
_ntdll.NtQuerySystemInformation.argtypes = [ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)]
_ntdll.NtQuerySystemInformation.restype = ctypes.c_long
_proc_buf = ctypes.create_string_buffer(1 << 20)


def _snapshot():
    """Tous les processus en un seul appel système : [(pid, nom, working set privé)].
    Beaucoup plus rapide que d'ouvrir chaque processus (et marche sans droits admin)."""
    global _proc_buf
    need = ctypes.c_ulong()
    while True:
        st = _ntdll.NtQuerySystemInformation(5, _proc_buf, len(_proc_buf), ctypes.byref(need))
        if st & 0xFFFFFFFF != 0xC0000004:  # STATUS_INFO_LENGTH_MISMATCH
            break
        _proc_buf = ctypes.create_string_buffer(max(need.value, len(_proc_buf)) * 2)
    if st:
        return []
    raw = _proc_buf.raw
    out, off = [], 0
    while True:
        nxt = int.from_bytes(raw[off:off + 4], "little")
        private_ws = int.from_bytes(raw[off + 8:off + 16], "little")
        name_len = int.from_bytes(raw[off + 56:off + 58], "little")
        name_ptr = int.from_bytes(raw[off + 64:off + 72], "little")
        pid = int.from_bytes(raw[off + 80:off + 88], "little")
        if name_ptr and name_len:
            out.append((pid, ctypes.wstring_at(name_ptr, name_len // 2), private_ws))
        if not nxt:
            return out
        off += nxt


def top_apps():
    """Mémoire (working set privé, comme le Gestionnaire des tâches) par exécutable, triée."""
    me = os.getpid()
    agg = {}
    for pid, name, mem in _snapshot():
        if pid != me and name.lower() not in HIDDEN:
            agg[name] = agg.get(name, 0) + mem
    return sorted(agg.items(), key=lambda kv: kv[1], reverse=True)


def kill_app(name):
    """Termine tous les processus portant ce nom. Retourne (tués, refusés)."""
    if name.lower() in PROTECTED or name.lower() in HIDDEN:
        return 0, -1
    me = os.getpid()
    killed = denied = 0
    for p in psutil.process_iter(["name"]):
        if p.info.get("name") == name and p.pid != me:
            try:
                p.kill()
                killed += 1
            except psutil.NoSuchProcess:
                pass
            except psutil.AccessDenied:
                denied += 1
    return killed, denied
