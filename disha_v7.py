import os
import streamlit as st
import base64
import re
import time
from dotenv import load_dotenv
from PyPDF2 import PdfReader
from ddgs import DDGS
from groq import Groq

# Try DOCX support
try:
    import docx2txt
    HAVE_DOCX2TXT = True
except ImportError:
    HAVE_DOCX2TXT = False

load_dotenv()

client = Groq(api_key=os.getenv("GROQ_API_KEY"))

BASE_DIR = os.path.dirname(__file__)
DOCS_DIR = os.path.join(BASE_DIR, "preloaded_docs")

# -------------------------------
# Abbreviation Mapping
# -------------------------------
PROJECT_ABBREVIATIONS = {
    "DCY": "Disha Courtyard",
    "DCP": "Disha Central Park OR Disha Central",
    "DPW": "Disha Park West",
    "DWG": "Disha Windsor Gardens",
    "DPE": "Disha Pursuit Of The Elements"
}

# -------------------------------
# Document loader
# -------------------------------
def load_documents(docs_dir=DOCS_DIR):
    documents = []
    if not os.path.exists(docs_dir):
        return documents

    for fname in os.listdir(docs_dir):
        fpath = os.path.join(docs_dir, fname)
        if os.path.isdir(fpath):
            continue

        if fname.lower().endswith(".txt"):
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    documents.append({"name": fname, "text": f.read()})
            except Exception as e:
                st.error(f"Error reading {fname}: {e}")

        elif fname.lower().endswith(".pdf"):
            try:
                reader = PdfReader(fpath)
                text = ""
                for p in reader.pages:
                    text += (p.extract_text() or "") + "\n"
                documents.append({"name": fname, "text": text})
            except Exception as e:
                st.error(f"Error reading {fname}: {e}")

        elif fname.lower().endswith(".docx") and HAVE_DOCX2TXT:
            try:
                text = docx2txt.process(fpath)
                documents.append({"name": fname, "text": text})
            except Exception as e:
                st.error(f"Error reading {fname}: {e}")

    return documents


# -------------------------------
# Web Search (DuckDuckGo with restrictions)
# -------------------------------
OFFICIAL_SITES = [
    "site:dishahabitat.com",
    "site:dishapursuitofsunshine.com",
    "site:dishapursuitoftheelements.com",
    "site:dishapursuitoftheelements.org",
    "site:https://www.dishahabitat.com/project/disha-courtyard"
]

REAL_ESTATE_SITES = [
    "site:99acres.com",
    "site:magicbricks.com",
    "site:commonfloor.com",
    "site:housing.com"
]

def expand_abbreviations(query: str) -> str:
    for abbr, full_name in PROJECT_ABBREVIATIONS.items():
        if abbr in query:
            query = query.replace(abbr, full_name)
    return query

def retrieve_web_context(query: str, max_results: int = 15, search_floor_plans: bool = True) -> str:
    try:
        with DDGS() as ddgs:
            # If user asks about projects, automatically add "floor plan" to the query
            full_query = query
            if search_floor_plans:
                full_query += " floor plan"
            site_filter = " OR ".join(OFFICIAL_SITES + REAL_ESTATE_SITES)
            full_query = f"{full_query} {site_filter}"
            results = list(ddgs.text(full_query, max_results=max_results))
    except Exception as e:
        return f"Error retrieving web context: {e}"

    # If no results, fallback to general search
    if not results:
        try:
            with DDGS() as ddgs:
                results = list(ddgs.text(query + " floor plan", max_results=10))
        except Exception as e:
            return f"Error in fallback search: {e}"

    if not results:
        return ""

    out = []
    for r in results[:max_results]:
        title = r.get("title", "")
        snippet = r.get("body", "")
        href = r.get("href", "")

        # Mark possible floor plan links (images or PDFs)
        if any(href.lower().endswith(ext) for ext in [".pdf", ".jpg", ".jpeg", ".png", ".webp"]):
            out.append(f"[FLOOR PLAN] {title}\n{snippet}\n{href}")
        else:
            out.append(f"[WEB] {title}\n{snippet}\n{href}")

    return "\n\n".join(out)

ALLOWED_TOPICS = [
    "disha", "disha projects", "disha habitat", "disha builders",
    "DCY", "DCP", "DPW", "DWG", "DPE"
]

def guardrails_check(query: str) -> bool:
    query_lower = query.lower()
    return any(kw.lower() in query_lower for kw in ALLOWED_TOPICS)

# -------------------------------
# Get LLM response
# -------------------------------
def get_response(prompt, context=""):
    chat_completion = client.chat.completions.create(
        messages=[
            {"role": "system",
             "content": "You are a helpful assistant. Answer only about Disha Habitat, builders, or apartments, with a focus on the latest projects."},
            {"role": "user", "content": f"{prompt}\n\nContext:\n{context}"}
        ],
        model="openai/gpt-oss-120b",
        temperature=0.2,
        max_tokens=4000,
        top_p=0.7
    )
    return chat_completion.choices[0].message.content

# -------------------------------
# Streamlit UI
# -------------------------------
st.set_page_config(page_title="Disha Assistant", page_icon="🏢", layout="wide")
st.title("🏢 Disha Habitat Assistant")

# Load documents once
documents = load_documents()
if documents:
    st.sidebar.success(f"Loaded {len(documents)} preloaded documents.")
else:
    st.sidebar.warning("⚠️ No preloaded documents found. Place PDFs/DOCX/TXT files in the preloaded_docs/ folder.")

query = st.text_input("Ask me about Disha Habitat")

if st.button("Submit"):
    if not guardrails_check(query):
        st.error("❌ Query rejected: Only questions related to Disha Habitat")
    else:
        with st.spinner("Fetching response..."):
            # Context from docs
            doc_context = "\n".join([d["text"] for d in documents[:2]])  # just sample few docs

            # Context from web
            web_context = retrieve_web_context(query)

            # Combine context
            full_context = f"--- Documents ---\n{doc_context}\n\n--- Web ---\n{web_context}"

            # Get LLM response
            response = get_response(query, full_context)
            st.subheader("Answer")
            st.write(response)

