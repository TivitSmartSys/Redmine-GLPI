"""Tipo do Projeto: a value outside the GLPI list is written as "Outro".

Business rule given by the manager on 2026-11-18. GLPI's list was rebuilt
around a new taxonomy and 17 Redmine values (3600 issues of "Projeto de
instalação" alone) have no place in it. What is pinned here:

- a value that IS in the list is written as itself - the fallback is for
  misses only;
- a miss is written as the fallback, counts as WRITTEN (section 7 unchanged)
  and keeps the original value on the record and in the report;
- the rule lives on ONE mapping entry: every other dropdown still reports a
  miss as UNRESOLVED (rule 2 - never invent a value);
- if the fallback itself is gone from the list, the field goes back to
  UNRESOLVED instead of guessing.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config.settings import load_yaml  # noqa: E402
from transform.mapper import Mapper, Outcome  # noqa: E402

MAPPING = load_yaml("mapping.yml")
COLUMN = "plugin_fields_tipodoprojetofielddropdowns_id"
DESPESA = "plugin_fields_despesafielddropdowns_id"


class FakeDropdowns:
    def __init__(self, lists: dict[str, dict[str, int]]):
        self._lists = {k: {n.casefold(): i for n, i in v.items()} for k, v in lists.items()}

    def resolve(self, itemtype, _field, value):
        return self._lists.get(itemtype, {}).get(str(value).strip().casefold())

    def dictionary_is_empty(self, itemtype):
        return not self._lists.get(itemtype)


LISTS = {
    "PluginFieldsTipodoprojetofielddropdown": {"Engenharia": 1, "Serviço": 5, "Outro": 7},
    "PluginFieldsDespesafielddropdown": {"OPEX": 5},
}


def project(tipo=None, despesa=None):
    fields = []
    if tipo is not None:
        fields.append({"id": 1, "name": "Tipo do Projeto", "value": tipo})
    if despesa is not None:
        fields.append({"id": 2, "name": "Despesa", "value": despesa})
    return {"id": 20438, "subject": "X", "tracker": {"id": 14, "name": "Projeto"},
            "custom_fields": fields}


def c15(issue, lists=LISTS):
    mapper = Mapper(mapping=MAPPING, status_resolver=None, user_resolver=None,
                    dropdown_resolver=FakeDropdowns(lists))
    return mapper.map_section(issue, "container15", sweep=False)


def record(result, column):
    return next(r for r in result.records if r.target_column == column)


def test_valor_da_lista_e_gravado_como_ele_mesmo():
    result = c15(project("serviço"))
    rec = record(result, COLUMN)
    assert result.payload[COLUMN] == 5
    assert rec.outcome is Outcome.WRITTEN and not rec.fallback_from


def test_valor_fora_da_lista_vira_outro_e_guarda_o_original():
    result = c15(project("Projeto de instalação"))
    rec = record(result, COLUMN)
    assert result.payload[COLUMN] == 7
    assert rec.outcome is Outcome.WRITTEN
    assert rec.fallback_from == "Projeto de instalação"
    assert rec.fallback_to == "Outro"
    assert "Projeto de instalação" in rec.detail


def test_vazio_continua_vazio_e_nao_vira_outro():
    result = c15(project(""))
    assert COLUMN not in result.payload
    assert record(result, COLUMN).outcome is Outcome.EMPTY_SOURCE


def test_so_tipo_do_projeto_tem_valor_padrao():
    result = c15(project(despesa="Inexistente"))
    assert DESPESA not in result.payload
    assert record(result, DESPESA).outcome is Outcome.UNRESOLVED


def test_sem_outro_na_lista_volta_a_nao_resolvido():
    lists = {"PluginFieldsTipodoprojetofielddropdown": {"Engenharia": 1}}
    result = c15(project("Projeto de instalação"), lists)
    rec = record(result, COLUMN)
    assert COLUMN not in result.payload
    assert rec.outcome is Outcome.UNRESOLVED and not rec.fallback_from
    assert "Outro" in rec.detail


def test_o_relatorio_mostra_o_valor_original():
    from report.reporter import Reporter
    from tests.test_summary import build_plan

    plan = build_plan()
    plan.container15 = c15(project("Projeto de instalação"))
    text = Reporter(plan).render()
    # The substitution is a WRITTEN field: section 7 must still close.
    assert "não confere com o total" not in text
    block = text.split("VALORES FORA DA LISTA DO GLPI")[1].split("\n\n")[0]
    assert "'Projeto de instalação'" in block and "'Outro'" in block
