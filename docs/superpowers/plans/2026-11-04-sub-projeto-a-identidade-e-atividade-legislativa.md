# Sub-projeto A, identidade e atividade legislativa, plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Construir a base de dados e o perfil web que mostram, para cada político brasileiro, o que ele votou, se faltou, o que propôs e que carreira teve, com a tabela de identidade que liga Câmara, Senado e TSE entre si.

**Architecture:** Coleta em Python grava a resposta crua em Parquet particionado. A transformação lê só o Parquet, nunca a rede, e escreve em Postgres normalizado. A identidade entre as bases é resolvida em lote, por bloqueio mais Jaro-Winkler, com fila de revisão humana. O portal é Next.js com server components lendo o Postgres direto, sem camada de API.

**Tech Stack:** Python 3.12 ou mais novo (verificado em 3.14.3), `httpx`, `polars`, `rapidfuzz`, `psycopg` 3, `pytest`. Postgres 16 via Docker Compose. Next.js App Router.

**Spec:** `docs/superpowers/specs/2026-11-04-portal-transparencia-politica-design.md`

**Catálogo de fontes:** `CATALOGO-APIS-POLITICOS-BR.md` e `APENDICE-ENDPOINTS.md`, na raiz.

## Global Constraints

- Todo cliente HTTP envia `User-Agent` próprio e identificável, com meio de contato. Sem isso o WAF do Portal da Transparência responde 403.
- Toda tabela de fato tem coluna `coleta_id bigint NOT NULL REFERENCES coleta(id)`.
- A transformação (`raw` para `core`) não faz nenhuma chamada de rede. Teste obrigatório.
- CPF: armazenar `HMAC-SHA256(pepper, cpf)` em `cpf_hash bytea` e os quatro últimos dígitos em `cpf_4 char(4)`. Nunca armazenar nem exibir o CPF completo, e nunca guardar o pepper no banco: ele vem de `PORTAL_CPF_PEPPER`. `sha256` puro não serve, porque o espaço de CPF válido é da ordem de 10^9 e todo hash de um dump vazado é invertível em minutos (Ruling 35).
- `pessoa_identificador` com `revisor` preenchido é imutável para o algoritmo. Nenhuma rodada sobrescreve decisão humana.
- Fonte indisponível não falha a rodada: grava `coleta.status = 'erro'`, atualiza `freshness` e segue.
- CSV do TSE: encoding `latin-1`, separador `;`. CSV da Câmara: `utf-8-sig`, separador `;`.
- Limiar de identidade: rejeição automática abaixo de `0.70`; entre `0.70` e `0.95`, fila humana. Score `>= 0.95` só vira aceite automático com data de nascimento confirmada (ver a linha seguinte).
- Mensagens de interface para cargo sem o dado dizem que o dado não existe para aquele cargo. Nunca `0`, nunca vazio.
- O disjuntor do cliente HTTP conta chamadas `obter` que desistiram, não tentativas de rede, e conta só as falhas que indicam fonte insalubre: 429, 5xx, erro de rede e tipo de conteúdo errado. 404 e as outras 4xx que não sejam 429 levantam `FonteIndisponivel` sem contar.
- Nenhum arquivo versionado contém CPF real, fixture de teste incluída. O repositório será tornado público e o histórico do git vai junto.
- `test_migrate_aplica_em_ordem_e_é_idempotente` NUNCA lista nomes de arquivo à mão. Ele compara o retorno de `migrate` com `sorted(p.name for p in sql_dir.glob("*.sql"))` e verifica que a segunda execução devolve `[]`. Lista fixa obrigaria as sete tarefas que criam migração a editar o mesmo teste, sem provar ordenação de verdade.
- `candidatura` tem chave natural `(ano, turno, sg_ue, sq_candidato)`, nunca `(ano, sq_candidato)`. `sg_ue` entra porque em 2012 municípios diferentes reusam o mesmo `SQ_CANDIDATO`. Medido no arquivo do TSE de 2026: 56 `SQ_CANDIDATO` aparecem duas vezes, todos em GOVERNADOR, VICE-GOVERNADOR, PRESIDENTE e VICE-PRESIDENTE, sempre com turnos 1 e 2, ou seja exatamente os cargos de segundo turno.
- `mandato` e `filiacao` têm chave natural declarada antes de qualquer carga: `unique nulls not distinct (pessoa_id, cargo, inicio)` e `unique nulls not distinct (pessoa_id, partido, inicio)`. O `NULLS NOT DISTINCT` é necessário porque `inicio` é nullable e, no padrão do Postgres, cada NULL seria distinto e a idempotência quebraria em silêncio.
- `coleta.status = 'ok'` só é gravado depois de validar que o corpo baixado tem as colunas esperadas e uma contagem de linhas plausível. Corpo de erro servido como `application/octet-stream` não pode virar coleta `ok`.
- Cada migração tem prefixo numérico único. `001_coleta`, `002_coleta_unicidade` já existem; a numeração seguinte foi deslocada para não repetir prefixo.
- Aceite automático de identidade exige score maior ou igual a 0,95 **E** data de nascimento confirmada entre as duas bases. Sem data confirmada, vai para a fila humana qualquer que seja o score. Motivo medido: duas pessoas distintas com nome civil idêntico pontuam 1,0 e seriam aceitas automaticamente, que é o cenário de difamação que o processo existe para impedir.
- Toda data de coleta e toda partição da camada bruta derivam de UTC, nunca da data local da máquina. `coleta.dt_coleta` guarda o instante real, sem ajuste. Medido: com a máquina em UTC-3, derivar a partição da data local e o índice do dia UTC produz `dt_coleta` 24 horas errado entre 21h e meia-noite.

## Review Focus

Classes de entrada que a spec pressupõe e que nenhum teste natural de tarefa exercita. Cada linha tem o teste anexado à tarefa que possui o código.

1. **Nome civil com um só token, ou vazio.** `deputados.csv` tem 7.889 registros históricos; os antigos têm cadastro pobre. O bloqueio por `(primeiro, último, ano)` precisa de pelo menos dois tokens. Esperado: registro cai na fila humana, não lança exceção. Teste na Tarefa 4.
2. **Data de nascimento ausente.** Medido: 11,2% dos deputados históricos não têm `dataNascimento`. Sem ela, o índice por data exata não existe e o índice por token perde o ano. Esperado: registro cai na fila humana com motivo registrado. Teste na Tarefa 4.
3. **Valor sentinela no TSE.** Os CSV do TSE usam `#NULO#`, `-1` e `-3` como ausência, e têm linhas com mais campos que o cabeçalho. Esperado: viram `NULL`, e `truncate_ragged_lines` não derruba a carga. Teste na Tarefa 6.
4. **Mesmo CPF com nomes diferentes.** Mudança de nome por casamento. Esperado: uma só `pessoa`, com os nomes alternativos guardados, não duas pessoas. Teste na Tarefa 4.
5. **HTTP 200 ou 405 com corpo de erro em HTML.** Medido em 4 de novembro de 2026: a API da Câmara devolveu 405 com `application/problem+json` em endpoint válido, e o WAF do Portal da Transparência devolve HTML de verificação humana. Esperado: o cliente trata corpo que não é o tipo esperado como falha da coleta, não grava lixo no Parquet. Teste na Tarefa 2.

---

## Fixtures compartilhadas

Definidas em `tests/conftest.py` e usadas por várias tarefas. A primeira tarefa que precisa
de uma fixture é quem a cria.

| Fixture | O que entrega | Criada na tarefa |
|---|---|---|
| `conn` | Conexão com banco de teste, `rollback` entre testes | 1 |
| `sql_dir` | `Path` para `sql/` | 1 |
| `servidor_falso` | HTTP local com `responder()`, `chamadas()`, `ultimo_user_agent`, `ultimo_accept`, `esperou_ao_menos()` | 2 |
| `tmp_raw` | `raw_dir` apontando para diretório temporário | 3 |
| `congelar_data` | Fixa a data que `raw.gravar` usa na partição | 3 |
| `bloquear_rede` | Levanta se qualquer socket abrir. Prova que a transformação não usa rede | 5 |
| `amostra_camara` | Bytes de `tests/fixtures/camara_deputados_amostra.csv` | 5 |
| `ouro` | Pares de `tests/fixtures/ouro_identidade.csv` | 4 |
| `zip_amostra`, `zip_com_linha_ragged` | Bytes dos zips de `tests/fixtures/` | 6 |
| `amostra_lista` | Bytes de `tests/fixtures/senado_lista_atual.json` | 7 |
| `base_leg57_e_tse2026` | Banco com deputados da legislatura 57 e candidatos de 2026 carregados | 8 |
| `base_votos`, `base_presenca`, `base_presenca_senado`, `base_proposicoes` | Banco com a respectiva carga feita, expondo `coleta_id` e `pid` | 9, 10 |
| `cliente_falso` | Cliente HTTP com `falhar_em(era)`, `parar_de_falhar()`, `derrubar(fonte)` | 11 |

## Estrutura de arquivos

