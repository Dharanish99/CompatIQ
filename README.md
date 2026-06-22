# CompatIQ Document Intelligence Engine

CompatIQ is a comprehensive **Document Intelligence Engine** designed to extract, process, and reason over technical documents. It bridges the gap between unstructured knowledge (like release notes, hardware compatibility lists, and installation guides) and structured, verifiable compliance rules.

Built with a FastAPI backend and a modern React frontend, CompatIQ features an end-to-end pipeline from document ingestion to an intelligent Guarded Assistant capable of deterministic reasoning.

## 🌟 Key Features

*   **Intelligent Document Extraction:** Processes `.pdf`, `.txt`, `.md`, `.csv`, and `.docx` files. Extracts document metadata, segments content into logical sections, and identifies "rule-bearing" sentences.
*   **LLM-Powered Rule Extraction:** Uses an LLM agent (Ollama / Gemma) to extract raw compatibility rules from unstructured chunks.
*   **Rule Normalization & Review:** A robust UI for human-in-the-loop validation to convert raw extractions into normalized, actionable constraints (e.g., `Component: CPU`, `Operator: >=`, `Version: 2.0.0`).
*   **Knowledge Map Visualization:** Visually represents extracted rules, supported systems, requirements, relationship paths, and potential inventory violations directly from the document context.
*   **Guarded Assistant (Deterministic Reasoning):** A specialized chat interface that answers questions based strictly on extracted rules and evidence. It employs intent classification to understand queries (e.g., "What systems are affected by this release?") and provides structured, deterministic answers mapped directly to source evidence.

## 🛠️ Technology Stack

*   **Backend:** Python 3.12, FastAPI, SQLAlchemy, Pydantic, Uvicorn
*   **Database:** PostgreSQL (with `pgvector` compatibility for future scaling)
*   **AI/LLM Engine:** Ollama (defaulting to Gemma / Llama3 models)
*   **Frontend:** React, Vite, Vanilla CSS

---

## 🚀 Quick Start Guide

### 1. Prerequisites

*   **Python 3.12+**
*   **Node.js 18+** & npm
*   **Docker Desktop** (for PostgreSQL)

### 2. Start the Database (PostgreSQL)

Launch the included Docker container to start the PostgreSQL instance:

```powershell
docker compose up -d
```

Initialize the database schemas:

```powershell
python scripts/create_tables.py
```

### 3. Run the Backend (FastAPI)

Set up a virtual environment and start the API server:

```powershell
# Create and activate virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Install dependencies
pip install -e ".[dev]"

# Start the server
uvicorn app.main:app --reload
```

*The API will be available at `http://127.0.0.1:8000` (Swagger UI at `/docs`).*

### 4. Run the Frontend (React / Vite)

Open a new terminal window:

```powershell
cd client
npm install
npm run dev
```

*The frontend UI will be available at `http://localhost:5173`.*

---

## ⚙️ Configuration

Copy `.env.example` to `.env` to override local settings:

```powershell
cp .env.example .env
```

The application defaults to a "mock LLM" mode out-of-the-box for safe, stable demonstrations without requiring an active Ollama connection.

To enable live LLM processing, modify your `.env`:

```env
USE_MOCK_LLM=false
ALLOW_MOCK_LLM_RULE_EXTRACTION=false
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=gemma4:31b
```

---

## 📖 Using the Platform

1.  **Upload:** Navigate to the **Document Library** and upload a new compatibility document (e.g., `examples/mock_release_notes.txt`).
2.  **Pipeline:** Click into the document and run the **Pipeline** to trigger profiling, chunking, and rule extraction.
3.  **Review:** Use the **Rule Review** tab to approve or reject the automatically extracted candidates.
4.  **Visualize:** Switch to the **Knowledge Map** tab to see a comprehensive breakdown of systems, components, and relationship paths learned from the document.
5.  **Reasoning:** Open the **Guarded Assistant** (floating chat icon) to ask deterministic questions like:
    *   *"What are the systems compatible with this rollout?"*
    *   *"What components does this release require?"*

---

## 🏗️ Architecture Highlight: The Guarded Assistant

CompatIQ features a dual-lane LLM architecture designed for strict enterprise governance:

*   **Lane 1 (Document Intelligence):** Heavy, asynchronous rule extraction over long contexts.
*   **Lane 2 (Guarded Assistant):** Fast, deterministic answering engine.

When a user asks a question, the `IntentClassifier` determines the domain (e.g., `rollout_scope_summary`). The `RetrievalAgent` gathers grounded evidence from the PostgreSQL Knowledge Base (KB) and Knowledge Graph (KG) views. The `AnswerGenerator` then builds a strictly structured, deterministic response that is traceably linked back to the original document chunks, preventing hallucinations.
