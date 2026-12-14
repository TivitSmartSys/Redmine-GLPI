# Sincronização do delta — o que mudou no Redmine depois da migração

Data: 2026-12-13. Abordagem A escolhida na mesma data.

## O problema

A migração terminou em 2026-11-21 (último lote `20261121-002824-85579a`). Desde
então os usuários continuaram trabalhando no Redmine. É preciso:

1. migrar os **projetos novos** (roots criados depois da migração);
2. **atualizar** os projetos já migrados com o que mudou no Redmine.

**Premissa fechada:** ninguém editou os projetos migrados no GLPI. O Redmine é
a fonte da verdade e a atualização **pode sobrescrever** o GLPI.

## Medição (2026-12-13, somente leitura no Redmine)

Para cada issue com `updated_on >= 2026-11-18`, comparada com o `migrated_at`
dela própria em `migration_map` (relógio local UTC-3, convertido para UTC):

- **23 roots novos:** 18 em Telecom (20967–21004), 4 em HYDRO (21007–21010),
  nenhum em CEMIG; mais **RDM 19682** (março de 2026), que nunca entrou em
  nenhum lote — o sweep de pendentes vai dizer se ele tem marcador.
- **333 issues migradas mudaram depois da migração, em 148 roots.** As mudanças
  (detalhes de journal): campos personalizados 814, status 222, `done_ratio` 210,
  arquivos 122, responsável 59, relações 26, datas 12, título 7, descrição 5;
  18 notas novas com texto; 120 arquivos novos.
- 1 issue migrada ganhou um filho novo ainda não migrado.

Cuidado ao repetir esta medição: `migration_map.redmine_id` também guarda ids de
**anexo** e de **journal** (itemtypes `Document` e `Notepad`), que colidem com ids
de issue. Uma primeira contagem que não filtrou por itemtype achou só 2 roots
novos. Filtre sempre `glpi_itemtype IN ('Project','ProjectTask')`.

## O que o código já faz e onde está a lacuna

`apply_plan` rodado sobre um root já migrado é quase idempotente:

- passo 1 reaproveita o projeto pelo `migration_map`;
- passo 2 regrava a linha do container do projeto se ela não contiver os
  valores planejados (`write_additional_fields_row`);
- passos 3/4 **pulam** toda tarefa que já está no mapa e criam as que faltam;
  a linha da aba Faturamento é regravada se diferir (`create_faturamento_row`);
- passos 5/6 deduplicam notas e arquivos pelo marcador (`rdmnote:`,
  `rdmattachment:`) — só o que é novo é escrito. `retry_files.py` já se apoia nisso.

**Lacunas:**

1. as colunas **core** do projeto (nome, descrição, estado, responsável, datas,
   `percent_done`, comentário) nunca são atualizadas;
2. as colunas core das **tarefas existentes** idem — e status/`done_ratio` são
   o grosso das mudanças;
3. um campo **esvaziado** no Redmine não chega ao GLPI: o payload só leva
   valores `WRITTEN`, e `_row_holds` compara só as chaves presentes;
4. nada registra **o que mudou** — e o próximo passo é um dashboard que mostre
   exatamente isso.

## Abordagens consideradas

- **A. Modo de atualização com seleção do que mudou — ESCOLHIDA.** Seleciona os
  roots cuja árvore mudou desde a migração, compara campo a campo com o que o
  GLPI tem e grava só a diferença; depois roda o `apply_plan` existente para o
  que é novo. Rápido (148 roots, não 5900) e repetível até o corte do Redmine.
- **B. A mesma atualização sobre todos os ~5900 roots.** Sem lógica de datas,
  mas horas de execução e ~5750 projetos tocados à toa.
- **C. Reaplicar o journal do Redmine campo a campo.** Preciso, mas exige uma
  segunda implementação do mapeamento ao lado de `transform/mapper.py`. Rejeitada.

## Desenho

### Ponto de entrada

`sync_delta.py`, mesmo contrato das outras CLIs: **dry-run por padrão**,
`--apply` + confirmação "sim" (ou `--yes`), `--db`, `--reports`,
`--project <redmine project>` (ou todos os três se omitido), `--issues` para
restringir, `--limit`. Preflight uma vez por execução, como o lote.

Duas fases numa execução:

1. **Projetos novos** — exatamente o caminho do `migrate_batch.py`
   (`batch.runner.run_batch` sobre `pending_roots`). Nenhuma lógica nova.
2. **Atualização** — o que segue.

### Seleção dos roots alterados

Para cada projeto Redmine: uma consulta paginada
`/issues.json?project_id=…&status_id=*&updated_on=>=<corte global>` (o corte
global é o menor watermark entre os roots, menos a margem). Cada issue devolvida
é levada ao seu root:

- é um `Project` no mapa → ela mesma;
- é uma `ProjectTask` no mapa → sobe pela cadeia `parent_redmine_id` até um
  `Project` (Faturamento já aponta para o root dono);
- não está no mapa → sobe pelo `parent` do Redmine até achar uma issue no mapa
  (filho novo de uma tarefa migrada). Sem pai e sem mapa → é root novo (fase 1)
  ou está fora de alcance (Atividade/Faturamento órfão) e só é contado no relatório.

Um root entra na fila se **alguma** issue que o alcança tem `updated_on` maior
que o **watermark** do root. Faturamento novo ligado por relação a um root
existente é pego porque o Redmine grava a relação no journal das duas pontas
(26 detalhes `relation` na medição).

**Watermark** por root: o último `synced_at` desse root (tabela nova, em UTC);
na falta dele, o `migrated_at` da linha `Project`, convertido de UTC-3 para UTC.
Aplica-se uma **margem de 6 h** para tolerar a ambiguidade de fuso do
`migrated_at`: selecionar a mais é inofensivo, porque a comparação campo a campo
não grava nada quando nada difere.

