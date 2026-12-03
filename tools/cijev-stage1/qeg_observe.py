"""全件実行の記録。候補アームだけ、CIJevの段内順を並べ替える。"""
import json
import os
from pathlib import Path
from time import perf_counter_ns

import pytest


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_collection_modifyitems(config, items):
    yield
    if hasattr(config, "workerinput"):
        ids = [item.nodeid for item in items]
        config.workeroutput["baseline"] = ids
        if os.environ.get("QEG_SCORES"):
            from qeg_plan import promoted_order
            by_id = {item.nodeid: item for item in items}
            scores = json.loads(Path(os.environ["QEG_SCORES"]).read_bytes())
            items[:] = [by_id[k] for k in promoted_order(ids, scores)]
        config.workeroutput["plan"] = [item.nodeid for item in items]


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_protocol(item, nextitem):
    item.config.workeroutput.setdefault("starts", []).append((perf_counter_ns(), item.nodeid))


class Record:
    def __init__(self):
        self.workers = {}
        self.failures = {}
        self.seconds = {}

    def pytest_testnodedown(self, node, error):
        if error is None:
            self.workers[node.gateway.id] = {k: node.workeroutput[k] for k in ("starts", "plan", "baseline")}

    def pytest_runtest_logreport(self, report):
        self.seconds[report.nodeid] = self.seconds.get(report.nodeid, 0) + report.duration
        if report.failed:
            self.failures.setdefault(report.nodeid, perf_counter_ns())

    def pytest_sessionfinish(self):
        Path(os.environ["QEG_TRACE"]).write_text(json.dumps(vars(self)), encoding="utf-8")


def pytest_configure(config):
    if not hasattr(config, "workerinput"):
        config.pluginmanager.register(Record())