| Arquivo | Responsabilidade |
|---|---|
| `pyproject.toml` | Dependências e configuração do `pytest` |
| `docker-compose.yml` | Postgres 16 local |
| `sql/0NN_*.sql` | Migrações, aplicadas em ordem lexicográfica |
| `src/portal/config.py` | Caminhos, `USER_AGENT`, string de conexão |
| `src/portal/http.py` | Cliente HTTP com retry, backoff, `429`, disjuntor, validação de tipo de corpo |
| `src/portal/raw.py` | Escrita e leitura da camada Parquet, registro em `coleta` |
| `src/portal/db.py` | Conexão e runner de migrações |
| `src/portal/identity.py` | Normalização de nome, bloqueio, score, decisão |
| `src/portal/sources/camara.py` | Coleta e parse da Câmara |
| `src/portal/sources/senado.py` | Coleta e parse do Senado |
| `src/portal/sources/tse.py` | Coleta e parse do TSE |
| `src/portal/pipeline/load.py` | `raw` para `core`, por fonte |
| `src/portal/pipeline/backfill.py` | Ordem das eras, estado, retomada |
| `src/portal/cli.py` | `collect`, `load`, `backfill`, `identity`, `freshness` |
| `web/` | Next.js, somente na Tarefa 12 |

---

## Task 1: Esqueleto, Postgres e tabela de proveniência

**Files:**
- Create: `pyproject.toml`, `docker-compose.yml`, `.env.example`, `.gitignore`
- Create: `src/portal/__init__.py`, `src/portal/config.py`, `src/portal/db.py`
- Create: `sql/001_coleta.sql`
- Test: `tests/conftest.py`, `tests/test_db.py`

**Interfaces:**
- Consumes: nada
- Produces:
  - `config.Settings` com atributos `pg_dsn: str`, `raw_dir: Path`, `user_agent: str`
  - `db.connect() -> psycopg.Connection`
  - `db.migrate(conn: psycopg.Connection, sql_dir: Path) -> list[str]`, devolve os nomes aplicados
  - `db.registrar_coleta(conn, fonte: str, recurso: str, url: str, caminho_raw: str, status: str, registros: int | None, dt_fato: date | None) -> int`, devolve `coleta.id`

- [ ] **Step 1: Escrever o teste que falha**

```python
# tests/test_db.py
def test_migrate_aplica_em_ordem_e_é_idempotente(conn, sql_dir):
    primeira = db.migrate(conn, sql_dir)
    assert primeira == ["001_coleta.sql"]
    assert db.migrate(conn, sql_dir) == []

def test_registrar_coleta_devolve_id_e_persiste(conn, sql_dir):
    db.migrate(conn, sql_dir)
    cid = db.registrar_coleta(conn, fonte="camara_arquivos", recurso="deputados.csv",
                              url="https://exemplo/x.csv", caminho_raw="raw/a/b",
                              status="ok", registros=7889, dt_fato=None)
    assert isinstance(cid, int)
    with conn.cursor() as c:
        c.execute("select fonte, status, registros from coleta where id = %s", (cid,))
        assert c.fetchone() == ("camara_arquivos", "ok", 7889)
```

- [ ] **Step 2: Rodar e confirmar que falha**

Run: `pytest tests/test_db.py -v`
Expected: FAIL, `ModuleNotFoundError: No module named 'portal'`

- [ ] **Step 3: Escrever `sql/001_coleta.sql`**

Cria `schema_migracao (nome text primary key, aplicada_em timestamptz not null default now())`, `coleta` e `freshness` exatamente com as colunas da seção 5.3 da spec.

- [ ] **Step 4: Implementar `config.Settings`, `db.connect`, `db.migrate`, `db.registrar_coleta`**

`migrate` lê `sql_dir` ordenado por nome, pula o que já está em `schema_migracao`, aplica cada arquivo numa transação e registra o nome. `conftest.py` cria um banco de teste por sessão e dá `rollback` entre testes.

- [ ] **Step 5: Rodar e confirmar que passa**

Run: `docker compose up -d && pytest tests/test_db.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml docker-compose.yml .env.example src/portal sql tests
git commit -m "feat: esqueleto do projeto, migracoes e tabela de proveniencia"
```

---

## Task 2: Cliente HTTP educado

**Files:**
- Create: `src/portal/http.py`
- Test: `tests/test_http.py`

**Interfaces:**
- Consumes: `config.Settings.user_agent`
- Produces:
  - `http.Cliente(fonte: str, limite_concorrencia: int = 4, falhas_para_abrir: int = 5)`
  - `Cliente.obter(url: str, *, tipo_esperado: str = "application/json", params: dict | None = None) -> bytes`
  - `http.FonteIndisponivel(Exception)`, com atributos `fonte`, `url`, `motivo`
  - `http.DisjuntorAberto(FonteIndisponivel)`

- [ ] **Step 1: Escrever os testes que falham**

```python
# tests/test_http.py
def test_envia_user_agent_proprio(servidor_falso):
    c = http.Cliente("teste")
    c.obter(servidor_falso.url("/ok"))
    assert "curl" not in servidor_falso.ultimo_user_agent.lower()
    assert servidor_falso.ultimo_user_agent == settings.user_agent

def test_respeita_retry_after_no_429(servidor_falso):
    servidor_falso.responder("/limite", status=429, headers={"Retry-After": "1"}, depois_ok=True)
    c = http.Cliente("teste")
    assert c.obter(servidor_falso.url("/limite")) == b'{"ok":true}'
    assert servidor_falso.esperou_ao_menos(1.0)

def test_corpo_html_quando_espera_json_é_falha(servidor_falso):
    # Review Focus 5: WAF devolve HTML de verificacao humana
    servidor_falso.responder("/waf", status=200, tipo="text/html", corpo=b"<html>Human Verification</html>")
    with pytest.raises(http.FonteIndisponivel) as e:
        http.Cliente("teste").obter(servidor_falso.url("/waf"), tipo_esperado="application/json")
    assert "text/html" in e.value.motivo

def test_405_com_problem_json_é_falha(servidor_falso):
    # Review Focus 5: medido na API da Camara em 2026-11-04
    servidor_falso.responder("/prob", status=405, tipo="application/problem+json",
                             corpo=b'{"status":405,"title":"Method Not Allowed"}')
    with pytest.raises(http.FonteIndisponivel):
        http.Cliente("teste").obter(servidor_falso.url("/prob"))

def test_disjuntor_abre_apos_5_falhas(servidor_falso):
    servidor_falso.responder("/morto", status=503)
    c = http.Cliente("teste", falhas_para_abrir=5)
    for _ in range(5):
        with pytest.raises(http.FonteIndisponivel): c.obter(servidor_falso.url("/morto"))
    with pytest.raises(http.DisjuntorAberto): c.obter(servidor_falso.url("/morto"))
    assert servidor_falso.chamadas("/morto") == 5
```

- [ ] **Step 2: Rodar e confirmar que falham**

Run: `pytest tests/test_http.py -v`
Expected: FAIL, `AttributeError: module 'portal.http' has no attribute 'Cliente'`

- [ ] **Step 3: Implementar `http.Cliente`**

Backoff exponencial com teto, honrando `Retry-After` quando presente. Trata como falha: status fora de 2xx, e `Content-Type` cujo tipo base difere de `tipo_esperado`. O disjuntor conta falhas consecutivas por instância e, ao abrir, levanta sem chamar a rede.

- [ ] **Step 4: Rodar e confirmar que passam**

Run: `pytest tests/test_http.py -v`
Expected: PASS, 5 testes

- [ ] **Step 5: Commit**

```bash
git add src/portal/http.py tests/test_http.py
git commit -m "feat: cliente HTTP com user-agent proprio, backoff, 429 e disjuntor"
```

---

## Task 3: Camada bruta em Parquet

**Files:**
- Create: `src/portal/raw.py`
- Test: `tests/test_raw.py`

**Interfaces:**
- Consumes: `db.registrar_coleta`, `config.Settings.raw_dir`
- Produces:
  - `raw.caminho(fonte: str, recurso: str, dt_coleta: date) -> Path`, no formato `raw/{fonte}/{recurso}/dt_coleta=YYYY-MM-DD/`
  - `raw.gravar(conn, fonte: str, recurso: str, url: str, df: polars.DataFrame, dt_fato: date | None = None) -> int`, devolve `coleta.id`
  - `raw.ler(fonte: str, recurso: str, dt_coleta: date | None = None) -> polars.DataFrame`, com `None` significando a coleta mais recente

- [ ] **Step 1: Escrever os testes que falham**

```python
# tests/test_raw.py
def test_caminho_particionado_por_data():
    p = raw.caminho("tse_cdn", "consulta_cand_2026", date(2026, 11, 4))
    assert p.as_posix().endswith("raw/tse_cdn/consulta_cand_2026/dt_coleta=2026-11-04")

def test_gravar_registra_coleta_e_ler_devolve_o_mesmo(conn, tmp_raw):
    df = pl.DataFrame({"a": ["x", "y"], "b": ["1", "2"]})
    cid = raw.gravar(conn, "teste", "rec", "https://exemplo/r", df)
    assert cid > 0
    assert raw.ler("teste", "rec").equals(df)

def test_gravar_duas_vezes_no_mesmo_dia_nao_duplica(conn, tmp_raw):
    df = pl.DataFrame({"a": ["x"]})
    raw.gravar(conn, "teste", "rec", "https://exemplo/r", df)
    raw.gravar(conn, "teste", "rec", "https://exemplo/r", df)
    assert raw.ler("teste", "rec").height == 1

def test_ler_sem_data_pega_a_coleta_mais_recente(conn, tmp_raw, congelar_data):
    congelar_data(date(2026, 11, 3)); raw.gravar(conn, "t", "r", "u", pl.DataFrame({"v": ["antigo"]}))
    congelar_data(date(2026, 11, 4)); raw.gravar(conn, "t", "r", "u", pl.DataFrame({"v": ["novo"]}))
    assert raw.ler("t", "r")["v"].to_list() == ["novo"]
```

