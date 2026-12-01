"""Streamlit panel. Run: ``streamlit run src/vh_agent/panel/app.py --server.port 8504``.

Environment: VH_AGENT_API_URL (default http://localhost:8004), VH_AGENT_OPERATOR_TOKEN,
VH_AGENT_OPERATOR_ID. Approving or rejecting calls the API, which re-checks the
guardrails and does the write.
"""

import os

import streamlit as st

from vh_agent.observability import summarize
from vh_agent.panel.client import AgentApiClient, PanelApiError

DEFAULT_API_URL = "http://localhost:8004"


def _client() -> AgentApiClient | None:
    token = os.environ.get("VH_AGENT_OPERATOR_TOKEN", "")
    operator = os.environ.get("VH_AGENT_OPERATOR_ID", "") or st.sidebar.text_input("Operador")
    if not token or not operator:
        st.sidebar.warning("Defina VH_AGENT_OPERATOR_TOKEN e o operador.")
        return None
    return AgentApiClient(os.environ.get("VH_AGENT_API_URL", DEFAULT_API_URL), token, operator)


def _approvals_page(client: AgentApiClient) -> None:
    st.header("Aprovações pendentes")
    approvals = client.pending_approvals()
    if not approvals:
        st.info("Nenhuma aprovação pendente.")
    for approval in approvals:
        proposal = approval.proposal
        with st.container(border=True):
            st.subheader(f"Caso {approval.case_id} · {proposal.action.value}")
            if proposal.amount is not None:
                st.metric("Valor (R$)", f"{proposal.amount:.2f}")
            st.write(proposal.justification)
            for citation in proposal.citations:
                st.caption(f"{citation.source} · {citation.section}: {citation.quote}")
            if proposal.customer_reply:
                st.text_area(
                    "Resposta ao cliente",
                    proposal.customer_reply,
                    disabled=True,
                    key=f"reply-{approval.approval_id}",
                )
            approve, reject = st.columns(2)
            if approve.button("Aprovar", key=f"ok-{approval.approval_id}", type="primary"):
                client.approve(approval.approval_id)
                st.rerun()
            if reject.button("Rejeitar", key=f"no-{approval.approval_id}"):
                client.reject(approval.approval_id)
                st.rerun()


def _observability_page(client: AgentApiClient) -> None:
    st.header("Observabilidade")
    stats = summarize(client.recent_runs())
    if stats.total == 0:
        st.info("Nenhuma execução registrada ainda.")
        return
    cols = st.columns(4)
    cols[0].metric("Execuções", stats.total)
    cols[1].metric("Taxa de sucesso", f"{stats.success_rate:.0%}")
    cols[2].metric("Custo médio (US$)", f"{stats.avg_cost_usd:.4f}")
    cols[3].metric("Passos médios", f"{stats.avg_steps:.1f}")
    st.subheader("Desfechos")
    st.bar_chart(stats.outcomes)
    st.subheader("Motivos de falha")
    st.bar_chart(stats.failure_reasons) if stats.failure_reasons else st.caption("Sem falhas.")
    st.subheader("Regras violadas pelo agente")
    st.bar_chart(stats.violations) if stats.violations else st.caption("Nenhuma violação.")


def main() -> None:
    st.set_page_config(page_title="Agente de casos · Varejo Horizonte", layout="wide")
    client = _client()
    if client is None:
        return
    page = st.sidebar.radio("Página", ["Aprovações", "Observabilidade"])
    try:
        _approvals_page(client) if page == "Aprovações" else _observability_page(client)
    except PanelApiError as exc:
        st.error(str(exc))


main()
