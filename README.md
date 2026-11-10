# Portal de transparência política

Cruza as APIs federais de dados abertos (Câmara, Senado, TSE) para que um leitor possa julgar um
político. A regra que governa o projeto inteiro: **todo fato na tela carrega o link da fonte que o
prova, com a hora da cópia.** Quando o dado não existe, a página diz que não existe em vez de
mostrar zero.

## O que você precisa

- Docker (o Postgres 16 sobe pelo `docker-compose.yml`)
- Python 3.14 com o venv do projeto em `.venv`
- Node, para o portal em Next.js

## Ver o portal funcionando, do jeito mais rápido

Não precisa coletar nada. O banco `portal_t13fus2` já tem a carga real medida: 7945 pessoas, 295 mil
votos, 222 mil presenças, 1566 filiações, 2249 órgãos, 1041 coletas.

```bash
docker compose up -d
```

Crie o `.env` na raiz (ele é ignorado pelo git):

```
PORTAL_PG_DSN=postgresql://portal:portal@localhost:5432/portal_t13fus2
PORTAL_RAW_DIR=raw
```

E o `web/.env.local`, com a mesma linha do DSN:

```
PORTAL_PG_DSN=postgresql://portal:portal@localhost:5432/portal_t13fus2
```

Aplique as migrações que faltarem nesse banco e suba o portal:

```bash
PORTAL_PG_DSN=postgresql://portal:portal@localhost:5432/portal_t13fus2 .venv/Scripts/python.exe -m portal.cli migrate
```

```bash
npm --prefix web run dev
```

Abra `http://localhost:3000`, busque um nome, ou vá direto a um perfil com muito dado:
`http://localhost:3000/politico/8060`.

## Montar do zero, num banco vazio

A ordem importa, e cada passo depende do anterior.

```bash
docker compose up -d
```

```bash
.venv/Scripts/python.exe -m portal.cli migrate
```

Antes de coletar o TSE, defina o segredo do HMAC que protege o `cpf_hash`. Ele nunca vai para o
repositório nem para o banco, e **trocá-lo invalida todo cruzamento por CPF já gravado**, porque o
CPF inteiro não existe em nenhuma camada local.

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Ponha o valor em `PORTAL_CPF_PEPPER`, no `.env`. Depois:

```bash
.venv/Scripts/python.exe -m portal.cli collect
```

```bash
.venv/Scripts/python.exe -m portal.cli load
```

```bash
.venv/Scripts/python.exe -m portal.cli collect --dependentes
```

O `--dependentes` é obrigatório e vem depois do primeiro `load`, porque os recursos por parlamentar
só existem quando os nomes já estão no banco. Sem ele, nenhum senador tem data de nascimento, e sem
data nenhum senador é aceito nem entra na fusão. Rode o `load` outra vez em seguida.

Para votações e pronunciamentos do Senado, a janela é obrigatória, porque a fonte sem período
devolve só os últimos 30 dias com status 200 e documenta isso no próprio corpo da resposta:

```bash
.venv/Scripts/python.exe -m portal.cli collect --senado-votacoes 2025-01-01 2025-12-31
```

As eras antigas do TSE entram pelo `backfill`, que é retomável:

```bash
.venv/Scripts/python.exe -m portal.cli backfill
```

E a identidade, que é o passo que une a mesma pessoa entre as três bases:

```bash
.venv/Scripts/python.exe -m portal.cli identity --fusao
```

## Saber o que o portal não sabe

```bash
.venv/Scripts/python.exe -m portal.cli freshness
```

Mostra, por fonte, a última cópia válida, o que está caindo e as lacunas acionáveis. Com
`--exigir-tudo-ok` ele sai com código 1 quando o portal não sabe o que deveria saber, que é a forma
de usá-lo em automação.

## Testes

A suite exige o Postgres de pé e recria o próprio banco.

```bash
.venv/Scripts/python.exe -m pytest -q
```

**Um sufixo de banco por rodada, e nunca duas rodadas do mesmo sufixo ao mesmo tempo.** Para rodar
em paralelo com outra sessão, dê a ela um sufixo próprio com `PORTAL_TEST_SUFIXO`. Sem isso, a
fixture `dsn_teste` derruba o banco da outra rodada com `AdminShutdown` no meio dela.

```bash
PORTAL_TEST_SUFIXO=minharodada .venv/Scripts/python.exe -m pytest -q
```

O portal tem testes de navegador em Playwright, contra uma fixture própria:

```bash
npm --prefix web run fixture && npm --prefix web test
```

## O que este portal ainda não responde

Escrito aqui porque descobrir isso na tela custa mais caro:

- **`mandato` está vazia.** O exercício real de cada deputado está na camada bruta esperando
  cobertura por dia, então o portal não responde "quem estava em exercício em tal data".
- **A fonte de presença lista só quem esteve presente.** Não existe registro de ausência, e por isso
  nenhuma página publica taxa de presença.
- **O histórico de filiação não aparece em tela nenhuma.** A tabela existe e está carregada, mas 18
  pares de filiação se sobrepõem em 10 pessoas, e 12 desses pares são partidos de fato diferentes.
  Pôr isso na tela antes de resolver a sobreposição publicaria contradição sobre pessoa nomeada.
- **Discursos com busca de texto integral** estão implementados no branch
  `feat/task-14-discursos`, ainda sem revisão e sem certificação da suite inteira.
- **Dinheiro, antecedentes e rede** são sub-projetos que ainda não começaram, e dependem de chaves
  de API a pedir: Portal da Transparência, e-Agendas e INLABS.
