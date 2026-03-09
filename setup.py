from setuptools import setup, find_packages

setup(
    name="studyforge",
    version="1.3.0",
    packages=find_packages(),
    include_package_data=True,
    install_requires=[
        "customtkinter>=5.2.0",
        "typer>=0.9.0",
        "rich>=13.0.0",
        "PyMuPDF>=1.23.0",
        "openpyxl>=3.1.0",
        "xlrd>=2.0.0",
        "markdown-it-py>=3.0.0",
        "spacy>=3.7.0",
        "thefuzz>=0.20.0",
        "scikit-learn>=1.3.0",
        "ollama>=0.2.0",
        "openai>=1.0.0",
        "anthropic>=0.18.0",
        "google-generativeai>=0.4.0",
        "matplotlib>=3.8.0",
        "cryptography>=41.0.0",
        "Pillow>=10.0.0",
        "python-Levenshtein>=0.21.0",
    ],
    entry_points={
        "console_scripts": [
            "studyforge=main:main",
        ],
    },
    author="StudyForge Team",
    description="Local Desktop Study & Knowledge Management System",
    python_requires=">=3.11",
)
