"""Smart Document Search & Find All Occurrences - Streamlit entry point."""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from database.db import Database
from modules.document_parser import ingest_document
from modules.occurrence_finder import SearchError, execute_search
from modules.smart_search import GroqClient, GroqError, sbert_available
from utils import ui_components as ui
from utils.file_handler import validate_upload
from utils.helpers import (DEFAULT_SETTINGS, db_path, get_secret, human_size, is_streamlit_cloud, sha256_bytes)

st.set_page_config(page_title="Smart Document Search", page_icon="🔎", layout="wide")
ui.inject_css()

NAV = ["Dashboard", "Upload Documents", "Search Documents", "Find All Occurrences",
       "Search Results", "Document Library", "Search History", "Settings"]
ICONS = {"Dashboard": "📊", "Upload Documents": "📤", "Search Documents": "🔎", "Find All Occurrences": "🎯",
         "Search Results": "📑", "Document Library": "📚", "Search History": "🕘", "Settings": "⚙️"}


@st.cache_resource
def get_db(path: str) -> Database:
    return Database(path)


db = get_db(str(db_path()))
S = {**DEFAULT_SETTINGS, **db.get_settings()}
ss = st.session_state
ss.setdefault("nav", "Dashboard")
ss.setdefault("uploader_key", 0)
ss.setdefault("smart_cache", {})
ss.setdefault("last_result", None)


def goto(page: str):
    ss.nav = page


def groq_key():
    return get_secret("GROQ_API_KEY") or ss.get("session_groq_key") or None


# ------------------------------------------------------------------ shared helpers
def scope_filters(prefix: str, docs: list):
    """Document + file-type filters. Returns (doc_ids, file_types)."""
    names = {d["id"]: f"{d['name']} ({d['file_type']})" for d in docs}
    with st.expander("🔧 Filters: file types & documents", expanded=False):
        types = st.multiselect("File types (empty = all)", sorted({d["file_type"] for d in docs}), key=f"{prefix}_types")
        picked = st.multiselect("Documents (empty = all)", list(names), format_func=lambda i: names[i],
                                key=f"{prefix}_docs_{db.version()}")
    ids = [d["id"] for d in docs if (not picked or d["id"] in picked) and (not types or d["file_type"] in types)]
    return ids, types


def run_and_store(params: dict, origin: str):
    bar = st.progress(0.0, text="Starting search…")

    def cb(i, n, name):
        bar.progress(min(i / max(n, 1), 1.0), text=f"Searching {name} ({i}/{n})")

    try:
        with st.spinner("Searching all documents…"):
            res = execute_search(db, params, S, groq_key(), ss.smart_cache, cb)
    except SearchError as exc:
        bar.empty()
        st.error(str(exc))
        return None
    except Exception as exc:
        bar.empty()
        st.error(f"Search failed: {exc}")
        return None
    bar.empty()
    res["origin"] = origin
    db.add_search(res)
    ss.last_result = res
    n = res["stats"]["total_occurrences"]
    if n:
        st.success(f"Found **{n:,}** occurrence(s) in **{res['stats']['docs_with_matches']}** document(s) "
                   f"({res['duration_s']}s).")
    else:
        st.info("Search finished with no matches.")
    return res


def keyword_form(prefix: str, mode: str, button: str, docs: list):
    with st.form(f"{prefix}_form"):
        query = st.text_area("Keywords or phrases", key=f"{prefix}_q", height=90,
                             placeholder='e.g.  contract, "termination clause", invoice\n(separate with commas / new lines; "quotes" keep a phrase together)')
        c1, c2, c3, c4 = st.columns(4)
        case = c1.checkbox("Case sensitive", key=f"{prefix}_case")
        whole = c2.checkbox("Whole word only", key=f"{prefix}_whole")
        split = c3.checkbox("Split spaces into separate keywords", key=f"{prefix}_split")
        req_all = c4.checkbox("Paragraph must contain ALL keywords", key=f"{prefix}_all")
        ids, types = scope_filters(prefix, docs)
        submitted = st.form_submit_button(button, type="primary", key=f"{prefix}_go")
    if submitted:
        return run_and_store({"mode": mode, "query": query, "case_sensitive": case, "whole_word": whole,
                              "split_spaces": split, "require_all": req_all, "doc_ids": ids, "file_types": types,
                              "context_chars": S["context_chars"]}, prefix)
    return None


