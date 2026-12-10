PY ?= python3

setup:        ## install the tool (with the Search Console API extras) and run the tests
	$(PY) -m pip install -q -e ".[gsc]"
	$(PY) -m unittest discover -s tests -t .

test:
	$(PY) -m unittest discover -s tests -t .

demo:         ## a sample workbook from a made-up site
	$(PY) -m seo_audit demo --out demo-workbook.xlsx

.PHONY: setup test demo
