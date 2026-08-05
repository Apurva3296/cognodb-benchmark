SHELL := powershell
PY := python

.PHONY: setup data load bench report help

help:
	$(PY) -c "print('targets: setup, data, load, bench, report')"

setup:
	$(PY) -m pip install -r requirements.txt

data:
	$(PY) data/download.py

load:
	$(PY) -m src.loader --all

bench:
	$(PY) -m src.bench_runner --all

report:
	$(PY) -m src.report --charts
