"""Streamlit queue dashboard (port 8501). Thin view: the aggregation is in dashboard_data.py.

pip install -e ".[dashboard]"
streamlit run src/vh_triage/dashboard.py --server.port 8501
"""

import streamlit as st
from vh_core.contracts import Queue
from vh_core.db import connect

from vh_triage.dashboard_data import summarise_cases
from vh_triage.postgres import PostgresCaseRepository
from vh_triage.repository import RepositoryError

ALL_QUEUES = "all"
MAX_ROWS = 200

st.set_page_config(page_title="Fila de reclamações", layout="wide")
st.title("Fila de reclamações")

choice = st.sidebar.selectbox("Fila", [ALL_QUEUES, *[queue.value for queue in Queue]])
queue_filter = None if choice == ALL_QUEUES else Queue(choice)

try:
    cases = PostgresCaseRepository(connect).list_cases(queue=queue_filter, limit=MAX_ROWS)
except RepositoryError as exc:
    st.error(str(exc))
    st.stop()

summary = summarise_cases(cases)
st.metric("Casos exibidos", summary.total)
left, right = st.columns(2)
left.subheader("Casos por fila")
left.bar_chart(summary.per_queue)
right.subheader("Casos por urgência")
right.bar_chart(summary.per_urgency)
st.subheader("Resumos para o atendente")
st.dataframe(list(summary.rows), use_container_width=True, hide_index=True)