- [ ] **Step 2: Rodar e confirmar que falham**

Run: `pytest tests/test_raw.py -v`
Expected: FAIL

- [ ] **Step 3: Implementar `raw.caminho`, `raw.gravar`, `raw.ler`**

`gravar` escreve um único Parquet por partição, substituindo o da mesma data, e só então registra em `coleta`. Todas as colunas entram como texto: a tipagem é da camada `stage`, não da bruta, para que mudança de tipo na fonte não rejeite a coleta.

- [ ] **Step 4: Rodar e confirmar que passam**

Run: `pytest tests/test_raw.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/portal/raw.py tests/test_raw.py
git commit -m "feat: camada bruta em parquet particionada por data de coleta"
```

---

## Task 4: Resolução de identidade

A tarefa de maior risco do sub-projeto. Os números esperados estão medidos na seção 6.1.1 da spec.

**Files:**
- Create: `src/portal/identity.py`
- Create: `tests/fixtures/ouro_identidade.csv`
- Test: `tests/test_identity.py`

**Interfaces:**
- Consumes: nada
- Produces:
  - `identity.normalizar(nome: str) -> str`
  - `identity.chaves_bloqueio(nome: str, nascimento: date | None) -> list[tuple]`
  - `identity.pontuar(nome_a: str, nome_b: str, nasc_a: date | None, nasc_b: date | None) -> float`
  - `identity.Decisao` enum com `ACEITE`, `FILA`, `REJEICAO`
  - `identity.decidir(score: float) -> Decisao`
  - `identity.Registro` com `sistema: str`, `id_externo: str`, `nome: str`, `nascimento: date | None`, `cpf_hash: bytes | None = None`
  - `identity.Par` com `registro: Registro`, `candidato: Registro`, `score: float`, `decisao: Decisao`, `motivo: str`
  - `identity.casar(registros: list[Registro], candidatos: list[Registro]) -> list[Par]`
  - `identity.ParCpf` com `registro: Registro`, `pessoa_chave: str`
  - `identity.casar_por_cpf(registros: list[Registro]) -> list[ParCpf]`, agrupa por `cpf_hash` idêntico e devolve a mesma `pessoa_chave` para o grupo
  - `identity.Metricas` com `precisao: float`, `revocacao: float`
  - `identity.avaliar(ouro: list[tuple[Registro, Registro, bool]]) -> Metricas`

- [ ] **Step 1: Escrever os testes que falham**

```python
# tests/test_identity.py
def test_normalizar_remove_acento_e_pontuacao():
    assert identity.normalizar("José da Silva-Júnior") == "JOSE DA SILVA JUNIOR"
    assert identity.normalizar("  Ana   Maria  ") == "ANA MARIA"

def test_data_exata_eleva_o_score():
    nasc = date(1976, 10, 23)
    sem = identity.pontuar("ALAN RICK MIRANDA", "ALAN RICK MIRANDA", nasc, date(1980, 1, 1))
    com = identity.pontuar("ALAN RICK MIRANDA", "ALAN RICK MIRANDA", nasc, nasc)
    assert com > sem and com == 1.0

def test_homonimo_comum_nao_atinge_aceite():
    # medido: par falso real gerado por bloqueio sem o ano
    s = identity.pontuar("JOAO ALBERTO FRAGA SILVA", "JOAO ANTONIO DA SILVA", None, None)
    assert identity.decidir(s) is not identity.Decisao.ACEITE

def test_limiares():
    assert identity.decidir(0.95) is identity.Decisao.ACEITE
    assert identity.decidir(0.94) is identity.Decisao.FILA
    assert identity.decidir(0.70) is identity.Decisao.FILA
    assert identity.decidir(0.69) is identity.Decisao.REJEICAO

def test_bloqueio_usa_data_exata_e_tokens_com_ano_mais_menos_um():
    ks = identity.chaves_bloqueio("ALAN RICK MIRANDA", date(1976, 10, 23))
    assert ("nasc", date(1976, 10, 23)) in ks
    assert ("tok", "ALAN", "MIRANDA", 1975) in ks
    assert ("tok", "ALAN", "MIRANDA", 1976) in ks
    assert ("tok", "ALAN", "MIRANDA", 1977) in ks

# Review Focus 1
def test_nome_de_um_token_vai_para_fila_sem_excecao():
    assert identity.chaves_bloqueio("TIRIRICA", date(1965, 5, 11)) == [("nasc", date(1965, 5, 11))]
    assert identity.chaves_bloqueio("", None) == []

# Review Focus 2
def test_sem_data_de_nascimento_cai_na_fila_com_motivo():
    pares = identity.casar(
        [Registro("camara", "1", "MARIA DA SILVA", None)],
        [Registro("tse", "9", "MARIA DA SILVA", date(1970, 3, 2))],
    )
    assert pares == [] or pares[0].decisao is identity.Decisao.FILA
    if pares: assert "sem data de nascimento" in pares[0].motivo

# Review Focus 4
def test_mesmo_cpf_nomes_diferentes_vira_uma_pessoa():
    pares = identity.casar_por_cpf([
        Registro("tse", "1", "MARIA SOUZA", date(1980, 1, 1), cpf_hash=b"h"),
        Registro("tse", "2", "MARIA SOUZA LIMA", date(1980, 1, 1), cpf_hash=b"h"),
    ])
    assert len({p.pessoa_chave for p in pares}) == 1

def test_conjunto_de_ouro_atinge_precisao_e_revocacao(ouro):
    m = identity.avaliar(ouro)
    assert m.precisao >= 0.98, f"precisao caiu para {m.precisao}"
    assert m.revocacao >= 0.95, f"revocacao caiu para {m.revocacao}"
```

- [ ] **Step 2: Montar `tests/fixtures/ouro_identidade.csv`**

Pelo menos 100 pares verificados à mão, colunas `nome_camara`, `nasc_camara`, `nome_tse`, `nasc_tse`, `correto`. Precisa conter, com `correto=false`, ao menos cinco armadilhas de homônimo com primeiro e último nome iguais e datas diferentes, e, com `correto=true`, ao menos cinco pares com data igual e nome divergente por nome de casada ou abreviação.

- [ ] **Step 3: Rodar e confirmar que falham**

Run: `pytest tests/test_identity.py -v`
Expected: FAIL

- [ ] **Step 4: Implementar `identity.py`**

`pontuar` é `JaroWinkler.similarity` nos nomes normalizados e, quando as datas são exatamente iguais, `min(1, score * 0.75 + 0.25)`. `chaves_bloqueio` devolve a chave de data quando há data, e as três chaves de token quando há data e pelo menos dois tokens. Sem data, só a chave de token não é suficiente para aceite: `casar` marca esses pares como `FILA` com motivo.

- [ ] **Step 5: Rodar e confirmar que passam**

Run: `pytest tests/test_identity.py -v`
Expected: PASS, 9 testes

- [ ] **Step 6: Commit**

```bash
git add src/portal/identity.py tests/test_identity.py tests/fixtures/ouro_identidade.csv
git commit -m "feat: resolucao de identidade com bloqueio por nome e data"
```

---

## Task 5: Schema do núcleo e fonte Câmara, cadastro

**Files:**
- Create: `sql/003_pessoa.sql`, `sql/004_mandato_candidatura.sql`
- Create: `src/portal/sources/camara.py`
- Create: `src/portal/pipeline/load.py`
- Create: `tests/fixtures/camara_deputados_amostra.csv`
- Test: `tests/test_sources_camara.py`

**Interfaces:**
- Consumes: `http.Cliente`, `raw.gravar`, `raw.ler`, `db.connect`
- Produces:
  - `camara.coletar_deputados(conn, cliente) -> int`, devolve `coleta.id`
  - `camara.URL_DEPUTADOS = "https://dadosabertos.camara.leg.br/arquivos/deputados/csv/deputados.csv"`
  - `load.carregar_camara_deputados(conn, coleta_id: int) -> int`, devolve pessoas inseridas
  - Tabelas `pessoa`, `pessoa_alias`, `pessoa_identificador`, `mandato`, `candidatura`, `filiacao`, conforme a seção 5.1 da spec

- [ ] **Step 1: Escrever os testes que falham**