def need_docs() -> list | None:
    docs = db.list_documents()
    if not docs:
        st.info("No documents yet. Upload some first.")
        st.button("Go to Upload Documents", on_click=goto, args=("Upload Documents",), key=f"need_{ss.nav}")
        return None
    return docs


# --------------------------------------------------------------------------- pages
def page_dashboard():
    st.title("📊 Dashboard")
    st.caption("Search every occurrence of any keyword across all your documents.")
    stt = db.stats()
    c = st.columns(4)
    c[0].metric("Documents", stt["documents"])
    c[1].metric("Searchable passages", f"{stt['segments']:,}")
    c[2].metric("Characters indexed", f"{stt['characters']:,}")
    c[3].metric("Searches run", stt["searches"])
    a, b = st.columns(2)
    with a:
        st.subheader("Documents by type")
        if stt["by_type"]:
            st.bar_chart(pd.Series(stt["by_type"], name="Documents"))
        else:
            st.caption("Nothing uploaded yet.")
    with b:
        st.subheader("Recent searches")
        hist = db.list_history(8)
        if hist:
            st.dataframe(pd.DataFrame([{"When (UTC)": h["searched_at"], "Query": h["query"][:60], "Mode": h["mode"],
                                        "Occurrences": h["total_occurrences"]} for h in hist]),
                         hide_index=True, width="stretch")
        else:
            st.caption("No searches yet.")
    st.subheader("Quick actions")
    q = st.columns(4)
    q[0].button("📤 Upload documents", on_click=goto, args=("Upload Documents",), key="qa1", width="stretch")
    q[1].button("🎯 Find all occurrences", on_click=goto, args=("Find All Occurrences",), key="qa2", width="stretch")
    q[2].button("🔎 Smart search", on_click=goto, args=("Search Documents",), key="qa3", width="stretch")
    q[3].button("📚 Document library", on_click=goto, args=("Document Library",), key="qa4", width="stretch")


def page_upload():
    st.title("📤 Upload Documents")
    st.caption(f"PDF, DOCX, XLSX and TXT · max {S['max_file_mb']} MB per file · duplicates are detected automatically.")
    files = st.file_uploader("Drop files here", type=["pdf", "docx", "xlsx", "txt"], accept_multiple_files=True,
                             key=f"uploader_{ss.uploader_key}")
    ocr = st.checkbox("Use OCR for scanned PDF pages (needs Tesseract)", value=S["ocr_enabled"], key="up_ocr")
    queue, seen = [], set()
    if files:
        rows = []
        for f in files:
            data = f.getvalue()
            ok, ftype, msg = validate_upload(f.name, data, S["max_file_mb"])
            dig = sha256_bytes(data)
            if ok and (db.find_by_hash(dig) or dig in seen):
                ok, msg = False, "Duplicate - already indexed (will be skipped)."
            elif ok:
                seen.add(dig)
                queue.append((f.name, data))
            rows.append({"File": f.name, "Type": ftype or "?", "Size": human_size(len(data)),
                         "Status": "✅ Ready" if ok else f"⚠️ {msg}"})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    if st.button(f"Process & index {len(queue)} file(s)", type="primary", disabled=not queue, key="up_go"):
        report, bar = [], st.progress(0.0)
        for i, (name, data) in enumerate(queue, start=1):
            bar.progress(i / len(queue), text=f"Extracting {name} ({i}/{len(queue)})")
            r = ingest_document(db, name, data, ocr=ocr, ocr_language=S["ocr_language"], max_mb=S["max_file_mb"])
            report.append({"File": name, "Result": r["status"].title(), "Passages": r["segments"], "Details": r["message"]})
        bar.empty()
        ss.upload_report = report
        ss.uploader_key += 1
        ss.smart_cache.clear()
        st.rerun()
    rep = ss.get("upload_report")
    if rep:
        ok = sum(r["Result"] == "Indexed" for r in rep)
        (st.success if ok == len(rep) else st.warning)(f"{ok} of {len(rep)} file(s) indexed.")
        st.dataframe(pd.DataFrame(rep), hide_index=True, width="stretch")
        c1, c2 = st.columns(2)
        c1.button("Clear report", key="up_clear", on_click=lambda: ss.pop("upload_report", None))
        c2.button("Search now →", key="up_search", on_click=goto, args=("Find All Occurrences",))
    st.divider()
    st.subheader("Indexed documents")
    docs = db.list_documents()
    if docs:
        st.dataframe(pd.DataFrame([{"Name": d["name"], "Type": d["file_type"], "Size": human_size(d["size_bytes"]),
                                    "Passages": d["segment_count"], "Status": "Indexed", "Uploaded (UTC)": d["uploaded_at"]}
                                   for d in docs]), hide_index=True, width="stretch")
        st.caption("Remove documents from the **Document Library**.")


