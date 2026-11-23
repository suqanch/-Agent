#!/usr/bin/env bash
# Run from repository root; dependencies: .[auto-weekly-dev].
set -euo pipefail
.venv/bin/ruff check --config apps/auto_weekly/quality.toml apps/auto_weekly
.venv/bin/ruff format --check apps/auto_weekly
.venv/bin/pyright --project apps/auto_weekly/pyrightconfig.json --pythonpath .venv/bin/python
.venv/bin/coverage run --data-file=/tmp/auto-weekly.coverage --source=apps/auto_weekly -m unittest discover -s tests/auto_weekly -p '*_test.py'
.venv/bin/coverage report --data-file=/tmp/auto-weekly.coverage --include='*/analysis/mapping.py,*/analysis/database_metrics.py,*/analysis/metrics.py,*/analysis/evidence.py,*/analysis/metric_definitions.py,*/analysis/model_input.py,*/analysis/query_evidence.py,*/agents/query_tools.py,*/reporting/html_report.py,*/agents/react_log.py,*/analysis/stratified.py,*/analysis/asr.py,*/reporting/asr_review.py,*/reporting/stratified_review.py,*/reporting/sections.py,*/reporting/section_context.py,*/analysis/call_documents.py,*/analysis/section_statistics.py,*/agents/call_retrieval.py,*/reporting/chapter_tasks.py,*/reporting/chapter_presentation.py,*/reporting/retrieval_report.py' --fail-under=80