```python
# tests/test_sources_camara.py
def test_parse_da_amostra_real(amostra_camara):
    df = camara.parse_deputados(amostra_camara)
    assert {"nome", "nomeCivil", "dataNascimento", "ufNascimento"} <= set(df.columns)
    assert df.height == 50

def test_coluna_cpf_vem_vazia_e_isso_e_esperado(amostra_camara):
    # medido em 2026-11-04: 0 de 7889 registros tem cpf preenchido
    df = camara.parse_deputados(amostra_camara)
    assert df["cpf"].str.strip_chars().eq("").all()

def test_carregar_nao_faz_chamada_de_rede(conn, tmp_raw, bloquear_rede):
    cid = raw.gravar(conn, "camara_arquivos", "deputados", camara.URL_DEPUTADOS,
                     camara.parse_deputados(amostra_camara))
    assert load.carregar_camara_deputados(conn, cid) == 50

def test_todo_registro_tem_coleta_id(conn, tmp_raw, amostra_camara):
    cid = raw.gravar(conn, "camara_arquivos", "deputados", camara.URL_DEPUTADOS,
                     camara.parse_deputados(amostra_camara))
    load.carregar_camara_deputados(conn, cid)
    with conn.cursor() as c:
        c.execute("select count(*) from pessoa where coleta_id is null")
        assert c.fetchone()[0] == 0
```

- [ ] **Step 2: Gravar a amostra de teste**

`tests/fixtures/camara_deputados_amostra.csv`: as 50 primeiras linhas do arquivo real, com o cabeçalho, salvas em `utf-8-sig` com separador `;`. Esta é a amostra de contrato: se a Câmara mudar o schema, o teste de parse quebra.

- [ ] **Step 3: Rodar e confirmar que falham**

Run: `pytest tests/test_sources_camara.py -v`
Expected: FAIL

- [ ] **Step 4: Escrever as migrações e implementar `camara.py` e `load.py`**

`parse_deputados` lê `utf-8-sig`, separador `;`, tudo como texto. `carregar_camara_deputados` insere `pessoa` com `nome_civil`, `nascimento`, `uf_nascimento`, e `pessoa_identificador` com `sistema='camara'`, `id_externo` extraído do campo `uri`, `metodo='fonte_direta'`, `confianca=1.0`.

- [ ] **Step 5: Rodar e confirmar que passam**

Run: `pytest tests/test_sources_camara.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add sql src/portal/sources/camara.py src/portal/pipeline/load.py tests
git commit -m "feat: schema do nucleo e carga do cadastro de deputados"
```

---

## Task 6: Fonte TSE, candidatos por era

**Files:**
- Create: `src/portal/sources/tse.py`
- Create: `tests/fixtures/tse_cand_amostra_SP.csv`
- Test: `tests/test_sources_tse.py`

**Interfaces:**
- Consumes: `http.Cliente`, `raw.gravar`
- Produces:
  - `tse.URL_CAND = "https://cdn.tse.jus.br/estatistica/sead/odsele/consulta_cand/consulta_cand_{ano}.zip"`
  - `tse.coletar_candidatos(conn, cliente, ano: int) -> int`
  - `tse.parse_candidatos(zip_bytes: bytes) -> polars.DataFrame`
  - `load.carregar_tse_candidatos(conn, coleta_id: int) -> int`
  - `tse.SENTINELAS` com as formas reais medidas: `-4` (CPF suprimido), `#NE` (campo inexistente na eleição), `#NULO`, `-1`, `-3`

**Formato real, verificado em 4 de novembro de 2026:** o zip contém **um CSV por UF** (`consulta_cand_{ano}_{UF}.csv`) mais um `leiame.pdf`. Encoding `latin-1`, separador `;`, 50 colunas. `consulta_cand_2026.zip` tem 3.286.724 bytes.

- [ ] **Step 1: Escrever os testes que falham**

```python
# tests/test_sources_tse.py
def test_parse_concatena_um_csv_por_uf_e_ignora_pdf(zip_amostra):
    df = tse.parse_candidatos(zip_amostra)
    assert df.height > 0
    assert set(df["SG_UF"].unique()) == {"SP", "RJ"}   # a amostra tem duas UFs

def test_latin1_decodifica_cedilha(zip_amostra):
    df = tse.parse_candidatos(zip_amostra)
    assert df.filter(pl.col("NM_CANDIDATO").str.contains("Ç")).height > 0

def test_cpf_vem_preenchido(zip_amostra):
    # medido: 1132 de 1132 candidatos a deputado federal em SP, 2026
    df = tse.parse_candidatos(zip_amostra)
    assert df.filter(pl.col("NR_CPF_CANDIDATO").is_in(list(tse.SENTINELAS))).height == 0

# Review Focus 3
def test_sentinelas_viram_nulo_na_carga(conn, tmp_raw, zip_amostra):
    cid = raw.gravar(conn, "tse_cdn", "consulta_cand_2026", "u", tse.parse_candidatos(zip_amostra))
    load.carregar_tse_candidatos(conn, cid)
    with conn.cursor() as c:
        c.execute("select count(*) from candidatura where municipio in ('#NULO#','-1','-3')")
        assert c.fetchone()[0] == 0

# Review Focus 3
def test_linha_com_campos_extras_nao_derruba_a_carga(zip_com_linha_ragged):
    df = tse.parse_candidatos(zip_com_linha_ragged)
    assert df.height > 0

def test_chave_unica_ano_turno_sq_candidato(conn, tmp_raw, zip_amostra):
    cid = raw.gravar(conn, "tse_cdn", "consulta_cand_2026", "u", tse.parse_candidatos(zip_amostra))
    load.carregar_tse_candidatos(conn, cid)
    load.carregar_tse_candidatos(conn, cid)   # idempotente
    with conn.cursor() as c:
        c.execute("select count(*) from (select ano, turno, sg_ue, sq_candidato from candidatura group by 1,2,3,4 having count(*)>1) x")
        assert c.fetchone()[0] == 0
```

- [ ] **Step 2: Montar o zip de amostra**

`tests/fixtures/tse_cand_amostra.zip` com dois CSV, SP e RJ, 200 linhas cada, extraídos do arquivo real de 2026, mais um `leiame.pdf` vazio.

**Obrigatório: a coluna `NR_CPF_CANDIDATO` da fixture recebe valor sintético de formato
válido, nunca o CPF real.** Todo o resto permanece real, inclusive os nomes. Razão: a seção
5.4 da spec proíbe armazenar o CPF completo, o repositório será tornado público, e o
histórico do git vai junto, então um CPF commitado hoje permanece publicado mesmo se
removido depois. Nenhum teste perde poder: `test_cpf_vem_preenchido` só verifica que o valor
não é sentinela, e `test_latin1_decodifica_cedilha` depende dos nomes. Um segundo arquivo, `tse_cand_ragged.zip`, com uma linha propositalmente com campos a mais.

- [ ] **Step 3: Rodar e confirmar que falham**

Run: `pytest tests/test_sources_tse.py -v`
Expected: FAIL

- [ ] **Step 4: Implementar `tse.py` e a carga**

`parse_candidatos` itera os membros `.csv` do zip, lê cada um com `pl.read_csv(..., separator=";", encoding="latin-1", infer_schema_length=0, truncate_ragged_lines=True)` e concatena. A carga converte `SENTINELAS` para `NULL`, grava `cpf_hash = sha256(cpf)` e `cpf_4`, e usa `ON CONFLICT (ano, turno, sg_ue, sq_candidato)` para ser idempotente.

- [ ] **Step 5: Rodar e confirmar que passam**

Run: `pytest tests/test_sources_tse.py -v`
Expected: PASS, 6 testes

- [ ] **Step 6: Commit**

```bash
git add src/portal/sources/tse.py tests/fixtures/tse_cand_amostra.zip tests/test_sources_tse.py
git commit -m "feat: coleta e carga de candidatos do TSE, um csv por uf em latin-1"
```

---

## Task 7: Fonte Senado, cadastro e mandatos

**Files:**
- Create: `src/portal/sources/senado.py`
- Create: `tests/fixtures/senado_lista_atual.json`, `tests/fixtures/senado_mandatos_5672.json`
- Test: `tests/test_sources_senado.py`

**Interfaces:**
- Consumes: `http.Cliente`, `raw.gravar`
- Produces:
  - `senado.BASE = "https://legis.senado.leg.br/dadosabertos"`
  - `senado.coletar_senadores(conn, cliente) -> int`
  - `senado.coletar_mandatos(conn, cliente, codigo: str) -> int`
  - `senado.parse_lista_atual(payload: bytes) -> polars.DataFrame`
  - `load.carregar_senado_senadores(conn, coleta_id: int) -> int`

**Formato real:** a resposta vem embrulhada em `ListaParlamentarEmExercicio.Parlamentares.Parlamentar[]`, cada item com `IdentificacaoParlamentar` e `DadosBasicosParlamentar`. JSON só com `Accept: application/json`; o padrão é XML. **Não existe campo de CPF.**

- [ ] **Step 1: Escrever os testes que falham**

