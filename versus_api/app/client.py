"""Keeps the Store up to date from Versus' public CDN: the same files its web
page downloads. Nothing is asked for while nobody uses the API."""

import logging
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import httpx

from . import binbag
from .store import Store

log = logging.getLogger("versus")
CDN = "https://sportswidget-cdn.versus.es/v2/"
KEEP_EVENTS = 200


class Unavailable(RuntimeError):
    """Versus cannot be read and there is nothing recent enough to serve."""


class Client:
    def __init__(self, ttl=10, max_age=120, http=None, clock=time.time):
        self.ttl, self.max_age, self.clock = ttl, max_age, clock
        self.http = http or httpx.Client(timeout=20, headers={"User-Agent": "versus-api/1.0"})
        self.store, self.full = None, None        # full: (repository, base, full index)
        self.details = OrderedDict()              # events whose own slice is loaded
        self.checked = self.good = 0.0
        self.lock = threading.RLock()             # guards the store and the refresh

    def _get(self, path):
        for attempt in (0, 1):
            try:
                r = self.http.get(CDN + path)
                r.raise_for_status()
                return r
            except httpx.HTTPStatusError as e:
                if attempt or e.response.status_code < 500:
                    raise
            except httpx.TransportError:
                if attempt:
                    raise
            time.sleep(0.5)

    def _slices(self, paths):
        with ThreadPoolExecutor(4) as pool:
            raw = list(pool.map(lambda p: self._get("getslice/" + p).content, paths))
        return [binbag.load(r) for r in raw]

    def refresh(self):
        """Bring the store up to date, at most once every ttl seconds."""
        with self.lock:
            now = self.clock()
            if self.checked and now - self.checked < self.ttl:
                if self.good and now - self.good <= self.max_age:
                    return self.store
                raise Unavailable("Versus no responde")
            self.checked = now
            try:
                self._refresh()
                self.good = self.clock()
            except (httpx.HTTPError, binbag.FormatError, KeyError, ValueError) as e:
                log.warning("refresh failed: %r", e)
                if not self.good or now - self.good > self.max_age:
                    raise Unavailable("No se pudo leer Versus") from e
            finally:
                self.checked = self.clock()
            return self.store

    def _refresh(self):
        m = self._get("getmeta").json()
        repo, full = m["repositoryId"], m["fullIndex"]
        key, store = (repo, m["baseIndex"], full), self.store
        if key != self.full:
            store = Store()
            paths = [f"{repo}_8_es_{m['baseIndex']}_0.bin"]
            paths += [f"{repo}_2_es_{full}_{i}.bin" for i in range(m["fullPartitions"])]
            for t in self._slices(paths):
                store.apply(t)
        # Changes since the full snapshot (cumulative), then the last ones
        paths = []
        if m["upd2fullIndex"] > full:
            paths += [f"{repo}_3_es_{m['upd2fullIndex']}_{i}.bin" for i in range(m["updateToFullPartitions"])]
        paths += [f"{repo}_1_es_{i}_0.bin" for i in range(max(full, m["upd2fullIndex"]) + 1, m["partialIndex"] + 1)]
        for t in self._slices(paths):
            store.apply(t)
        if key != self.full:
            self.store, self.full = store, key
            self.details.clear()
            log.info("snapshot %s: %d odds", full, len(store.rows["Result"]))

    def load_event(self, node):
        """Add an event's remaining markets (players, etc.), which are not in
        the snapshot. False if they could not be read."""
        with self.lock:
            if node in self.details:
                return True
            repo, _, full = self.full
            try:
                tables, = self._slices([f"event/full/{repo}/{full}/{node}/es.bin"])
            except (httpx.HTTPError, binbag.FormatError) as e:
                log.warning("event %s: %r", node, e)
                return False
            self.store.apply(tables, only_new=True)
            self.details[node] = True
            if len(self.details) > KEEP_EVENTS:   # start afresh rather than grow for ever
                self.full = None
            return True
