import json

import pytest

from cortex.nucleus.tool_selection import matched_groups, select_tools
from cortex.tools.registry import register_defaults


@pytest.fixture(scope="module")
def catalogue():
    return register_defaults().catalogue()


@pytest.mark.parametrize(
    "text, expected",
    [
        ("gastei 12 reais de uber", {"finance"}),
        ("quanto gastei esse mês?", {"finance"}),
        ("adiciona na inbox: testar", {"inbox"}),
        ("quais oportunidades eu tenho?", {"radar", "email"}),
        ("conheci a Leíla do CNPEM", {"contact", "email"}),
        ("escreve a resposta pro formulário do Thiel", {"answer", "radar"}),
        ("testei o sensor no protótipo", {"lab"}),
        ("marca a tarefa 2 como feita", {"focus"}),
    ],
)
def test_matched_groups(text, expected):
    assert expected <= matched_groups(text)


def test_every_tool_belongs_to_a_known_group(catalogue):
    from cortex.nucleus.tool_selection import GROUP_KEYWORDS, group_of

    unknown = sorted({group_of(t["name"]) for t in catalogue} - set(GROUP_KEYWORDS))
    assert not unknown, f"grupos sem palavras-chave em tool_selection.py: {unknown}"


def test_selected_payload_fits_free_tier(catalogue):
    def size(tools, schema):
        return sum(len(t["name"]) + len(t["description"]) + (len(json.dumps(t["schema"])) if schema else 0) for t in tools)

    tools, schema = select_tools(catalogue, "quais oportunidades eu tenho e quem precisa de follow-up?")
    assert schema and {t["name"] for t in tools} >= {"opportunity.list", "contact.followups"}
    assert size(tools, schema) < 9000

    tools, schema = select_tools(catalogue, "oi tudo bem")
    assert not schema and len(tools) == len(catalogue)
    assert size(tools, schema) < 12000

    # pedido curto que depende da conversa
    tools, schema = select_tools(catalogue, "e o do Renato?", context="usuario: quem precisa de follow-up?")
    assert schema and any(t["name"].startswith("contact.") for t in tools)