```python
# tests/test_sources_senado.py
def test_desembrulha_o_envelope(amostra_lista):
    df = senado.parse_lista_atual(amostra_lista)
    assert {"CodigoParlamentar", "NomeCompletoParlamentar", "DataNascimento"} <= set(df.columns)
    assert df.height == 81

def test_nao_existe_cpf_no_senado(amostra_lista):
    df = senado.parse_lista_atual(amostra_lista)
    assert not any("CPF" in c.upper() for c in df.columns)

def test_pede_json_explicitamente(servidor_falso):
    senado.coletar_senadores(conn, http.Cliente("senado", base=servidor_falso.url("")))
    assert servidor_falso.ultimo_accept == "application/json"

def test_carga_usa_codigo_parlamentar_como_id_externo(conn, tmp_raw, amostra_lista):
    cid = raw.gravar(conn, "senado_api", "lista_atual", "u", senado.parse_lista_atual(amostra_lista))
    load.carregar_senado_senadores(conn, cid)
    with conn.cursor() as c:
        c.execute("select count(*) from pessoa_identificador where sistema='senado'")
        assert c.fetchone()[0] == 81
```

- [ ] **Step 2: Gravar as amostras**

Respostas reais de `/senador/lista/atual` e `/senador/5672/mandatos`, salvas como JSON. Amostras de contrato: pegam mudança de envelope.

- [ ] **Step 3: Rodar e confirmar que falham**

Run: `pytest tests/test_sources_senado.py -v`
Expected: FAIL

- [ ] **Step 4: Implementar `senado.py` e a carga**

Todo `obter` passa `Accept: application/json`. `parse_lista_atual` desce o envelope e achata `IdentificacaoParlamentar` e `DadosBasicosParlamentar` num registro por parlamentar.

- [ ] **Step 5: Rodar e confirmar que passam**

Run: `pytest tests/test_sources_senado.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add src/portal/sources/senado.py tests
git commit -m "feat: coleta e carga do cadastro de senadores"
```

---

## Task 8: Pipeline de identidade e fila de revisão

**Files:**
- Create: `sql/005_fila_identidade.sql`
- Modify: `src/portal/pipeline/load.py`
- Create: `src/portal/pipeline/identidade.py`
- Test: `tests/test_pipeline_identidade.py`

**Interfaces:**
- Consumes: `identity.casar`, `identity.decidir`, tabelas da Tarefa 5
- Produces:
  - `identidade.resolver(conn, sistema: str, ano_tse: int) -> Resumo`, com `Resumo` tendo `aceites`, `fila`, `rejeicoes`, `sem_candidato`
  - `identidade.aprovar(conn, fila_id: int, candidatura_id: int, revisor: str) -> None`
  - `identidade.reprovar(conn, fila_id: int, revisor: str) -> None`
  - Tabela `fila_identidade (id, sistema, id_externo, candidatura_id, score, motivo, estado, revisor, revisado_em)`

- [ ] **Step 1: Escrever os testes que falham**

```python
# tests/test_pipeline_identidade.py
def test_resolver_bate_os_numeros_medidos(conn, base_leg57_e_tse2026):
    r = identidade.resolver(conn, "camara", 2026)
    assert r.aceites + r.fila + r.sem_candidato == 648
    assert r.aceites / 648 >= 0.70, f"aceite caiu para {r.aceites/648:.1%}, medido foi 77,6%"

def test_todo_aceite_tem_data_de_nascimento_igual(conn, base_leg57_e_tse2026):
    identidade.resolver(conn, "camara", 2026)
    with conn.cursor() as c:
        c.execute("""select count(*) from pessoa_identificador pi
                     join candidatura ca on ca.id = pi.candidatura_id
                     join pessoa p on p.id = pi.pessoa_id
                     where pi.metodo = 'nome_nascimento' and p.nascimento <> ca.nascimento""")
        assert c.fetchone()[0] == 0

def test_decisao_humana_nao_e_sobrescrita(conn, base_leg57_e_tse2026):
    identidade.resolver(conn, "camara", 2026)
    identidade.aprovar(conn, fila_id=1, candidatura_id=42, revisor="gabriel")
    identidade.resolver(conn, "camara", 2026)   # roda de novo
    with conn.cursor() as c:
        c.execute("select candidatura_id, revisor from pessoa_identificador where revisor is not null")
        assert c.fetchall() == [(42, "gabriel")]

def test_uma_pessoa_nao_tem_dois_identificadores_do_mesmo_sistema(conn, base_leg57_e_tse2026):
    identidade.resolver(conn, "camara", 2026)
    with conn.cursor() as c:
        c.execute("""select count(*) from (select pessoa_id, sistema from pessoa_identificador
                     group by 1,2 having count(*) > 1) x""")
        assert c.fetchone()[0] == 0
```

- [ ] **Step 2: Rodar e confirmar que falham**

Run: `pytest tests/test_pipeline_identidade.py -v`
Expected: FAIL

- [ ] **Step 3: Implementar `identidade.py` e `sql/005_fila_identidade.sql`**

`resolver` monta os índices de bloqueio em memória a partir das candidaturas do ano, percorre os registros do sistema pedido, pontua e grava: aceite vira `pessoa_identificador` com `metodo='nome_nascimento'`; fila vira linha em `fila_identidade` com `estado='pendente'`. Antes de gravar qualquer aceite, salta os `id_externo` que já têm `pessoa_identificador` com `revisor` não nulo.

- [ ] **Step 4: Rodar e confirmar que passam**

Run: `pytest tests/test_pipeline_identidade.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add sql/005_fila_identidade.sql src/portal/pipeline/identidade.py tests
git commit -m "feat: pipeline de identidade com fila de revisao humana imutavel"
```

---

## Task 8b: Fusão de pessoa pelo CPF do TSE

Tarefa acrescentada ao plano pelo Ruling 75, depois de o revisor da Tarefa 8 medir que o mesmo ser
humano como deputado e como senador vira **duas linhas `pessoa`**, com histórico partido em dois, e
que `test_uma_pessoa_nao_tem_dois_identificadores_do_mesmo_sistema` passa limpo porque são pessoas
distintas. Fere a promessa central do portal, que é histórico unificado, e nenhuma tarefa do plano
original a atribuía a ninguém.

**Files:**
- Create: a migracao desta tarefa, com o prefixo que `ls sql/` disser ser o proximo livre **acima
  do maior ja em disco** (Ruling 90). Nao use numero reservado em plano: foi assim que surgiu o buraco
  do `013`.
- Create: `src/portal/pipeline/fusao.py`
- Modify: `src/portal/pipeline/identidade.py` (só o docstring do módulo, que nomeia a lacuna)
- Test: `tests/test_fusao.py`

**Interfaces:**
- Consumes: `identidade_decisao` (Tarefa 8), `candidatura.cpf_hash` (Tarefa 6), `pessoa`
- Produces:
  - `fusao.candidatas(conn) -> list[Fusao]`, com `Fusao` tendo `manter`, `absorver`, `cpf_hash`, `evidencia`
  - `fusao.executar(conn, manter: int, absorver: int, evidencia: str) -> int`
  - `fusao.resolver_todas(conn) -> Resumo`
  - Tabelas `pessoa_fusao`, coluna `pessoa.fundida_em`

**Fatos medidos, não suponha:**
- `pessoa.cpf_hash` **nunca é preenchida por carregador nenhum**. A coluna `cpf` do CSV da Câmara vem
  vazia nos 7.889 registros (medido em 2026-11-04), e o Senado não publica CPF. A coluna existe no
  schema desde a migração 003 e está morta.
- `candidatura.cpf_hash` é `HMAC-SHA256(pepper, cpf)`, preenchida em 100% das 2.630 candidaturas de
  SP em 2026, zero sentinela (medido em 2026-11-05). Em 2024 o TSE suprime o CPF em 100% das 463.914
  linhas, então candidatura de 2024 não serve de elo.
- Logo **o elo corre candidatura para candidatura**, nunca pessoa para pessoa: duas pessoas cujas
  candidaturas aceitas compartilham `cpf_hash` são o mesmo ser humano.
- O pepper não pode ser rotacionado sem rebaixar todas as eras do TSE, então `cpf_hash` é estável
  entre eras e comparável ao longo do tempo. É isso que torna este elo possível.

- [ ] **Step 1: Escrever os testes que falham**

