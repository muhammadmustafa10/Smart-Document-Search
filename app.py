
import sys
from pathlib import Path

# --------------------------------------------------
# PROJECT PATH CONFIGURATION
# --------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parent

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import streamlit as st
import pandas as pd
import re
import hashlib
import io
from datetime import datetime

# --------------------------------------------------
# DATABASE IMPORT
# --------------------------------------------------

try:
    from database.db import (
        init_db,
        add_document,
        list_documents,
        delete_document,
        search_history,
        save_search
    )
except ImportError as e:
    st.error(
        "Database module could not be imported. "
        "Check that database/db.py and database/__init__.py "
        "exist in your GitHub repository."
    )
    st.code(str(e))
    st.stop()

# --------------------------------------------------
# DOCUMENT PARSER IMPORT
# --------------------------------------------------

try:
    from modules.document_parser import extract_document
except ImportError as e:
    st.error(
        "Document parser module could not be imported. "
        "Check modules/document_parser.py."
    )
    st.code(str(e))
    st.stop()


# --------------------------------------------------
# PAGE CONFIGURATION
# --------------------------------------------------

st.set_page_config(
    page_title="Smart Document Search",
    page_icon="📚",
    layout="wide"
)


# --------------------------------------------------
# INITIALIZE DATABASE
# --------------------------------------------------

try:
    init_db()
except Exception as e:
    st.error(f"Database initialization failed: {e}")
    st.stop()


# --------------------------------------------------
# HELPER FUNCTIONS
# --------------------------------------------------

def calculate_hash(file_bytes):
    """Generate SHA256 hash for duplicate detection."""
    return hashlib.sha256(file_bytes).hexdigest()


def find_all_occurrences(text, keyword, case_sensitive=False):
    """
    Find every occurrence of a keyword or phrase.
    Returns the matched text and character positions.
    """

    if not keyword:
        return []

    flags = 0 if case_sensitive else re.IGNORECASE

    pattern = re.compile(re.escape(keyword), flags)

    results = []

    for match in pattern.finditer(text):
        results.append({
            "matched_text": match.group(),
            "start": match.start(),
            "end": match.end()
        })

    return results


def highlight_text(text, keyword, case_sensitive=False):
    """Highlight every matching occurrence in a text snippet."""

    if not keyword:
        return text

    flags = 0 if case_sensitive else re.IGNORECASE

    pattern = re.compile(re.escape(keyword), flags)

    highlighted = pattern.sub(
        lambda match: f"**{match.group()}**",
        text
    )

    return highlighted


def get_context(text, start, end, context_length=100):
    """Return text surrounding a search result."""

    left = max(0, start - context_length)
    right = min(len(text), end + context_length)

    prefix = "..." if left > 0 else ""
    suffix = "..." if right < len(text) else ""

    return prefix + text[left:right] + suffix


# --------------------------------------------------
# HEADER
# --------------------------------------------------

st.title("📚 Smart Document Search System")

st.write(
    "Upload documents, search keywords, and find "
    "all occurrences across your document collection."
)

st.divider()


# --------------------------------------------------
# SIDEBAR
# --------------------------------------------------

st.sidebar.title("Navigation")

page = st.sidebar.radio(
    "Select Page",
    [
        "Dashboard",
        "Upload Documents",
        "Search Documents",
        "Document Library",
        "Search History",
        "About"
    ]
)


# --------------------------------------------------
# DASHBOARD
# --------------------------------------------------

if page == "Dashboard":

    st.header("Dashboard")

    try:
        documents = list_documents()

        total_documents = len(documents)

        col1, col2 = st.columns(2)

        col1.metric(
            "Total Documents",
            total_documents
        )

        col2.metric(
            "System Status",
            "Active"
        )

        st.subheader("Recent Documents")

        if documents:
            df = pd.DataFrame(documents)
            st.dataframe(
                df,
                use_container_width=True
            )
        else:
            st.info("No documents uploaded yet.")

    except Exception as e:
        st.error(f"Dashboard error: {e}")


# --------------------------------------------------
# UPLOAD DOCUMENTS
# --------------------------------------------------

elif page == "Upload Documents":

    st.header("Upload Documents")

    uploaded_files = st.file_uploader(
        "Choose your documents",
        type=["pdf", "docx", "xlsx", "txt"],
        accept_multiple_files=True
    )

    if st.button("Upload Documents", type="primary"):

        if not uploaded_files:
            st.warning("Please select at least one document.")

        else:

            success_count = 0

            for uploaded_file in uploaded_files:

                try:
                    file_bytes = uploaded_file.getvalue()

                    file_hash = calculate_hash(file_bytes)

                    # Extract document content
                    extracted_data = extract_document(
                        uploaded_file.name,
                        file_bytes
                    )

                    # Expected parser output:
                    # List of dictionaries containing:
                    # text, location

                    if not extracted_data:
                        st.warning(
                            f"No readable text found in "
                            f"{uploaded_file.name}"
                        )
                        continue

                    # Save document using the database module
                    add_document(
                        filename=uploaded_file.name,
                        file_hash=file_hash,
                        extracted_data=extracted_data
                    )

                    success_count += 1

                    st.success(
                        f"Uploaded: {uploaded_file.name}"
                    )

                except Exception as e:

                    st.error(
                        f"Error processing {uploaded_file.name}: {e}"
                    )

            st.success(
                f"Successfully processed {success_count} document(s)."
            )


# --------------------------------------------------
# SEARCH DOCUMENTS
# --------------------------------------------------

