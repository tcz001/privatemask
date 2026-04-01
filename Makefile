PYTHON ?= python3

.PHONY: test benchmark benchmark-small llama-test

test:
	$(PYTHON) -m unittest tests.test_service tests.test_evaluation

benchmark:
	$(PYTHON) -m benchmarks --limit 200 --show-errors 8

benchmark-small:
	$(PYTHON) -m benchmarks --limit 20 --show-errors 3

llama-test:
	$(PYTHON) -m unittest tests.test_llama_integration