```python
# tests/test_fusao.py
def test_duas_pessoas_com_cpf_hash_igual_sao_candidatas(conn, base_deputado_e_senador):
    c = fusao.candidatas(conn)
    assert len(c) == 1
    assert {c[0].manter, c[0].absorver} == {base_deputado_e_senador.pid_camara,
                                            base_deputado_e_senador.pid_senado}

def test_cpf_hash_diferente_nunca_e_candidata(conn, base_dois_homonimos_cpf_diferente):
    assert fusao.candidatas(conn) == []

def test_candidatura_sem_cpf_hash_nao_gera_candidata(conn, base_2024_sem_cpf):
    # 2024 traz -4 em 100% das linhas; sem cpf_hash nao ha elo
    assert fusao.candidatas(conn) == []

def test_fusao_move_os_fatos_e_nao_apaga_a_pessoa(conn, base_deputado_e_senador):
    b = base_deputado_e_senador
    fusao.executar(conn, b.pid_camara, b.pid_senado, "cpf_hash")
    with conn.cursor() as c:
        c.execute("select count(*) from mandato where pessoa_id = %s", (b.pid_senado,))
        assert c.fetchone()[0] == 0
        c.execute("select count(*) from mandato where pessoa_id = %s", (b.pid_camara,))
        assert c.fetchone()[0] == 2
        c.execute("select fundida_em from pessoa where id = %s", (b.pid_senado,))
        assert c.fetchone()[0] == b.pid_camara

def test_fusao_registra_o_que_moveu(conn, base_deputado_e_senador):
    b = base_deputado_e_senador
    fusao.executar(conn, b.pid_camara, b.pid_senado, "cpf_hash")
    with conn.cursor(row_factory=dict_row) as c:
        c.execute("select * from pessoa_fusao where absorvida = %s", (b.pid_senado,))
        f = c.fetchone()
    assert f["evidencia"] == "cpf_hash"
    assert f["movidos"]["mandato"] == 2

def test_pessoa_fundida_nao_pode_ser_fundida_de_novo(conn, base_deputado_e_senador):
    b = base_deputado_e_senador
    fusao.executar(conn, b.pid_camara, b.pid_senado, "cpf_hash")
    with pytest.raises(ValueError, match="ja fundida"):
        fusao.executar(conn, b.pid_camara, b.pid_senado, "cpf_hash")

def test_identificador_de_sistema_repetido_impede_a_fusao(conn, base_duas_camaras):
    # as duas pessoas tem identificador 'camara': fundir violaria o indice unico parcial da 009
    with pytest.raises(ValueError, match="identificador"):
        fusao.executar(conn, base_duas_camaras.a, base_duas_camaras.b, "cpf_hash")

def test_decisao_humana_sobre_a_absorvida_e_preservada(conn, base_fusao_com_revisor):
    b = base_fusao_com_revisor
    fusao.executar(conn, b.manter, b.absorver, "cpf_hash")
    with conn.cursor() as c:
        c.execute("select revisor from identidade_decisao where revisor is not null")
        assert c.fetchone()[0] == "gabriel"
```

**Colisão com o índice de identificador da Tarefa 8.** A migração `009_identidade_decisao.sql`
criou um índice único parcial em `pessoa_identificador (pessoa_id, sistema)` para `camara`, `senado`
e `tse`. `fusao.executar` reaponta o identificador `camara` de uma pessoa para outra, e isso **viola
esse índice** quando as duas já têm identificador do mesmo sistema: medido, dá
`duplicate key value violates unique constraint "pessoa_identificador_pessoa_sistema_ux"`. E esse é
justamente o caso central da tarefa, porque duplicata de cadastro no mesmo sistema é o que a fusão
existe para resolver.

Então decida e **documente** qual das três: reapontar e apagar o identificador da absorvida (ela
deixa de ter identificador próprio, e `pessoa_fusao` guarda qual era); manter os dois e relaxar o
índice para excluir pessoa com `fundida_em` preenchido; ou recusar a fusão nesse caso. A primeira é a
que eu recomendo, porque preserva o índice como invariante e o registro do que havia fica em
`pessoa_fusao`. O teste `test_identificador_de_sistema_repetido_impede_a_fusao` acima **pressupõe a
terceira**: se você escolher outra, inverta esse teste e diga por quê.

**Colisão com o índice de vaga da Tarefa 8.** A migração `011_candidatura_vaga_unica.sql` criou um
índice único em `(pessoa_id, ano, cargo, turno)` sobre `candidatura` onde `pessoa_id` não é nulo.
`fusao.executar` reatribui `candidatura.pessoa_id`, então se as duas pessoas tiverem candidatura na
mesma vaga o índice recusa a fusão. **Isso é a constraint acertando, não um obstáculo:** o mesmo ser
humano não disputa a mesma vaga duas vezes, logo uma das duas atribuições está errada, e o
`cpf_hash` igual não diz qual. A fusão não pode escolher, e o caso é de julgamento humano.

Trate a violação com mensagem própria em vez de deixar estourar `UniqueViolation` crua, nomeando as
duas candidaturas em conflito e a vaga, e **não funda**. Teste abaixo.

```python
def test_vaga_disputada_pelas_duas_impede_a_fusao_e_nomeia_o_conflito(conn, base_fusao_mesma_vaga):
    b = base_fusao_mesma_vaga
    with pytest.raises(ValueError, match="mesma vaga"):
        fusao.executar(conn, b.manter, b.absorver, "cpf_hash")
    with conn.cursor() as c:
        c.execute("select count(*) from pessoa_fusao")
        assert c.fetchone()[0] == 0        # nada foi fundido
        c.execute("select fundida_em from pessoa where id = %s", (b.absorver,))
        assert c.fetchone()[0] is None
```

- [ ] **Step 2: Rodar e confirmar que falham**

Run: `pytest tests/test_fusao.py -v`
Expected: FAIL

- [ ] **Step 3: Escrever a migracao (prefixo medido, ver Files)**

`pessoa.fundida_em bigint references pessoa(id)`, nula no caso normal. `pessoa_fusao` com
`mantida`, `absorvida`, `evidencia`, `movidos jsonb`, `coleta_id not null`, `criado_em`, e unicidade
em `absorvida` (uma pessoa é absorvida uma vez só).

- [ ] **Step 4: Implementar `fusao.py`**

`candidatas` agrupa por `candidatura.cpf_hash` as pessoas ligadas por decisão **ativa**, e devolve os
grupos com mais de uma `pessoa` distinta. `manter` é a de menor `id` (a mais antiga), por ser
determinístico. `executar` reatribui as chaves estrangeiras numa transação, marca `fundida_em`,
grava `pessoa_fusao` com a contagem do que moveu, e **não apaga a linha absorvida**.

- [ ] **Step 5: Rodar e confirmar que passam**

Run: `pytest tests/test_fusao.py -v`
Expected: PASS, 9 testes

- [ ] **Step 6: Commit**

```bash
git add sql/ src/portal/pipeline/fusao.py tests/test_fusao.py
git commit -m "feat: fusao de pessoa pelo cpf_hash do TSE, nao destrutiva e auditavel"
```

---

## Task 9: Votações, votos e orientação de bancada

**Files:**
- Create: `sql/006_legislativo.sql`
- Modify: `src/portal/sources/camara.py`, `src/portal/sources/senado.py`, `src/portal/pipeline/load.py`
- Test: `tests/test_votacoes.py`

**Interfaces:**
- Consumes: Tarefas 5, 7, 8
- Produces:
  - `camara.URL_VOTOS = "https://dadosabertos.camara.leg.br/arquivos/votacoesVotos/csv/votacoesVotos-{ano}.csv"`
  - `camara.URL_ORIENTACOES = ".../votacoesOrientacoes/csv/votacoesOrientacoes-{ano}.csv"`
  - `camara.coletar_votos(conn, cliente, ano: int) -> int`
  - `senado.coletar_votacoes(conn, cliente, inicio: date, fim: date) -> int`, usando `GET /dadosabertos/votacao`
  - `load.carregar_votos(conn, coleta_id: int) -> int`
  - Tabelas `votacao`, `voto`, `orientacao`

**Atenção:** não existe endpoint `/deputados/{id}/votos` na API da Câmara. O voto individual sai de `/votacoes/{id}/votos` ou do arquivo anual. No Senado, `/senador/{codigo}/votacoes` está marcado DEPRECATED na própria especificação; usar `GET /dadosabertos/votacao`.

- [ ] **Step 1: Escrever os testes que falham**

```python
# tests/test_votacoes.py
def test_voto_exige_mandato_ativo_na_data(conn, base_votos):
    load.carregar_votos(conn, coleta_id)
    with conn.cursor() as c:
        c.execute("""select count(*) from voto v
                     join votacao vo on vo.id = v.votacao_id
                     left join mandato m on m.pessoa_id = v.pessoa_id
                          and vo.data_hora::date between m.inicio and coalesce(m.fim, '9999-12-31')
                     where m.id is null""")
        assert c.fetchone()[0] == 0

def test_infidelidade_cruza_voto_com_orientacao(conn, base_votos):
    load.carregar_votos(conn, coleta_id)
    with conn.cursor() as c:
        c.execute("select * from vw_infidelidade where pessoa_id = %s", (pid,))
        linha = c.fetchone()
    assert linha["votos_contra_orientacao"] <= linha["votos_com_orientacao_definida"]

def test_votacao_nao_nominal_nao_gera_voto(conn, base_votos):
    load.carregar_votos(conn, coleta_id)
    with conn.cursor() as c:
        c.execute("select count(*) from voto v join votacao vo on vo.id=v.votacao_id where not vo.nominal")
        assert c.fetchone()[0] == 0
```

- [ ] **Step 2: Rodar e confirmar que falham**

Run: `pytest tests/test_votacoes.py -v`
Expected: FAIL

- [ ] **Step 3: Escrever `sql/006_legislativo.sql` e implementar a carga**

Inclui a view `vw_infidelidade`, que agrega por `pessoa_id` as colunas `votos_com_orientacao_definida` e `votos_contra_orientacao`, ignorando orientação `Liberado`.

- [ ] **Step 4: Rodar e confirmar que passam**

Run: `pytest tests/test_votacoes.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add sql/006_legislativo.sql src/portal tests/test_votacoes.py
git commit -m "feat: votacoes, votos nominais e orientacao de bancada"
```

---

## Task 10: Eventos, presença e proposições