elif page == "Search Documents":

    st.header("🔎 Search Documents")

    keyword = st.text_input(
        "Enter keyword or phrase",
        placeholder="Example: Artificial Intelligence"
    )

    case_sensitive = st.checkbox(
        "Case-sensitive search",
        value=False
    )

    show_context = st.checkbox(
        "Show surrounding text",
        value=True
    )

    context_length = st.slider(
        "Context length",
        min_value=30,
        max_value=300,
        value=100
    )

    if st.button("Search All Documents", type="primary"):

        if not keyword.strip():

            st.warning("Please enter a keyword.")

        else:

            try:

                documents = list_documents()

                all_results = []

                total_occurrences = 0

                with st.spinner("Searching documents..."):

                    for document in documents:

                        document_id = document.get("id")
                        filename = document.get("filename", "Unknown")

                        # Extract stored text from database
                        extracted_data = document.get(
                            "extracted_data", []
                        )

                        for item in extracted_data:

                            text = item.get("text", "")

                            location = item.get(
                                "location", "Unknown location"
                            )

                            matches = find_all_occurrences(
                                text,
                                keyword,
                                case_sensitive
                            )

                            for match in matches:

                                total_occurrences += 1

                                if show_context:

                                    snippet = get_context(
                                        text,
                                        match["start"],
                                        match["end"],
                                        context_length
                                    )

                                else:

                                    snippet = text[
                                        match["start"]:match["end"]
                                    ]

                                all_results.append({
                                    "Document": filename,
                                    "Location": location,
                                    "Matched Text": match["matched_text"],
                                    "Position": match["start"],
                                    "Context": snippet
                                })

                # Save search history
                save_search(
                    keyword=keyword,
                    results_count=total_occurrences
                )

                st.divider()

                st.metric(
                    "Total Occurrences Found",
                    total_occurrences
                )

                st.metric(
                    "Documents Searched",
                    len(documents)
                )

                if all_results:

                    st.success(
                        f"Found {total_occurrences} occurrence(s)."
                    )

                    results_df = pd.DataFrame(all_results)

                    st.subheader("Search Results")

                    st.dataframe(
                        results_df,
                        use_container_width=True,
                        hide_index=True
                    )

                    # Detailed highlighted results
                    st.subheader("Highlighted Results")

                    for index, result in enumerate(all_results, 1):

                        with st.expander(
                            f"{index}. {result['Document']} — "
                            f"{result['Location']}"
                        ):

                            st.write(
                                f"**Matched:** {result['Matched Text']}"
                            )

                            st.write(
                                f"**Position:** {result['Position']}"
                            )

                            st.markdown(
                                highlight_text(
                                    result["Context"],
                                    keyword,
                                    case_sensitive
                                )
                            )

                    # CSV export
                    csv_data = results_df.to_csv(
                        index=False
                    ).encode("utf-8-sig")

                    st.download_button(
                        "Download CSV Results",
                        data=csv_data,
                        file_name="search_results.csv",
                        mime="text/csv"
                    )

                    # Excel export
                    excel_buffer = io.BytesIO()

                    with pd.ExcelWriter(
                        excel_buffer,
                        engine="openpyxl"
                    ) as writer:

                        results_df.to_excel(
                            writer,
                            index=False,
                            sheet_name="Search Results"
                        )

                    st.download_button(
                        "Download Excel Results",
                        data=excel_buffer.getvalue(),
                        file_name="search_results.xlsx",
                        mime=(
                            "application/vnd.openxmlformats-officedocument."
                            "spreadsheetml.sheet"
                        )
                    )

                else:

                    st.warning(
                        f"No occurrence of '{keyword}' was found."
                    )

            except Exception as e:

                st.error(f"Search error: {e}")


# --------------------------------------------------
# DOCUMENT LIBRARY
# --------------------------------------------------

elif page == "Document Library":

    st.header("📁 Document Library")

    try:

        documents = list_documents()

        if documents:

            for document in documents:

                filename = document.get(
                    "filename", "Unknown"
                )

                document_id = document.get("id")

                with st.expander(filename):

                    st.write(
                        f"Document ID: {document_id}"
                    )

                    st.write(
                        f"File hash: {document.get('file_hash', 'N/A')}"
                    )

                    if st.button(
                        f"Delete {filename}",
                        key=f"delete_{document_id}"
                    ):

                        delete_document(document_id)

                        st.success(
                            f"{filename} deleted successfully."
                        )

                        st.rerun()

        else:

            st.info("Your document library is empty.")

    except Exception as e:

        st.error(f"Library error: {e}")


# --------------------------------------------------
# SEARCH HISTORY
# --------------------------------------------------

elif page == "Search History":

    st.header("Search History")

    try:

        history = search_history()

        if history:

            history_df = pd.DataFrame(history)

            st.dataframe(
                history_df,
                use_container_width=True,
                hide_index=True
            )

        else:

            st.info("No search history available.")

    except Exception as e:

        st.error(f"History error: {e}")


# --------------------------------------------------
# ABOUT
# --------------------------------------------------

elif page == "About":

    st.header("About This Application")

    st.write("""
    **Smart Document Search System**

    This application helps users search uploaded documents
    and find all occurrences of keywords and phrases.

    **Supported formats:**
    - PDF
    - Microsoft Word (DOCX)
    - Microsoft Excel (XLSX)
    - Text files (TXT)

    **Main features:**
    - Multiple document uploads
    - Exact keyword and phrase search
    - Find all occurrences
    - Case-sensitive search
    - Search result locations
    - CSV and Excel export
    - Document library
    - Search history
    """)

    st.caption(
        "Built with Python, Streamlit, SQLite and document parsing libraries."
    )


# --------------------------------------------------
# FOOTER
# --------------------------------------------------

st.divider()

st.caption(
    f"Smart Document Search System | "
    f"© {datetime.now().year}"
)