def page_search():
    st.title("🔎 Search Documents")
    docs = need_docs()
    if docs is None:
        return
    t1, t2 = st.tabs(["Exact Keyword Search", "Smart Search"])
    with t1:
        res = keyword_form("kw", "keyword", "Search", docs)
        if res is None and ss.last_result and ss.last_result.get("origin") == "kw":
            res = ss.last_result
        if res:
            ui.results_browser(res, db, "kwr", S["results_per_page"])
    with t2:
        st.caption("Ask in natural language. Finds related passages even without exact words; exact hits are labelled separately.")
        key = groq_key()
        with st.form("sm_form"):
            query = st.text_area("Your question or topic", key="sm_q", height=90,
                                 placeholder="e.g. What are the penalties for paying late?")
            c1, c2, c3 = st.columns(3)
            min_score = c1.slider("Minimum relevance", 0.02, 0.60, float(S["min_semantic_score"]), 0.01, key="sm_min")
            max_res = c2.number_input("Max results (0 = all above threshold)", 0, 100000, 0, key="sm_max")
            split = c3.checkbox("Split spaces into separate exact keywords", key="sm_split")
            g1, g2 = st.columns(2)
            use_exp = g1.checkbox("Expand query with Groq", value=bool(key), disabled=not key, key="sm_exp")
            explain = g2.checkbox("AI explanation from top passages (sends excerpts to Groq)", disabled=not key, key="sm_expl")
            if not key:
                st.caption("Groq not configured – using TF-IDF + built-in thesaurus. Add GROQ_API_KEY in Settings/secrets.")
            ids, types = scope_filters("sm", docs)
            go = st.form_submit_button("Smart search", type="primary", key="sm_go")
        res = None
        if go:
            res = run_and_store({"mode": "smart", "query": query, "min_score": min_score, "max_results": int(max_res),
                                 "split_spaces": split, "use_groq_expansion": use_exp, "explain": explain,
                                 "doc_ids": ids, "file_types": types}, "sm")
        elif ss.last_result and ss.last_result.get("origin") == "sm":
            res = ss.last_result
        if res:
            ui.results_browser(res, db, "smr", S["results_per_page"])


def page_find_all():
    st.title("🎯 Find All Occurrences")
    st.caption("Every match in every selected document — no first-match stop, no result cap.")
    docs = need_docs()
    if docs is None:
        return
    res = keyword_form("fa", "all", "Find all occurrences", docs)
    if res is None and ss.last_result and ss.last_result.get("origin") == "fa":
        res = ss.last_result
    if res:
        ui.results_browser(res, db, "far", S["results_per_page"])


def page_results():
    st.title("📑 Search Results")
    p = ss.pop("pending_rerun", None)
    if p:
        run_and_store(p, "hist")
    res = ss.last_result
    if not res:
        st.info("Run a search first.")
        c1, c2 = st.columns(2)
        c1.button("Find All Occurrences", on_click=goto, args=("Find All Occurrences",), key="sr_a")
        c2.button("Smart Search", on_click=goto, args=("Search Documents",), key="sr_b")
        return
    st.markdown(f"**Query:** `{res['query']}` · **Mode:** {res['mode']} · {res['created_at']} UTC · {res['duration_s']}s")
    ui.results_browser(res, db, "res", S["results_per_page"])