**Files:**
- Modify: `sql/006_legislativo.sql` ou criar `sql/007_presenca_proposicao.sql`
- Modify: `src/portal/sources/camara.py`, `src/portal/sources/senado.py`, `src/portal/pipeline/load.py`
- Test: `tests/test_presenca.py`, `tests/test_proposicoes.py`

**Interfaces:**
- Consumes: Tarefas 5, 7, 8, 9
- Produces:
  - `camara.URL_PRESENCA = ".../eventosPresencaDeputados/csv/eventosPresencaDeputados-{ano}.csv"`
  - `camara.URL_EVENTOS = ".../eventos/csv/eventos-{ano}.csv"`
  - `camara.URL_AUTORES = ".../proposicoesAutores/csv/proposicoesAutores-{ano}.csv"`
  - `load.carregar_presenca(conn, coleta_id: int) -> int`
  - `load.carregar_proposicoes(conn, coleta_id: int) -> int`
  - Tabelas `evento`, `presenca`, `proposicao`, `proposicao_autoria`, `proposicao_tema`
  - View `vw_presenca` com `pessoa_id`, `eventos_total`, `deliberativos_total`, `deliberativos_presente`, `outros_total`, `outros_presente`, onde `eventos_total = deliberativos_total + outros_total`

- [ ] **Step 1: Escrever os testes que falham**

```python
# tests/test_presenca.py
def test_separa_deliberativo_de_nao_deliberativo(conn, base_presenca):
    with conn.cursor() as c:
        c.execute("select * from vw_presenca where pessoa_id = %s", (pid,))
        v = c.fetchone()
    assert v["deliberativos_total"] > 0
    assert v["deliberativos_total"] + v["outros_total"] == v["eventos_total"]

def test_licenca_do_senado_nao_conta_como_falta(conn, base_presenca_senado):
    with conn.cursor() as c:
        c.execute("select deliberativos_total from vw_presenca where pessoa_id = %s", (pid_licenciado,))
        assert c.fetchone()[0] == 0   # periodo de licenca sai do denominador
```

```python
# tests/test_proposicoes.py
def test_autoria_liga_proposicao_a_pessoa_resolvida(conn, base_proposicoes):
    with conn.cursor() as c:
        c.execute("select count(*) from proposicao_autoria where pessoa_id is null")
        assert c.fetchone()[0] == 0
```

- [ ] **Step 2: Rodar e confirmar que falham**

Run: `pytest tests/test_presenca.py tests/test_proposicoes.py -v`
Expected: FAIL

- [ ] **Step 3: Implementar**

`evento.deliberativo` sai do tipo de evento, via `/referencias/eventos/codTipoEvento`. `vw_presenca` tira do denominador os dias cobertos por licença registrada.

- [ ] **Step 4: Rodar e confirmar que passam**

Run: `pytest tests/test_presenca.py tests/test_proposicoes.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add sql src/portal tests
git commit -m "feat: eventos, presenca por tipo e proposicoes com autoria"
```

---

## Task 11: Backfill retomável, freshness e CLI

**Files:**
- Create: `src/portal/pipeline/backfill.py`, `src/portal/cli.py`
- Create: `sql/008_backfill_estado.sql`
- Test: `tests/test_backfill.py`

**Interfaces:**
- Consumes: todas as fontes anteriores
- Produces:
  - `backfill.ERAS: list[int]` na ordem da seção 7.1 da spec: `[2026, 2022, 2018, 2014, 2010, 2006, 2002, 1998, 2024, 2020, 2016, 2012, 2008, 2004, 2000]`, e então 1996 para trás
  - `backfill.executar(conn, cliente, eras: list[int] | None = None) -> Resumo`
  - `cli` com os comandos `collect`, `load`, `backfill`, `identity`, `freshness`
  - Tabela `backfill_estado (era int primary key, etapa text, concluida_em timestamptz)`

- [ ] **Step 1: Escrever os testes que falham**

```python
# tests/test_backfill.py
def test_ordem_das_eras_comeca_pelo_recente_e_geral_antes_de_municipal():
    assert backfill.ERAS[:4] == [2026, 2022, 2018, 2014]
    assert backfill.ERAS.index(2026) < backfill.ERAS.index(2024)

def test_retomada_produz_o_mesmo_banco(conn, cliente_falso):
    cliente_falso.falhar_em(era=2018)
    backfill.executar(conn, cliente_falso)         # morre em 2018
    cliente_falso.parar_de_falhar()
    backfill.executar(conn, cliente_falso)         # retoma
    estado_a = snapshot(conn)
    zerar(conn); backfill.executar(conn, cliente_falso)   # roda inteiro
    assert snapshot(conn) == estado_a

def test_fonte_fora_do_ar_nao_derruba_a_rodada(conn, cliente_falso):
    cliente_falso.derrubar("senado_api")
    r = backfill.executar(conn, cliente_falso, eras=[2026])
    assert r.eras_concluidas == [2026]
    with conn.cursor() as c:
        c.execute("select ultimo_erro is not null from freshness where fonte='senado_api'")
        assert c.fetchone()[0] is True

def test_load_nao_toca_a_rede(conn, bloquear_rede):
    backfill.carregar_tudo(conn)   # so transformacao
    # bloquear_rede levanta se qualquer socket abrir
```

- [ ] **Step 2: Rodar e confirmar que falham**

Run: `pytest tests/test_backfill.py -v`
Expected: FAIL

- [ ] **Step 3: Implementar `backfill.py` e `cli.py`**

`executar` grava `backfill_estado` por era e etapa, e salta o que já tem `concluida_em`. Exceção de uma fonte é capturada por fonte, registrada em `freshness`, e a era segue com as demais.

- [ ] **Step 4: Rodar e confirmar que passam**

Run: `pytest tests/test_backfill.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/portal/pipeline/backfill.py src/portal/cli.py sql/008_backfill_estado.sql tests
git commit -m "feat: backfill retomavel por era, freshness e cli"
```

---

## Task 12: Portal, busca e perfil

**Files:**
- Create: `web/` (Next.js App Router), `web/app/page.tsx`, `web/app/politico/[id]/page.tsx`
- Create: `web/lib/db.ts`, `web/lib/queries.ts`
- Test: `web/tests/perfil.spec.ts`

**Interfaces:**
- Consumes: todas as tabelas e views anteriores
- Produces: rotas `/` (busca) e `/politico/{id}` (perfil com linha do tempo)

- [ ] **Step 1: Escrever os testes que falham**

```typescript
// web/tests/perfil.spec.ts
test("perfil de deputado mostra voto com a orientacao ao lado", async ({ page }) => {
  await page.goto(`/politico/${ID_DEPUTADO}`);
  const linha = page.getByTestId("voto").first();
  await expect(linha.getByTestId("voto-parlamentar")).toBeVisible();
  await expect(linha.getByTestId("orientacao-bancada")).toBeVisible();
});

test("cargo sem o dado diz que o dado nao existe", async ({ page }) => {
  await page.goto(`/politico/${ID_VEREADOR}`);
  await expect(page.getByTestId("presenca")).toContainText("não existe para este cargo");
  await expect(page.getByTestId("presenca")).not.toContainText("0 de 0");
});

test("todo numero tem link para a fonte", async ({ page }) => {
  await page.goto(`/politico/${ID_DEPUTADO}`);
  for (const el of await page.getByTestId("fato").all()) {
    await expect(el.getByTestId("fonte")).toHaveAttribute("href", /^https?:\/\//);
  }
});

test("rodape mostra o frescor de cada fonte", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("freshness")).toContainText(/atualizado em \d{2}\/\d{2}/);
});
```

- [ ] **Step 2: Rodar e confirmar que falham**

Run: `cd web && npx playwright test`
Expected: FAIL

- [ ] **Step 3: Implementar as rotas**

Server components consultando o Postgres por `web/lib/queries.ts`. O perfil monta a linha do tempo unindo `votacao`, `presenca`, `proposicao_autoria`, `mandato` e `candidatura`, ordenada por data desconhecida ao final. Cada fato renderiza o link de `coleta.url`.

- [ ] **Step 4: Rodar e confirmar que passam**

Run: `cd web && npx playwright test`
Expected: PASS, 4 testes

- [ ] **Step 5: Commit**

```bash
git add web
git commit -m "feat: portal com busca, perfil e linha do tempo"
```

---

## Task 13: Filiações, lideranças e comissões

Cobre os requisitos 5 e 10 da seção 3.1 da spec, que as tarefas anteriores deixaram sem carga.

**Files:**
- Create: `sql/009_orgao_lideranca.sql`
- Modify: `src/portal/sources/camara.py`, `src/portal/sources/senado.py`, `src/portal/pipeline/load.py`
- Test: `tests/test_orgaos.py`

