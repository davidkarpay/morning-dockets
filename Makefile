.PHONY: install run test clean generate-sample-report help

help:
	@echo "Available commands:"
	@echo "  make install           - Install dependencies"
	@echo "  make run              - Run the development server"
	@echo "  make test             - Run test suite"
	@echo "  make generate-sample  - Generate sample reports from test data"
	@echo "  make clean            - Clean temporary files"

install:
	pip install -r requirements.txt

run:
	uvicorn main:app --reload --host 0.0.0.0 --port 8000

test:
	pytest test_case_manager.py -v

generate-sample:
	@echo "Generating sample reports..."
	python -c "from csv_parser import CSVParser; from report_generator import ReportGenerator; import glob; \
	parser = CSVParser(); \
	files = glob.glob('sample_data/*.csv'); \
	df = parser.parse_csv_files(files); \
	cases = parser.process_data(df); \
	gen = ReportGenerator(); \
	with open('sample_report.docx', 'wb') as f: f.write(gen.generate_docx(cases)); \
	with open('sample_report.pdf', 'wb') as f: f.write(gen.generate_pdf(cases)); \
	print('Generated sample_report.docx and sample_report.pdf')"

clean:
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete
	rm -f case_manager.db
	rm -rf uploads/*
	rm -f sample_report.docx sample_report.pdf