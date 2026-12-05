"""Mélangeur de volume Windows : volume général + volume par application."""
import logging

import comtypes
import psutil
from pycaw.api.audioclient import ISimpleAudioVolume
from pycaw.api.audiopolicy import IAudioSessionControl2, IAudioSessionManager2
from pycaw.api.endpointvolume import IAudioEndpointVolume
from pycaw.api.mmdeviceapi import IMMDeviceEnumerator
from pycaw.constants import CLSID_MMDeviceEnumerator

log = logging.getLogger(__name__)

MASTER = "Général"
SYSTEM = "Sons système"


class Channel:
    def __init__(self, name):
        self.name = name
        self.ctls = []  # ISimpleAudioVolume (apps) ou IAudioEndpointVolume (général)
        self.master = False

    @property
    def label(self):
        n = self.name
        return n[:-4] if n.lower().endswith(".exe") else n

    def get(self):
        c = self.ctls[0]
        if self.master:
            return c.GetMasterVolumeLevelScalar(), bool(c.GetMute())
        return c.GetMasterVolume(), bool(c.GetMute())

    def set_volume(self, v):
        v = min(1.0, max(0.0, v))
        for c in self.ctls:
            if self.master:
                c.SetMasterVolumeLevelScalar(v, None)
            else:
                c.SetMasterVolume(v, None)

    def set_mute(self, m):
        for c in self.ctls:
            c.SetMute(int(m), None)


class Mixer:
    def __init__(self):
        self.channels = []
        self.levels = {}  # nom -> (volume 0..1, muet)
        self._names = {}  # pid -> nom d'exécutable
        self._enum = None

    def refresh(self):
        try:
            self._refresh()
        except Exception as e:
            log.info("Mélangeur indisponible : %s", e)
            self._enum = None
            self.channels = []

    def _refresh(self):
        if self._enum is None:
            self._enum = comtypes.CoCreateInstance(
                CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER)
        dev = self._enum.GetDefaultAudioEndpoint(0, 1)  # sortie, multimédia
        master = Channel(MASTER)
        master.master = True
        master.ctls.append(dev.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
                           .QueryInterface(IAudioEndpointVolume))
        mgr = dev.Activate(IAudioSessionManager2._iid_, comtypes.CLSCTX_ALL, None).QueryInterface(IAudioSessionManager2)
        sessions = mgr.GetSessionEnumerator()
        apps = {}
        for i in range(sessions.GetCount()):
            ctl = sessions.GetSession(i).QueryInterface(IAudioSessionControl2)
            if ctl.GetState() == 2:  # session expirée
                continue
            pid = ctl.GetProcessId()
            name = SYSTEM if pid == 0 else self._name(pid)
            if not name:
                continue
            ch = apps.setdefault(name, Channel(name))
            ch.ctls.append(ctl.QueryInterface(ISimpleAudioVolume))
        self.channels = [master] + sorted(apps.values(), key=lambda c: (c.name == SYSTEM, c.label.lower()))
        self.levels = {}
        for ch in self.channels:
            try:
                self.levels[ch.name] = ch.get()
            except Exception:
                self.levels[ch.name] = (0.0, False)

    def _name(self, pid):
        n = self._names.get(pid)
        if n is None:
            try:
                n = psutil.Process(pid).name()
            except psutil.Error:
                n = ""
            if len(self._names) > 500:
                self._names.clear()
            self._names[pid] = n
        return n

    def find(self, name):
        for ch in self.channels:
            if ch.name == name:
                return ch
        return None

    def change(self, name, delta=None, toggle_mute=False):
        ch = self.find(name)
        if ch is None:
            return
        try:
            vol, muted = ch.get()
            if toggle_mute:
                ch.set_mute(not muted)
            elif delta is not None:
                ch.set_volume(vol + delta)
                if muted and delta > 0:
                    ch.set_mute(False)
            self.levels[name] = ch.get()
        except Exception as e:
            log.info("Réglage du volume impossible (%s) : %s", name, e)