**Interfaces:**
- Consumes: Tarefas 5, 7, 8
- Produces:
  - `camara.URL_ORGAOS_DEPUTADOS = ".../orgaosDeputados/csv/orgaosDeputados-L{legislatura}.csv"`
  - `camara.coletar_orgaos(conn, cliente) -> int`, usando `GET /orgaos`
  - `camara.coletar_lideres(conn, cliente, legislatura: int) -> int`, usando `GET /legislaturas/{id}/lideres`
  - `camara.coletar_historico(conn, cliente, id_deputado: str) -> int`, usando `GET /deputados/{id}/historico`
  - `senado.coletar_filiacoes(conn, cliente, codigo: str) -> int`, usando `GET /senador/{codigo}/filiacoes`
  - `senado.coletar_comissoes(conn, cliente, codigo: str) -> int`, usando `GET /senador/{codigo}/comissoes`
  - `senado.coletar_liderancas(conn, cliente) -> int`, usando `GET /composicao/lideranca`
  - `load.carregar_orgaos(conn, coleta_id: int) -> int`
  - `load.carregar_filiacoes(conn, coleta_id: int) -> int`
  - Tabelas `orgao`, `orgao_membro`, e carga de `filiacao`
  - View `vw_trocas_partido` com `pessoa_id`, `trocas`, `partidos`

**Atenção:** a filiação do deputado não tem endpoint próprio. Sai de
`GET /deputados/{id}/historico`, que registra mudança de exercício parlamentar incluindo troca
de partido, e do campo de partido em cada candidatura do TSE. Não existe API de filiação
partidária no TSE.

- [ ] **Step 1: Escrever os testes que falham**

```python
# tests/test_orgaos.py
def test_filiacao_do_senado_tem_periodo_com_inicio(conn, base_filiacoes):
    with conn.cursor() as c:
        c.execute("select count(*) from filiacao where inicio is null")
        assert c.fetchone()[0] == 0

def test_filiacao_do_deputado_sai_do_historico(conn, base_historico_camara):
    load.carregar_filiacoes(conn, base_historico_camara.coleta_id)
    with conn.cursor() as c:
        c.execute("""select count(*) from filiacao f
                     join pessoa_identificador pi on pi.pessoa_id = f.pessoa_id
                     where pi.sistema = 'camara'""")
        assert c.fetchone()[0] > 0

def test_trocas_de_partido_conta_distintos_menos_um(conn, base_filiacoes):
    with conn.cursor() as c:
        c.execute("select trocas, cardinality(partidos) from vw_trocas_partido where pessoa_id = %s",
                  (base_filiacoes.pid,))
        trocas, n = c.fetchone()
    assert trocas == n - 1

def test_membro_de_comissao_tem_cargo_e_inicio(conn, base_comissoes):
    with conn.cursor() as c:
        c.execute("select count(*) from orgao_membro where cargo is null or inicio is null")
        assert c.fetchone()[0] == 0

def test_orgao_extinto_sem_membros_carrega_sem_erro(conn, base_comissoes):
    # comissao extinta aparece em /orgaos sem composicao atual; a carga nao deve falhar
    with conn.cursor() as c:
        c.execute("""select count(*) from orgao o
                     left join orgao_membro m on m.orgao_id = o.id where m.orgao_id is null""")
        assert c.fetchone()[0] >= 1
```

- [ ] **Step 2: Rodar e confirmar que falham**

Run: `pytest tests/test_orgaos.py -v`
Expected: FAIL

- [ ] **Step 3: Escrever `sql/009_orgao_lideranca.sql` e implementar as coletas e cargas**

`vw_trocas_partido` agrega `filiacao` por `pessoa_id`, junta os partidos distintos em ordem
cronológica no array `partidos` e devolve `trocas = cardinality(partidos) - 1`.

- [ ] **Step 4: Rodar e confirmar que passam**

Run: `pytest tests/test_orgaos.py -v`
Expected: PASS, 5 testes

- [ ] **Step 5: Commit**

```bash
git add sql/009_orgao_lideranca.sql src/portal tests/test_orgaos.py
git commit -m "feat: filiacoes, liderancas e composicao de comissoes"
```

---

## Task 14: Discursos e busca de texto integral

Cobre o requisito 9 da seção 3.1 da spec.

**Files:**
- Create: `sql/010_discurso.sql`
- Modify: `src/portal/sources/camara.py`, `src/portal/sources/senado.py`, `src/portal/pipeline/load.py`
- Modify: `web/app/politico/[id]/page.tsx`, `web/lib/queries.ts`
- Test: `tests/test_discursos.py`, `web/tests/busca-discurso.spec.ts`

**Interfaces:**
- Consumes: Tarefas 5, 7, 8, 12
- Produces:
  - `camara.coletar_discursos(conn, cliente, id_deputado: str) -> int`, usando `GET /deputados/{id}/discursos`
  - `senado.coletar_discursos(conn, cliente, codigo: str) -> int`, usando `GET /senador/{codigo}/discursos`
  - `senado.coletar_notas_sessao(conn, cliente, id_sessao: str) -> int`, usando `GET /taquigrafia/notas/sessao/{id}`
  - `senado.obter_texto_integral(cliente, codigo_pronunciamento: str) -> str`, usando `GET /discurso/texto-integral/{codigo}`
  - `load.carregar_discursos(conn, coleta_id: int) -> int`
  - `queries.buscarDiscursos(pessoaId: number, termo: string)` em `web/lib/queries.ts`
  - Tabela `discurso`, com `texto_tsv tsvector` e índice GIN

- [ ] **Step 1: Escrever os testes que falham**

```python
# tests/test_discursos.py
def test_tsvector_usa_configuracao_portuguese(conn):
    with conn.cursor() as c:
        c.execute("""select to_tsvector('portuguese', 'as reformas tributarias')
                     @@ to_tsquery('portuguese', 'reforma')""")
        assert c.fetchone()[0] is True

def test_busca_encontra_termo_no_texto_e_nao_so_no_sumario(conn, base_discursos):
    with conn.cursor() as c:
        c.execute("""select count(*) from discurso
                     where texto_tsv @@ to_tsquery('portuguese', %s)
                       and sumario not ilike %s""", ("saneamento", "%saneamento%"))
        assert c.fetchone()[0] > 0

def test_discurso_sem_texto_integral_nao_bloqueia_a_carga(conn, base_discursos_sem_texto):
    # parte dos pronunciamentos vem com sumario e sem texto
    assert load.carregar_discursos(conn, base_discursos_sem_texto.coleta_id) > 0
    with conn.cursor() as c:
        c.execute("select count(*) from discurso where texto is null and sumario is not null")
        assert c.fetchone()[0] > 0

def test_sumario_e_pesquisavel_quando_nao_ha_texto(conn, base_discursos_sem_texto):
    load.carregar_discursos(conn, base_discursos_sem_texto.coleta_id)
    with conn.cursor() as c:
        c.execute("""select count(*) from discurso
                     where texto is null and texto_tsv @@ to_tsquery('portuguese', 'reforma')""")
        assert c.fetchone()[0] > 0

def test_indice_gin_existe(conn):
    with conn.cursor() as c:
        c.execute("""select count(*) from pg_indexes
                     where tablename = 'discurso' and indexdef ilike '%gin%'""")
        assert c.fetchone()[0] == 1
```

```typescript
// web/tests/busca-discurso.spec.ts
test("busca por palavra dentro do discurso devolve o trecho com a fonte", async ({ page }) => {
  await page.goto(`/politico/${ID_DEPUTADO}?q=saneamento`);
  const r = page.getByTestId("resultado-discurso").first();
  await expect(r.getByTestId("trecho")).toContainText(/saneamento/i);
  await expect(r.getByTestId("fonte")).toHaveAttribute("href", /^https?:/);
});
```

- [ ] **Step 2: Rodar e confirmar que falham**

Run: `pytest tests/test_discursos.py -v`, depois `cd web && npx playwright test busca-discurso`
Expected: FAIL

- [ ] **Step 3: Escrever `sql/010_discurso.sql` e implementar**

`texto_tsv` é coluna gerada:
`GENERATED ALWAYS AS (to_tsvector('portuguese', coalesce(texto, sumario, ''))) STORED`,
com índice GIN. O `coalesce` é o que faz o sumário continuar pesquisável quando o texto
integral não vem, resolvendo os dois últimos testes de uma vez.

- [ ] **Step 4: Rodar e confirmar que passam**

Run: `pytest tests/test_discursos.py -v`, depois `cd web && npx playwright test busca-discurso`
Expected: PASS, 5 testes Python e 1 Playwright

- [ ] **Step 5: Commit**

```bash
git add sql/010_discurso.sql src/portal web tests/test_discursos.py
git commit -m "feat: discursos com busca de texto integral em portugues"
```

---

## Cobertura dos critérios de aceitação da spec

| Critério da spec, seção 13 | Tarefa |
|---|---|
| 1. Parlamentares em exercício com identidade revisada | 8 |
| 2. Conjunto de ouro com precisão 0,98 e revocação 0,95 | 4 |
| 3. Perfil de deputado com votos, presença, proposições, discursos | 9, 10, 12, 14 |
| 4. Equivalente para senador | 7, 9, 10, 12, 13, 14 |
| 5. Todo número com link para a origem | 1 (coluna `coleta_id`), 12 (link na tela) |
| 6. Frescor por fonte visível | 11, 12 |
| 7. Retomada produz o mesmo banco | 11 |
| 8. Transformação sem chamada de rede | 5, 11 |
| 9. Cargo sem o dado diz que não existe | 12 |

Nenhuma lacuna. Os requisitos 5, 9 e 10 da seção 3.1 da spec, que a primeira versão deste
plano deixou sem tarefa, são cobertos pelas Tarefas 13 e 14 abaixo.