Ficam fora da atualização, com uma linha no relatório:
- root cujo projeto GLPI não existe mais (`get_item` → None) ou está na lixeira;
- root com marcador mas sem linha no mapa (os 4 marcados à mão: 484, 945, 1041, 1043).

### Atualização de um root

1. `build_project_plan` como sempre (lê a árvore inteira do Redmine).
2. Preenche os ids GLPI a partir do mapa (`fill_ids` de `retry_files.py`).
3. **Diff core do projeto:** `GET /Project/<id>`, compara cada coluna de
   `project_core` (exceto `date_creation`, nunca reenviado) e `PUT` só as que
   diferem.
4. **Diff do container do projeto:** lê a linha do container
   (`CONTAINER_ID_ADDITIONAL_FIELDS`) e compara com o payload; grava a diferença
   via `fill_container_via_host` (o caminho que produção aceita).
5. **Diff core de cada tarefa existente** (Atividade, Compras, Subtarefa,
   Faturamento): mesmas colunas de `task_core` + `projecttasks_id` (pai mudou),
   `PUT /ProjectTask/<id>` só com a diferença.
6. **Diff da aba Faturamento** de cada Faturamento **cujo dono é este root**
   (Faturamento compartilhado: só o dono atualiza, regra de 2026-11-20).
7. `apply_plan(...)` sem alterações: cria tarefas/Faturamentos novos, notas e
   arquivos novos; o que já existe volta `DEDUP_*`.
8. Grava o watermark do root (`synced_at` = início da leitura deste root, UTC).

**Campo esvaziado no Redmine:** é limpo no GLPI (texto → `""`, dropdown/
usuário/estado → `0`, data → `null`). O Redmine é a fonte da verdade.
**Valor sem correspondência no GLPI** (dropdown, usuário, estado não resolvido):
o GLPI fica como está e o relatório diz por quê — regra 2 do CLAUDE.md, nada é
inventado, e "não resolvido" não é "vazio".

**Comparação normalizada**, senão toda execução "muda" tudo: datas comparadas
como `AAAA-MM-DD` (o GLPI devolve `… 00:00:00`), inteiros como inteiros, texto
com `.strip()` e `html.unescape` (o GLPI 11 pode devolver o conteúdo escapado),
ids com `0`/`None`/`""` equivalentes. O corte de 255 caracteres das colunas de
plugin já vem aplicado no payload.

### Registro das mudanças (base do futuro dashboard)

Tabelas novas no `migration.db`, separadas de `migration_map` e `batch_item`
pelo mesmo motivo de sempre (cada tabela responde uma pergunta):

- `sync_run(run_id, started_at, finished_at, mode)` — `mode` = `dry-run` | `apply`;
- `sync_root(run_id, root_id, glpi_project_id, state, detail, synced_at)` —
  `state` = `updated` | `unchanged` | `new` | `skipped` | `failed`;
- `sync_change(run_id, root_id, redmine_id, glpi_itemtype, glpi_id, kind,
  field_label, column, old_value, new_value, old_display, new_display)`.

`kind`: `field_changed`, `field_cleared`, `field_unresolved`, `task_created`,
`faturamento_created`, `note_added`, `file_added`, `file_failed`,
`project_created`, `removed_in_redmine`.

`field_label` é o nome do campo como o usuário o vê (nome Redmine/rótulo GLPI),
e `*_display` o valor legível (nome do estado, do usuário, da opção do
dropdown), resolvido pelos caches que o preflight já carrega — invertendo o
mapa nome→id. Os valores brutos ficam ao lado. O dry-run grava as mesmas linhas
com `mode = dry-run`: o dashboard poderá mostrar "o que vai mudar" antes de gravar.

Criações (tarefas, notas, arquivos) são lidas dos outcomes do plano e das linhas
novas em `migration_map` para o root — nenhuma mudança no `apply_plan`.

Por root também sai um relatório `reports/<run-id>/RDM<id>.txt` (o `Reporter`
existente + uma seção nova "ALTERAÇÕES" em PT-BR) e um `resumo.txt` da execução.

### Exclusões no Redmine

**Nada é apagado no GLPI.** Uma tarefa no mapa que não aparece mais na árvore
(apagada ou movida para outro pai fora do root) e um anexo do mapa que sumiu
viram `removed_in_redmine` no registro e no relatório, para decisão humana.

## Fora do escopo

- **O dashboard e seu visual** — próximo passo, sobre as tabelas acima.
- Mudança de **entidade** (Cliente alterado): reportada, não aplicada. Mover um
  projeto de entidade não move tarefas e documentos (armadilha dos documentos
  no CLAUDE.md).
- **Notas editadas** no Redmine depois da migração: a nota no GLPI mantém o
  texto migrado (o marcador acha a linha e não a reescreve).
- Responsável de **tarefa**: nunca foi migrado (`task_core` não o tem).
- `date_creation`: nunca reenviado.
- Qualquer escrita no Redmine (regra 7).

## Riscos e verificação

- **Diff falso** por normalização errada é o risco principal: transformaria cada
  execução em 148 PUTs inúteis e um dashboard cheio de ruído. Teste de aceite: em
  dry-run, um root migrado **sem** mudança no Redmine deve produzir **zero**
  linhas `field_*`.
- Primeiro `--apply` limitado (`--issues` com 2–3 roots de mudanças conhecidas:
  um com status alterado, um com arquivo novo, um com Faturamento novo) e
  conferência no GLPI antes do resto.
- Testes: diff/normalização, subida ao root, watermark/margem, campo esvaziado
  vs não resolvido, Faturamento compartilhado só no dono, nada apagado, Redmine
  só leitura (`tests/test_readonly_redmine.py` continua valendo).
