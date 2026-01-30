# 🏥 Multi-Agent Invoice Reconciliation System

<div align="center">

![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-Orchestration-FF6F61?style=for-the-badge)
![Gemini](https://img.shields.io/badge/Google_Gemini-AI-4285F4?style=for-the-badge&logo=google&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green?style=for-the-badge)

**An intelligent, agentic system for automated invoice reconciliation using AI-powered document extraction, fuzzy matching, and multi-agent orchestration.**

[Features](#-features) • [Architecture](#-architecture) • [Quick Start](#-quick-start) • [Usage](#-usage) • [Testing](#-testing) • [API Reference](#-api-reference)

</div>

---

## 📋 Overview

This system processes supplier invoices against purchase orders using a team of specialized AI agents that communicate and collaborate to:

- 📄 **Extract** structured data from various invoice formats (clean PDFs, scanned images, rotated documents)
- 🔍 **Match** invoices to purchase orders using exact and fuzzy matching algorithms
- ⚠️ **Detect** price, quantity, and supplier discrepancies with configurable thresholds
- ✅ **Recommend** actions: auto-approve, flag for review, or escalate to human

0## ✨ Features

### Core Capabilities
- **Multiple Invoice Formats**: Handles clean PDFs, scanned documents, and rotated images
- **Intelligent PO Matching**: Exact PO reference matching with fuzzy fallback
- **Configurable Thresholds**: Customizable variance thresholds for auto-approval
- **Confidence Scoring**: Each decision includes confidence metrics
- **Reasoning Transparency**: Clear explanations for all agent decisions

### Bonus Features
- **🧑‍💼 Human Reviewer Agent**: Feedback loop for continuous improvement
- **📊 Accuracy Tracking**: Per-agent accuracy metrics
- **🔄 Pattern Learning**: System learns from human corrections

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    INVOICE RECONCILIATION SYSTEM                │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐       │
│  │   Invoice    │───▶│   Document   │───▶│   Matching  │       │
│  │    (PDF)     │    │ Intelligence │    │    Agent     │       │
│  └──────────────┘    │    Agent     │    └──────┬───────┘       │
│                      └──────────────┘           │               │
│                                                 ▼               │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐       │
│  │    Final     │◀───│  Resolution  │◀───│ Discrepancy │       │
│  │   Output     │    │    Agent     │    │    Agent     │       │
│  └──────────────┘    └──────────────┘    └──────────────┘       │
│                             │                                   │
│                             ▼                                   │
│                      ┌──────────────┐                           │
│                      │    Human     │  (Optional Feedback)      │
│                      │   Reviewer   │                           │
│                      └──────────────┘                           │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

### Agent Responsibilities

| Agent | Purpose | Key Capabilities |
|-------|---------|-----------------|
| **Document Intelligence** | Extract data from PDFs | OCR, rotation detection, structured extraction |
| **Matching** | Find corresponding PO | Exact match, fuzzy supplier/product matching |
| **Discrepancy Detection** | Flag issues | Price/quantity variance, threshold checking |
| **Resolution** | Recommend action | Rule-based decisions, confidence scoring |
| **Human Reviewer** | Feedback loop | Pattern learning, accuracy improvement |

## 🚀 Quick Start

### Prerequisites
- Python 3.10+
- Google Gemini API key (free tier works)
- Tesseract OCR (optional, for scanned documents)

### Installation

```bash
# Clone the repository
git clone https://github.com/your-username/invoice-reconciliation-agent.git
cd invoice-reconciliation-agent

# Create virtual environment
python -m venv venv

# Activate (Windows)
.\venv\Scripts\activate

# Activate (macOS/Linux)
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Configure API key
cp .env.example .env
# Edit .env and add your GOOGLE_API_KEY
```

### Configuration

Create a `.env` file:

```env
GOOGLE_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-2.0-flash
```

## 📖 Usage

### Process All Test Invoices

```bash
python src/main.py --run-all
```

### Process a Single Invoice

```bash
python src/main.py --invoice "data/invoices/Invoice_1_Baseline.pdf" --verbose
```

### With Human Review Session

```bash
python src/main.py --invoice "path/to/invoice.pdf" --review
```

### Output

Results are saved to the `outputs/` directory as JSON files:

```json
{
  "invoice_id": "INV-2024-001",
  "processing_timestamp": "2024-01-15T14:30:00Z",
  "processing_duration_seconds": 3.5,
  "processing_results": {
    "extraction_confidence": 0.95,
    "matching_results": {
      "matched_po": "PO-2024-001",
      "match_method": "exact_po_reference",
      "po_match_confidence": 0.99
    },
    "discrepancies": [],
    "recommended_action": "auto_approve",
    "confidence": 0.96,
    "agent_reasoning": "Invoice INV-2024-001 matches PO-2024-001 perfectly..."
  }
}
```

## 🧪 Testing

### Run All Tests

```bash
pytest tests/ -v
```

### Run Critical Test Cases

```bash
pytest tests/ -v -k "critical"
```

### Test Coverage

```bash
pytest tests/ --cov=src --cov-report=html
```

## 📊 Reconciliation Rules

### Automatic Approval Criteria
- ✅ Price variance ≤ 2%
- ✅ Total variance ≤ £5 or ≤ 1%
- ✅ All line items matched
- ✅ Exact PO reference match
- ✅ Extraction confidence ≥ 90%

### Flag for Review
- ⚠️ Price variance 2-15%
- ⚠️ Fuzzy PO match (no exact reference)
- ⚠️ Missing line items
- ⚠️ Extraction confidence 70-90%

### Escalate to Human
- 🚨 Price variance > 15%
- 🚨 No PO match found
- 🚨 Multiple critical discrepancies
- 🚨 Supplier mismatch
- 🚨 Extraction confidence < 70%

## 🎯 Critical Test Cases

### Invoice 4: Price Trap Detection
**Requirement**: Detect hidden 10% price increase on Ibuprofen (£88 vs £80)

✅ System detects 10% variance and flags for review

### Invoice 5: Fuzzy Matching
**Requirement**: Match to PO-2024-005 despite missing PO reference

✅ System uses supplier + product fuzzy matching to find correct PO

## 📁 Project Structure

```
invoice-reconciliation-agent/
├── src/
│   ├── agents/
│   │   ├── document_intelligence.py  # PDF extraction agent
│   │   ├── matching_agent.py         # PO matching agent
│   │   ├── discrepancy_agent.py      # Discrepancy detection
│   │   ├── resolution_agent.py       # Action recommendation
│   │   └── human_reviewer.py         # Feedback loop (bonus)
│   ├── models/
│   │   └── schemas.py                # Pydantic data models
│   ├── orchestrator/
│   │   └── workflow.py               # LangGraph orchestration
│   ├── utils/
│   │   ├── pdf_extractor.py          # PDF/OCR utilities
│   │   └── fuzzy_matcher.py          # Fuzzy matching utilities
│   └── main.py                       # CLI entry point
├── tests/
│   ├── test_reconciliation.py        # Unit tests
│   └── conftest.py                   # Test configuration
├── data/
│   ├── invoices/                     # Test invoice PDFs
│   └── purchase_orders.json          # PO database
├── outputs/                          # Processing results
├── docs/
│   └── ANALYSIS.md                   # Written analysis
├── requirements.txt
├── .env.example
└── README.md
```

## 📝 API Reference

### Core Functions

```python
from orchestrator.workflow import process_invoice, load_po_database

# Load PO database
po_db = load_po_database("data/purchase_orders.json")

# Process an invoice
result = process_invoice(
    invoice_path="path/to/invoice.pdf",
    po_database=po_db,
    verbose=True
)

# Access results
print(result.processing_results.recommended_action)
print(result.processing_results.discrepancies)
```

### Human Reviewer Integration

```python
from agents.human_reviewer import HumanReviewerAgent

# Initialize agent
reviewer = HumanReviewerAgent()

# Record a correction
reviewer.record_human_correction(
    invoice_id="INV-001",
    original_result=result,
    correction_type="po_match",
    agent_affected="matching",
    original_value="PO-001",
    corrected_value="PO-002",
    reviewer_notes="Wrong PO selected"
)

# Get accuracy report
report = reviewer.get_accuracy_report()
print(f"System Accuracy: {report['overall_accuracy']}%")
```

## 🔧 Configuration Options

| Environment Variable | Default | Description |
|---------------------|---------|-------------|
| `GOOGLE_API_KEY` | Required | Gemini API key |
| `GEMINI_MODEL` | `gemini-2.0-flash` | Model to use |
| `MAX_PROCESSING_TIME_SECONDS` | `300` | Max time per invoice |
| `CONFIDENCE_THRESHOLD_AUTO_APPROVE` | `0.90` | Min confidence for auto-approve |

## 📈 Performance

- **Processing Speed**: ~3-5 seconds per invoice (excluding API latency)
- **5 Invoices Target**: ✅ Under 5 minutes with reasonable API quota
- **Accuracy**: Passes all critical test cases

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 🙏 Acknowledgments

- Built with [LangGraph](https://github.com/langchain-ai/langgraph) for agent orchestration
- Powered by [Google Gemini](https://ai.google.dev/) for intelligent extraction
- Uses [RapidFuzz](https://github.com/rapidfuzz/RapidFuzz) for fuzzy matching