def page_library():
    st.title("📚 Document Library")
    docs = need_docs()
    if docs is None:
        return
    flt = st.text_input("Filter by name", key="lib_f")
    shown = [d for d in docs if flt.lower() in d["name"].lower()]
    st.dataframe(pd.DataFrame([{"ID": d["id"], "Name": d["name"], "Type": d["file_type"], "Size": human_size(d["size_bytes"]),
                                "Pages/Sheets": d["page_count"], "Passages": d["segment_count"], "OCR": "yes" if d["ocr_used"] else "",
                                "Uploaded (UTC)": d["uploaded_at"], "Notes": d["warnings"]} for d in shown]),
                 hide_index=True, width="stretch")
    if not shown:
        return
    names = {d["id"]: f"{d['name']} (#{d['id']})" for d in shown}
    did = st.selectbox("Select a document", list(names), format_func=lambda i: names[i], key="lib_sel")
    doc = db.get_document(did)
    c1, c2, c3 = st.columns([1, 1, 2])
    raw = db.get_file(did)
    if raw:
        c1.download_button("⬇️ Download original", raw, doc["name"], key="lib_dl")
    confirm = c3.checkbox("Confirm removal", key=f"lib_conf_{did}")
    if c2.button("🗑️ Remove", disabled=not confirm, key="lib_rm"):
        db.delete_documents([did])
        ss.smart_cache.clear()
        st.success(f"Removed {doc['name']}")
        st.rerun()
    with st.expander("Preview", expanded=True):
        ui.render_doc_preview(db, did, [], [], key=f"lib_prev_{did}")
    with st.expander("⚠️ Remove ALL documents"):
        ok = st.checkbox("I understand this deletes every document", key="lib_all_conf")
        if st.button("Delete all documents", disabled=not ok, key="lib_all"):
            db.delete_documents([d["id"] for d in docs])
            ss.smart_cache.clear()
            st.rerun()


def page_history():
    st.title("🕘 Search History")
    hist = db.list_history()
    if not hist:
        st.info("No searches yet.")
        return
    df = pd.DataFrame([{"ID": h["id"], "When (UTC)": h["searched_at"], "Query": h["query"], "Mode": h["mode"],
                        "Occurrences": h["total_occurrences"], "Docs w/ matches": h["docs_with_matches"],
                        "Docs searched": h["docs_searched"], "Exact": h["exact_matches"], "Semantic": h["semantic_matches"],
                        "ms": h["duration_ms"]} for h in hist])
    st.dataframe(df, hide_index=True, width="stretch")
    st.download_button("⬇️ Export history (CSV)", df.to_csv(index=False).encode("utf-8-sig"), "search_history.csv", key="h_exp")
    sid = st.selectbox("Select a search", [h["id"] for h in hist],
                       format_func=lambda i: next(f"#{h['id']} · {h['query'][:50]}" for h in hist if h["id"] == i), key="h_sel")
    h = db.get_history(sid)
    with st.expander("Per-document counts from that search"):
        st.dataframe(pd.DataFrame(db.history_docs(sid)), hide_index=True, width="stretch")
    c1, c2, c3 = st.columns(3)
    c1.button("🔁 Re-run this search", key="h_rerun", on_click=lambda: (ss.__setitem__("pending_rerun", json.loads(h["params"])), goto("Search Results")))
    c2.button("🗑️ Delete this entry", key="h_del", on_click=lambda: db.delete_history([sid]))
    c3.button("🧹 Clear all history", key="h_clear", on_click=lambda: db.delete_history(None))


