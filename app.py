import io
import pandas as pd
import streamlit as st

from database.db import (
    init_db, add_document, list_documents, delete_document,
    search_history, save_search
)
from modules.document_parser import parse_document
from modules.occurrence_finder import find_all_occurrences
from modules.result_processor import results_to_dataframe, export_excel

st.set_page_config(page_title="Smart Document Search", page_icon="📚", layout="wide")
init_db()

st.title("📚 Smart Document Search")
st.caption("Upload documents, search every occurrence, and export complete results.")

with st.sidebar:
    st.header("Navigation")
    page = st.radio(
        "Go to",
        ["Dashboard", "Upload Documents", "Find All Occurrences",
         "Document Library", "Search History", "Settings"]
    )
    st.divider()
    st.caption("Local MVP · SQLite database")

docs = list_documents()

if page == "Dashboard":
    st.header("Dashboard")
    c1, c2, c3 = st.columns(3)
    c1.metric("Documents in library", len(docs))
    c2.metric("PDF / Word / Excel / Text", sum(1 for d in docs))
    c3.metric("Database", "SQLite")
    st.info(
        "Upload PDF, DOCX, XLSX, or TXT files. The exact search engine "
        "checks every indexed text segment and returns every occurrence."
    )
    if docs:
        st.subheader("Recent documents")
        st.dataframe(
            pd.DataFrame([{
                "Document": d["name"], "Type": d["file_type"].upper(),
                "Size (KB)": round(d["file_size"] / 1024, 1),
                "Uploaded": d["uploaded_at"]
            } for d in docs[:10]]),
            use_container_width=True, hide_index=True
        )

elif page == "Upload Documents":
    st.header("Upload Documents")
    uploads = st.file_uploader(
        "Select one or more documents",
        type=["pdf", "docx", "xlsx", "txt"],
        accept_multiple_files=True,
        help="Maximum file size is controlled by Streamlit configuration."
    )
    if st.button("Process and save documents", type="primary", disabled=not uploads):
        progress = st.progress(0)
        status = st.empty()
        added, skipped, errors = [], [], []
        for i, uploaded in enumerate(uploads):
            try:
                raw = uploaded.getvalue()
                parsed = parse_document(uploaded.name, raw)
                outcome = add_document(
                    name=uploaded.name,
                    file_type=uploaded.name.rsplit(".", 1)[-1].lower(),
                    file_size=len(raw),
                    file_bytes=raw,
                    segments=parsed,
                )
                if outcome["status"] == "added":
                    added.append(uploaded.name)
                else:
                    skipped.append(uploaded.name)
            except Exception as exc:
                errors.append((uploaded.name, str(exc)))
            progress.progress((i + 1) / len(uploads))
            status.write(f"Processed {i + 1} of {len(uploads)}")
        if added:
            st.success(f"Added {len(added)} document(s): {', '.join(added)}")
        if skipped:
            st.warning(f"Skipped duplicate document(s): {', '.join(skipped)}")
        for name, error in errors:
            st.error(f"{name}: {error}")
        st.rerun()

elif page == "Find All Occurrences":
    st.header("Find All Occurrences")
    st.write("Enter one or more keywords or phrases. Put each query on a separate line.")
    query_text = st.text_area(
        "Keywords / phrases",
        placeholder="climate change\nartificial intelligence\nrisk assessment",
        height=110
    )
    doc_options = {f'{d["name"]} ({d["id"]})': d["id"] for d in docs}
    selected = st.multiselect(
        "Limit search to selected documents (leave empty to search all)",
        list(doc_options.keys())
    )
    case_sensitive = st.checkbox("Case-sensitive search", value=False)
    if st.button("Find all occurrences", type="primary"):
        queries = [q.strip() for q in query_text.splitlines() if q.strip()]
        if not queries:
            st.warning("Enter at least one keyword or phrase.")
        elif not docs:
            st.warning("Upload documents before searching.")
        else:
            ids = [doc_options[x] for x in selected] if selected else None
            results = find_all_occurrences(
                queries, document_ids=ids, case_sensitive=case_sensitive
            )
            save_search("\n".join(queries), len(results), "exact")
            st.session_state["latest_results"] = results
            st.session_state["latest_queries"] = queries

    results = st.session_state.get("latest_results", [])
    if results:
        df = results_to_dataframe(results)
        matched_docs = df["Document"].nunique() if not df.empty else 0
        a, b, c = st.columns(3)
        a.metric("Total occurrences", len(results))
        b.metric("Documents with matches", matched_docs)
        c.metric("Search terms", len(st.session_state.get("latest_queries", [])))
        st.dataframe(df, use_container_width=True, hide_index=True)
        csv_data = df.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            "Download all results as CSV", csv_data,
            "all_occurrences.csv", "text/csv"
        )
        xlsx_data = export_excel(df)
        st.download_button(
            "Download all results as Excel", xlsx_data,
            "all_occurrences.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    elif "latest_results" in st.session_state:
        st.info("No occurrences found for the latest search.")

elif page == "Document Library":
    st.header("Document Library")
    if not docs:
        st.info("No documents uploaded yet.")
    else:
        for d in docs:
            left, mid, right = st.columns([5, 2, 1])
            left.write(f"**{d['name']}**")
            mid.caption(f"{d['file_type'].upper()} · {d['file_size'] / 1024:.1f} KB")
            if right.button("Delete", key=f"delete_{d['id']}"):
                delete_document(d["id"])
                st.success(f"Deleted {d['name']}")
                st.rerun()

elif page == "Search History":
    st.header("Search History")
    history = search_history()
    if history:
        st.dataframe(pd.DataFrame(history), use_container_width=True, hide_index=True)
    else:
        st.info("No searches have been performed yet.")

elif page == "Settings":
    st.header("Settings")
    st.write("This starter version stores its SQLite database and original uploads locally.")
    st.warning(
        "For Streamlit Community Cloud production use, configure durable external "
        "storage. The app's local filesystem may be reset during redeployment or restart."
    )
    st.write("Groq API and semantic search are not included in this exact-search MVP.")