def page_settings():
    st.title("⚙️ Settings")
    if is_streamlit_cloud():
        st.warning("**Streamlit Cloud storage is ephemeral.** The database and uploaded files are lost when the app restarts "
                   "or is redeployed. Use *Backup & restore* below regularly (see README for durable options).")
    st.caption(f"Database: `{db.path}` · {human_size(db.file_size())}")
    with st.form("settings_form"):
        st.subheader("General")
        c1, c2, c3 = st.columns(3)
        max_mb = c1.number_input("Max upload size (MB)", 1, 200, int(S["max_file_mb"]))
        per_page = c2.selectbox("Results per page", [10, 25, 50, 100, 250], index=[10, 25, 50, 100, 250].index(S["results_per_page"]) if S["results_per_page"] in (10, 25, 50, 100, 250) else 1)
        ctx = c3.number_input("Surrounding-text characters", 50, 1000, int(S["context_chars"]), step=50)
        o1, o2 = st.columns(2)
        ocr = o1.checkbox("OCR scanned PDFs by default", value=S["ocr_enabled"])
        ocr_lang = o2.text_input("OCR language code", S["ocr_language"])
        st.subheader("Smart search")
        s1, s2, s3 = st.columns(3)
        backends = ["tfidf"] + (["sbert"] if sbert_available() else [])
        backend = s1.selectbox("Semantic backend", backends, index=backends.index(S["semantic_backend"]) if S["semantic_backend"] in backends else 0,
                               help="Sentence-Transformers appears when installed (requirements-optional.txt).")
        sbert_model = s2.text_input("Sentence-Transformers model", S["sbert_model"])
        model = s3.text_input("Groq model", S["groq_model"])
        saved = st.form_submit_button("Save settings", type="primary", key="set_save")
    if saved:
        db.set_settings({"max_file_mb": int(max_mb), "results_per_page": int(per_page), "context_chars": int(ctx),
                         "ocr_enabled": ocr, "ocr_language": ocr_lang.strip() or "eng", "semantic_backend": backend,
                         "sbert_model": sbert_model.strip(), "groq_model": model.strip()})
        ss.smart_cache.clear()
        st.success("Settings saved.")
        st.rerun()

    st.subheader("Groq API")
    if get_secret("GROQ_API_KEY"):
        st.success("API key loaded from secrets (value hidden).")
    else:
        st.info("No key in secrets. Add `GROQ_API_KEY` to `.streamlit/secrets.toml` / Streamlit Cloud Secrets, "
                "or paste one below for this browser session only (never stored).")
        ss.session_groq_key = st.text_input("Session-only Groq key", type="password", value=ss.get("session_groq_key", ""), key="set_gk") or None
    if groq_key() and st.button("Test Groq connection", key="set_gtest"):
        try:
            out = GroqClient(groq_key(), S["groq_model"]).expand_query("contract")
            st.success(f"Connected. Sample expansion: {', '.join(out) or '(none)'}")
        except GroqError as exc:
            st.error(str(exc))

    st.subheader("Backup & restore")
    b1, b2 = st.columns(2)
    with b1:
        if st.button("Prepare backup", key="set_bk"):
            ss.backup_bytes = db.backup_bytes()
        if ss.get("backup_bytes"):
            st.download_button("⬇️ Download database backup", ss.backup_bytes, "documents_backup.db", key="set_bkdl")
    with b2:
        up = st.file_uploader("Restore from backup (.db)", type=["db"], key="set_restore_file")
        if up and st.button("Restore (replaces current data)", key="set_restore"):
            try:
                db.restore_from_bytes(up.getvalue())
                ss.smart_cache.clear()
                ss.last_result = None
                st.success("Database restored.")
            except Exception as exc:
                st.error(f"Restore failed: {exc}")
    st.subheader("Maintenance")
    m1, m2 = st.columns(2)
    if m1.button("Optimize database (VACUUM)", key="set_vac"):
        db.vacuum()
        st.success("Done.")
    with m2:
        sure = st.text_input("Type DELETE to wipe all data", key="set_wipe_txt")
        if st.button("Wipe everything", disabled=sure != "DELETE", key="set_wipe"):
            db.clear_all()
            ss.smart_cache.clear()
            ss.last_result = None
            st.success("All documents and history deleted.")


# ------------------------------------------------------------------------ router
with st.sidebar:
    st.markdown("## 🔎 Smart Doc Search")
    st.radio("Navigation", NAV, key="nav", format_func=lambda n: f"{ICONS[n]}  {n}", label_visibility="collapsed")
    st.divider()
    _s = db.stats()
    st.caption(f"{_s['documents']} document(s) · {_s['segments']:,} passages")
    if is_streamlit_cloud():
        st.caption("⚠️ Cloud storage is ephemeral – back up in Settings.")

{"Dashboard": page_dashboard, "Upload Documents": page_upload, "Search Documents": page_search,
 "Find All Occurrences": page_find_all, "Search Results": page_results, "Document Library": page_library,
 "Search History": page_history, "Settings": page_settings}[ss.nav]()
