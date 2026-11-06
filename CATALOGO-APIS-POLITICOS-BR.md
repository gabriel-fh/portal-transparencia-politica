# Catálogo de APIs públicas federais sobre políticos no Brasil

Levantamento verificado em 4 de novembro de 2026. Toda API listada aqui foi testada ao vivo
nesta data, e o estado de cada uma está marcado. As especificações OpenAPI foram baixadas e os
endpoints extraídos dos arquivos oficiais, não de documentação de terceiros.

Legenda de status:

- **OK** : respondeu com dados na verificação.
- **CHAVE** : funciona, mas exige cadastro ou token.
- **LOTE** : não tem API REST, só arquivo para download (CSV, ZIP, XML).
- **INSTÁVEL** : respondeu de forma intermitente durante os testes.
- **SEM API** : só existe consulta via tela, exige raspagem.

---

## Sumário

1. [Poder Legislativo](#1-poder-legislativo)
2. [Poder Executivo](#2-poder-executivo)
3. [Controle externo e Judiciário](#3-controle-externo-e-judiciário)
4. [Justiça Eleitoral](#4-justiça-eleitoral)
5. [Bases de apoio](#5-bases-de-apoio)
6. [Mapa: pergunta de investigação para fonte](#6-mapa-pergunta-de-investigação-para-fonte)
7. [O que não existe em API](#7-o-que-não-existe-em-api)
8. [Arquitetura do portal unificado](#8-arquitetura-do-portal-unificado)
9. [Ordem de implementação](#9-ordem-de-implementação)

---

## 1. Poder Legislativo

### 1.1 Câmara dos Deputados, API de Dados Abertos v2: OK

- Base: `https://dadosabertos.camara.leg.br/api/v2/`
- Spec OpenAPI: `https://dadosabertos.camara.leg.br/api/v2/api-docs` (versão 0.4.347, 26/10/2026)
- Sem autenticação. Aceita `Accept: application/json` ou `application/xml`.
- **Atenção**: a API esteve intermitente durante os testes (504 e 405 esporádicos). Em
  produção, trate timeout como esperado e tenha o caminho de arquivos em lote como alternativa.

São 76 endpoints. Agrupados:

**Deputados (13 endpoints)**

| Endpoint | Entrega |
|---|---|
| `GET /deputados` | Busca e lista deputados por legislatura, UF, partido, nome, sexo |
| `GET /deputados/{id}` | Ficha: nome civil, nascimento, naturalidade, escolaridade, gabinete, redes |
| `GET /deputados/{id}/despesas` | Cota parlamentar (CEAP) item a item: fornecedor, CNPJ, valor, documento, URL da nota |
| `GET /deputados/{id}/discursos` | Discursos com data, sumário, transcrição e vídeo |
| `GET /deputados/{id}/eventos` | Eventos (sessões, reuniões, audiências) em que participou |
| `GET /deputados/{id}/frentes` | Frentes parlamentares de que é integrante |
| `GET /deputados/{id}/historico` | Mudanças no exercício: posse, licença, afastamento, troca de partido |
| `GET /deputados/{id}/mandatosExternos` | Outros cargos eletivos já exercidos na carreira |
| `GET /deputados/{id}/ocupacoes` | Empregos e atividades declarados |
| `GET /deputados/{id}/orgaos` | Comissões de que é membro, com cargo e período |
| `GET /deputados/{id}/profissoes` | Profissões declaradas |
| `GET /legislaturas/{id}/lideres` | Líderes, vice-líderes e representantes na legislatura |
| `GET /legislaturas/{id}/mesa` | Composição da Mesa Diretora |

**Proposições (7 endpoints)**

`GET /proposicoes`, `/proposicoes/{id}`, `/{id}/autores`, `/{id}/relacionadas`,
`/{id}/temas`, `/{id}/tramitacoes`, `/{id}/votacoes`.

Entrega: todo projeto de lei, PEC, requerimento, MPV e emenda, com autoria, tema, histórico
completo de tramitação passo a passo e as votações ligadas a ele.

**Votações (4 endpoints)**

`GET /votacoes`, `/votacoes/{id}`, `/votacoes/{id}/orientacoes`, `/votacoes/{id}/votos`.

`/votos` é o que diz como cada parlamentar votou, nominalmente. `/orientacoes` traz a
recomendação de cada liderança, o que permite medir fidelidade partidária.

**Importante**: não existe `/deputados/{id}/votos`. Para montar o histórico de voto de uma
pessoa é preciso varrer todas as votações e filtrar, ou usar o arquivo em lote
`votacoesVotos-{ano}.csv`.

**Eventos (6 endpoints)**

`GET /eventos`, `/eventos/{id}`, `/{id}/deputados`, `/{id}/orgaos`, `/{id}/pauta`,
`/{id}/votacoes`.

**Órgãos, partidos, blocos, frentes, grupos, legislaturas (22 endpoints)**

`/orgaos` e `/orgaos/{id}/membros` dão a composição de comissões. `/partidos/{id}/membros`
e `/partidos/{id}/lideres` dão a bancada ao longo do tempo. `/blocos`, `/frentes`,
`/grupos` (grupos interparlamentares com outros países) completam o quadro de alianças.

**Referências (24 endpoints)**

`/referencias/*` são tabelas de domínio (tipos de proposição, situações de tramitação,
tipos de despesa da cota, UFs, temas). Carregue uma vez e guarde em cache.

### 1.2 Câmara, arquivos em lote: OK

Base: `https://dadosabertos.camara.leg.br/arquivos/{conjunto}/{formato}/{arquivo}`
Formatos: `csv`, `json`, `xlsx`, `xml`, `ods`, `parquet`.

Verificados ao vivo em 04/11/2026:

| Arquivo | Tamanho | Entrega |
|---|---|---|
| `deputados/csv/deputados.csv` | 1,4 MB | 7.889 deputados de toda a história, com nome civil, nascimento, naturalidade |
| `votacoesVotos/csv/votacoesVotos-2026.csv` | 17,6 MB | Todo voto nominal do ano, um registro por deputado por votação |
| `eventosPresencaDeputados/csv/eventosPresencaDeputados-2026.csv` | 9,9 MB | **Só presentes, 5 colunas, sem nenhuma linha de ausência** (medido em 2026-11-05). A afirmação anterior desta linha, "presença e ausência evento a evento", era falsa e foi escrita por mim antes de medir. Logo **não existe denominador nesta fonte**: 788 de 3225 eventos de 2025 (24%) não têm linha de presença nenhuma, comissão tem membros que a fonte não publica, e 94 dos 648 deputados da legislatura 57 não aparecem em sessão deliberativa alguma em 2025 (suplentes que não assumiram), então um denominador por termo publicaria "faltou 100%" deles |
| `proposicoesAutores/csv/proposicoesAutores-2026.csv` | 15,1 MB | Autoria de proposições do ano |

Outros conjuntos: `deputadosOcupacoes`, `deputadosProfissoes`, `orgaosDeputados-L{leg}`,
`proposicoes-{ano}`, `proposicoesTemas-{ano}`, `votacoes-{ano}`, `votacoesOrientacoes-{ano}`,
`votacoesObjetos-{ano}`, `votacoesProposicoes-{ano}`, `eventos-{ano}`, `eventosOrgaos-{ano}`,
`eventosRequerimentos-{ano}`, `frentes`, `frentesDeputados`, `grupos`, `gruposMembros`,
`gruposHistorico`, `legislaturas`, `legislaturasMesas`, `orgaos`, `funcionarios`,
`licitacoes-{ano}`, `licitacoesContratos`, `licitacoesItens`, `licitacoesPropostas`,
`tecadTermos`, `tecadCategorias`.

### 1.3 Câmara, Cota Parlamentar (CEAP) consolidada: OK

`https://www.camara.leg.br/cotas/Ano-{ano}.csv.zip`

Verificado: `Ano-2026.csv.zip` com 4,5 MB. Também existe em `.xlsx`, `.json`, `.xml`.

Traz todo reembolso de cota: tipo de despesa, fornecedor com CNPJ ou CPF, valor do
documento, valor glosado, valor líquido, número da nota fiscal e link para a imagem do
documento. É a base de gasto público por parlamentar com mais granularidade que existe.

### 1.4 Senado Federal, API de Dados Abertos: OK

- Base: `https://legis.senado.leg.br/dadosabertos/`
- Spec OpenAPI 3.1: `https://legis.senado.leg.br/dadosabertos/v3/api-docs`
- Sem autenticação. Padrão XML, JSON via `Accept: application/json`.
- Respostas vêm aninhadas em um envelope com `Metadados` e `noNamespaceSchemaLocation`.

São 144 endpoints. Vários estão marcados DEPRECATED na própria especificação, por causa da
migração do modelo "Matéria" para o modelo "Processo". Use os novos.

**Parlamentar (14 endpoints)**

| Endpoint | Entrega |
|---|---|
| `GET /senador/lista/atual` | Senadores em exercício |
| `GET /senador/afastados` | Senadores fora de exercício no momento |
| `GET /senador/lista/legislatura/{leg}` | Composição histórica por legislatura |
| `GET /senador/{codigo}` | Ficha do senador |
| `GET /senador/{codigo}/mandatos` | Mandatos, com suplentes e titularidade |
| `GET /senador/{codigo}/filiacoes` | Histórico de filiação partidária |
| `GET /senador/{codigo}/cargos` | Cargos ocupados (Mesa, presidência de comissão) |
| `GET /senador/{codigo}/comissoes` | Comissões de que é membro |
| `GET /senador/{codigo}/licencas` | Licenças oficiais, inclusive as que explicam ausência |
| `GET /senador/{codigo}/profissao` | Profissões declaradas |
| `GET /senador/{codigo}/historicoAcademico` | Formação |
| `GET /senador/{codigo}/discursos` | Discursos |
| `GET /senador/{codigo}/apartes` | Apartes |
| `GET /senador/partidos` | Partidos ativos e extintos |

**Votação (4 endpoints)**

| Endpoint | Entrega |
|---|---|
| `GET /votacao` | **Endpoint atual**. Votos nominais em processos legislativos |
| `GET /votacaoComissao/parlamentar/{codigo}` | Votações em comissão por parlamentar |
| `GET /votacaoComissao/comissao/{sigla}` | Votações de uma comissão |
| `GET /votacaoComissao/materia/{sigla}/{num}/{ano}` | Votações em comissão de uma matéria |

Os endpoints `/senador/{codigo}/votacoes`, `/plenario/lista/votacao/{data}` e
`/plenario/votacao/nominal/{ano}` estão marcados DEPRECATED. O legado ainda responde 200 hoje,
mas não construa sobre ele.

**Processo legislativo, modelo novo (19 endpoints)**

`GET /processo` (lista com filtros), `/processo/{id}`, `/processo/documento`,
`/processo/emenda`, `/processo/relatoria`, `/processo/prazo`, e as tabelas de domínio
`/processo/assuntos`, `/classes`, `/destinos`, `/entes`, `/siglas`, `/tipos-autor`,
`/tipos-decisao`, `/tipos-situacao`, `/tipos-atualizacao`, `/documento/tipos`.

**Autoria e relatoria**

`GET /autor/lista/atual` lista os parlamentares autores de processos em tramitação.
`GET /materia/distribuicao/autoria` e `/materia/distribuicao/relatoria/{sigla}` dão a
distribuição por comissão e parlamentar.

**Plenário (21 endpoints)**

Agenda (`/plenario/agenda/dia/{data}`, `/mes/{data}`, `/cn/{data}`, `/atual/iCal`),
resultado de sessão (`/plenario/resultado/{data}`, `/resultado/mes/{data}`,
`/resultado/cn/{data}`), encontros legislativos (`/plenario/encontro/{codigo}` com `/pauta`,
`/resultado`, `/resumo`), discursos por período (`/plenario/lista/discursos/{ini}/{fim}`),
orientação de bancada (`/plenario/votacao/orientacaoBancada/{data}`).

**Vetos presidenciais (4 endpoints)**

`GET /materia/vetos/{ano}`, `/vetos/antesrcn`, `/vetos/aposrcn`, `/vetos/encerrados`.
Mais o resultado das votações de veto em `/plenario/resultado/veto/{codigo}`,
`/veto/materia/{codigo}`, `/veto/dispositivo/{codigo}`.

**Comissões e composição (30 endpoints)**

`/comissao/lista/colegiados`, `/comissao/{codigo}`, `/comissao/agenda/{dataInicio}/{dataFim}`,
`/comissao/reuniao/{codigo}`, `/comissao/reuniao/notas/{codigo}` (notas taquigráficas),
`/comissao/cpi/{comissao}/requerimentos` (requerimentos de CPI),
`/composicao/comissao/{codigo}`, `/composicao/lideranca`, `/composicao/mesaSF`,
`/composicao/mesaCN`, `/composicao/bloco/{codigo}`, `/composicao/lista/blocos`,
`/composicao/lista/partidos`.

**Orçamento e emendas (3 endpoints)**

`GET /orcamento/lista` (lotes de emendas ao orçamento), `/orcamento/oficios`,
`/orcamento/oficios/{numeroSedol}` (ofícios de apoio a emendas). Isso liga parlamentar a
emenda orçamentária na origem.

**Legislação (10 endpoints)**

`/legislacao/lista` (pesquisa de normas federais), `/legislacao/{codigo}`, `/legislacao/urn`,
`/legislacao/{tipo}/{numdata}/{anoseq}`, mais tabelas de domínio.

**Taquigrafia (4 endpoints)**

`/taquigrafia/notas/sessao/{id}`, `/notas/reuniao/{id}`, `/videos/sessao/{id}`,
`/videos/reuniao/{id}`. Dá o texto integral do que foi dito em plenário e comissão.

**Discurso (2 endpoints)**

`/discurso/texto-integral/{codigo}`, `/discurso/texto-binario/{codigo}`.

### 1.5 Senado, API de Dados Abertos Administrativos: OK

Esta API não estava na primeira versão deste catálogo. Ela existe, está documentada e
resolve a lacuna de despesas do Senado que eu havia reportado.

- Base: `https://adm.senado.gov.br/adm-dadosabertos/api/v1/`
- Spec OpenAPI: `https://adm.senado.gov.br/adm-dadosabertos/v3/api-docs`
- Sem autenticação. **103 operações.** Quase toda operação tem variante `/csv`.
- Envelope de resposta: `{statusCode, msg, data}`.

**Senadores: custo, benefícios e pessoal (14 endpoints)**

| Endpoint | Entrega |
|---|---|
| `GET /senadores/{codigoParlamentar}/recursos-utilizados` | **O custo total do senador, consolidado.** Cota por categoria de despesa, gastos não inclusos na cota (diárias, correios, passagens, impulsionamento em mídia social), benefícios usados e quantitativo de pessoal por local |
| `GET /senadores/despesas_ceaps/{ano}` | **CEAPS por API REST.** Verificado: 6,7 MB em JSON para 2026. Traz `codSenador`, `nomeSenador`, `tipoDespesa`, `cpfCnpj` e `fornecedor`, `documento`, `data`, `valorReembolsado` |
| `GET /senadores/despesas_ceaps/{ano}/csv` | O mesmo em CSV |
| `GET /senadores/auxilio-moradia-imoveis-funcionais` | Por senador: usa auxílio-moradia (S/N) e usa imóvel funcional (S/N) |
| `GET /senadores/escritorios-apoio` | Escritórios de apoio parlamentar nos estados |
| `GET /senadores/aposentados` | Ex-senadores aposentados |
| `GET /senadores/aposentados-ipc` e `/aposentados-pssc` | Aposentados por regime |
| `GET /senadores/pensionistas-ipc` | Pensionistas de ex-senadores |
| `GET /senadores/quantitativos/senadores` | Quantitativos e distribuição por grupo na folha |
| `GET /senadores` e `/senadores/{codigoParlamentar}` | Senadores em exercício, pelo mesmo `CodigoParlamentar` da API legislativa |

**Correção importante sobre a chave**: o CEAPS via API traz `codSenador`, que casa
diretamente com `CodigoParlamentar` da API legislativa. Não é preciso casar por nome, como
eu havia dito. O CSV antigo do portal de transparência é que identificava por nome.

Exemplo real de retorno de `/recursos-utilizados`, ano 2026, um senador:

```json
{"cotas":{"despesas":[
   {"recurso":"Contratação de serviços de apoio ao parlamentar","valor":98364.54},
   {"recurso":"Locomoção, hospedagem, alimentação e combustíveis","valor":56679.96},
   {"recurso":"Divulgação da atividade parlamentar","valor":53200},
   {"recurso":"Aluguel de imóveis para escritório político","valor":27773.66}],
  "totalValor":240512.16},
 "gastosNaoInclusos":{"despesas":[
   {"recurso":"Aquisição de passagens aéreas (ATC 2/2023)","valor":68473.76},
   {"recurso":"Correios","valor":40941.41},
   {"recurso":"Viagens Oficiais - Diárias","valor":12107.26}],
  "totalValor":128662.68},
 "beneficios":[{"beneficio":"Auxílio-Moradia","utilizacao":"Não utilizou"},
               {"beneficio":"Imóvel Funcional","utilizacao":"Utilizou"}],
 "pessoal":[{"local":"Gabinete","quantidade":17},
            {"local":"Escritório(s) de Apoio","quantidade":20}]}
```

**Servidores (36 endpoints)**

`/servidores`, `/servidores/servidores/{ativos,efetivos,comissionados,inativos}`,
`/servidores/aposentados-comissionados`, cada um com variante `/csv`. Traz nome, cargo,
função, tipo de vínculo, data de admissão, afastamento, jornada e hierarquia organizacional
completa. **Não traz valor de remuneração individual.**

**Contratações do Senado (34 endpoints)**

`/contratacoes/contratos`, `/licitacoes`, `/contratacoes-diretas`, `/atas_registro_preco`,
`/empresas`, `/notas_empenho`, `/terceirizados`, `/menores_aprendizes`, mais os aninhados
`/{tipoContratacao}/{id}/{itens,pagamentos,garantias}` e
`/{id}/pagamentos/{id}/documentos_fiscais`.

**Supridos, suprimento de fundos (10 endpoints)**

`/supridos/{ano}`, `/supridos/atosConcessao/{ano}`, `/empenhos/{ano}`,
`/movimentacoes/{ano}`, `/transacoes/{ano}`. É o cartão corporativo do Senado, transação a
transação.

**Gestão (5 endpoints)**

`/gestao/diretores-e-coordenadores`, `/gestao/quadro-cargos-efetivos`,
`/gestao/quadro-funcoes-comissionadas`.

Também verificado OK, em CSV:
`www12.senado.leg.br/transparencia/sen/asqualog/passagens-senadores/csv` (78 KB).

### 1.5.1 O que não existe: remuneração individual de parlamentar

Nem a Câmara nem o Senado publicam, em API, o subsídio pago a cada parlamentar.

Na Câmara, verificado: não existe API administrativa equivalente à do Senado. O arquivo
`funcionarios/csv/funcionarios.csv` (3,5 MB) traz ponto, nome, cargo, lotação, função, ato e
data de nomeação, com `uriLotacao` apontando para o gabinete. Isso permite contar o pessoal
de cada deputado e ver quem ele nomeou, mas **não traz valor de remuneração**.

O subsídio de deputado e senador e o teto da cota por UF vêm de atos normativos, não de API:
Ato da Mesa da Câmara (CEAP, valor por UF, corrigido periodicamente), Ato da Comissão
Diretora do Senado (CEAPS) e a lei que fixa o subsídio.

**Aviso prático**: fontes secundárias divergem muito nesses números. Numa mesma busca,
para a cota da Câmara em 2026, uma fonte deu a faixa de R$ 41.612,55 a R$ 58.474,70 e outra
deu R$ 30.788,66 a R$ 45.612,53. Não use blog nem agregador como fonte desses valores. O
portal precisa de uma tabela de parâmetros curada à mão, cada linha citando o ato
normativo e a vigência, revisada quando os atos mudam.

### 1.6 Congresso Nacional

Vetos, sessões conjuntas e medidas provisórias saem pela API do Senado (os endpoints
`/materia/vetos/*` e `/plenario/*/cn/*` acima). O portal
`congressonacional.leg.br/materias/vetos` responde 200 mas é tela, não API.

---

## 2. Poder Executivo

### 2.1 Portal da Transparência (CGU): CHAVE

- Base: `https://api.portaldatransparencia.gov.br/api-de-dados/`
- Spec OpenAPI: `https://api.portaldatransparencia.gov.br/v3/api-docs`
- Autenticação: header **`chave-api-dados`**, não `Authorization`.
- Cadastro gratuito em `portaldatransparencia.gov.br/api-de-dados/cadastrar-email`.
  A chave chega por e-mail.
- Quase todo endpoint exige o parâmetro `pagina` (começa em 1).
- **Armadilha de infraestrutura, confirmada no teste**: a API fica atrás de WAF que bloqueia
  o User-Agent padrão do `curl`. A mesma requisição falhou com 403 usando o UA padrão e
  respondeu 200 com um User-Agent próprio e descritivo:

  ```bash
  curl -A "meu-portal/1.0 (contato@exemplo.org)" -H "chave-api-dados: SUA_CHAVE" "https://api.portaldatransparencia.gov.br/api-de-dados/peps?pagina=1"
  ```

  Defina um User-Agent que identifique honestamente o seu portal em todo cliente HTTP do
  projeto. Isso vale também para outras APIs federais, e é boa prática independente do WAF.
- Existe limite de requisições por minuto, com janela mais generosa de madrugada. O valor
  exato está na documentação do portal; não consegui confirmá-lo ao vivo sem chave. Projete
  com fila e respeito a `429`.

São 109 endpoints em 14 grupos. Os que importam para investigar uma pessoa:

**Servidores e PEP (6 endpoints), o grupo mais valioso**

| Endpoint | Entrega |
|---|---|
| `GET /api-de-dados/peps` | **Pessoas Expostas Politicamente**. Lista oficial da CGU, por CPF ou nome, com função e período. É a base para saber se alguém é ou foi PEP |
| `GET /api-de-dados/servidores` | Servidores do Executivo federal, filtro por CPF, nome, função, órgão de lotação, período de exercício |
| `GET /api-de-dados/servidores/{id}` | Ficha do servidor |
| `GET /api-de-dados/servidores/remuneracao` | **Remuneração por CPF**, mês a mês |
| `GET /api-de-dados/servidores/funcoes-e-cargos` | Tabela de funções e cargos de confiança |
| `GET /api-de-dados/servidores/por-orgao` | Agregado por órgão |

**Sanções (10 endpoints), o núcleo de "ficha suja" administrativa**

| Endpoint | Entrega |
|---|---|
| `GET /api-de-dados/ceis` + `/ceis/{id}` | **CEIS**: empresas e pessoas inidôneas ou suspensas. Filtro por CPF ou CNPJ |
| `GET /api-de-dados/cnep` + `/cnep/{id}` | **CNEP**: empresas punidas pela Lei Anticorrupção |
| `GET /api-de-dados/cepim` + `/cepim/{id}` | **CEPIM**: entidades sem fins lucrativos impedidas |
| `GET /api-de-dados/ceaf` + `/ceaf/{id}` | **CEAF**: expulsões da administração federal, por CPF e órgão de lotação |
| `GET /api-de-dados/acordos-leniencia` + `/{id}` | Acordos de leniência |

**Emendas parlamentares (2 endpoints)**

`GET /api-de-dados/emendas` e `/emendas/documentos/{codigo}`. Liga parlamentar autor,
valor empenhado, valor pago, função e beneficiário.

**Viagens a serviço (3 endpoints)**

`GET /api-de-dados/viagens`, **`/viagens-por-cpf`**, `/viagens/{id}`. Diárias e passagens
por pessoa.

**Cartão de pagamento (1 endpoint)**

`GET /api-de-dados/cartoes`. Gasto de CPGF e cartão corporativo.

**Imóveis funcionais (3 endpoints)**

`GET /api-de-dados/imoveis`, **`/permissionarios`** (quem ocupa), `/situacao-imovel`.

**Contratos (9 endpoints)**

`GET /api-de-dados/contratos`, **`/contratos/cpf-cnpj`**, `/contratos/id`, `/numero`,
`/processo`, `/itens-contratados`, `/termo-aditivo`, `/apostilamento`,
`/documentos-relacionados`.

**Licitações (10 endpoints)**

`GET /api-de-dados/licitacoes`, `/licitacoes/{id}`, `/participantes`, `/itens-licitados`,
`/empenhos`, `/contratos-relacionados-licitacao`, `/por-processo`,
`/por-ug-modalidade-numero`, `/modalidades`, `/ugs`.

**Convênios (6 endpoints)**

`GET /api-de-dados/convenios`, `/convenios/id`, `/numero`, `/numero-original`,
`/numero-processo`, `/tipo-instrumento`.

**Despesas públicas (16 endpoints)**

`GET /api-de-dados/despesas/documentos`, **`/documentos-por-favorecido`**,
`/favorecidos-finais-por-documento`, `/recursos-recebidos`, `/itens-de-empenho`,
`/por-orgao`, `/por-funcional-programatica`, `/plano-orcamentario`, mais os
`/despesas/funcional-programatica/*`.

**Pessoas (2 endpoints)**

`GET /api-de-dados/pessoa-fisica` e `/pessoa-juridica`. Resolve CPF e CNPJ dentro do
universo do portal.

**Notas fiscais (2 endpoints)**

`GET /api-de-dados/notas-fiscais` e `/notas-fiscais-por-chave`.

**Renúncias fiscais (3), Benefícios sociais (29), Coronavírus (2), Órgãos (2)**

Benefícios cobrem Bolsa Família, Novo Bolsa Família, Auxílio Brasil, Auxílio Emergencial,
BPC, Garantia-Safra, Seguro Defeso e PETI, com busca por CPF ou NIS e por município. Para
investigar político, servem como medida de política pública no território dele, não como
dado pessoal. `GET /api-de-dados/orgaos-siafi` e `/orgaos-siape` são as tabelas de órgãos.

### 2.2 Compras.gov.br: OK

- Base: `https://dadosabertos.compras.gov.br/`
- Spec OpenAPI 3.1: `https://dadosabertos.compras.gov.br/v3/api-docs`
- Sem chave para a maioria dos módulos. Há `POST /autenticacao/login` para os restritos.

Módulos: `modulo-contratacoes` (Lei 14.133), `modulo-contratos`, `modulo-arp` (atas de
registro de preço, inclusive adesões e empenhos por item), `modulo-fornecedor`,
`modulo-legado` (licitações, pregões e compras sem licitação do ComprasNet antigo),
`modulo-pesquisa-preco`, `modulo-pgc`, `modulo-material`, `modulo-servico`, `modulo-ocds`
(padrão Open Contracting Data Standard), `modulo-indicadores`, `alice`.

`modulo-fornecedor/1_consultarFornecedor` é o que liga CNPJ a histórico de fornecimento ao
governo federal.

### 2.3 PNCP, Portal Nacional de Contratações Públicas: OK

- Base: `https://pncp.gov.br/api/consulta/`
- Spec: `https://pncp.gov.br/api/consulta/v3/api-docs`
- Sem autenticação.

12 endpoints: `/v1/contratacoes/publicacao`, `/contratacoes/atualizacao`,
`/contratacoes/proposta`, `/v1/contratos`, `/contratos/atualizacao`, `/v1/atas`,
`/atas/atualizacao`, `/v1/pca/` (plano de contratações anual), `/pca/atualizacao`,
`/pca/usuario`, `/v1/instrumentoscobranca/inclusao`,
`/v1/orgaos/{cnpj}/compras/{ano}/{sequencial}`.

Diferencial sobre o Portal da Transparência: o PNCP cobre **todos os entes federativos**,
não só a União. Serve para rastrear o político que passou por prefeitura ou governo
estadual.

### 2.4 Transferegov.br: OK

- Portal de APIs: `https://api-publica.transferegov.gestao.gov.br/`
- Tecnologia PostgREST, então aceita filtros, seleção de colunas e ordenação por query
  string.
- Swagger por módulo, por exemplo `/ted/docs`.
- Cerca de 74 tabelas no total entre os módulos.

Cinco módulos:

| Módulo | Entrega |
|---|---|
| **Transferências Especiais** | **Emendas parlamentares individuais** do tipo transferência especial, com filtro por parlamentar, ano, localidade e situação, mais pagamentos e execução |
| **Gestão de Parcerias** | Ciclo completo de parcerias: programas, propostas, instrumentos, execução financeira |
| **Transferências Discricionárias e Legais** | Convênios e contratos de repasse, ciclo de vida completo. Também há download em CSV |
| **Transferências Fundo a Fundo** | Repasses diretos a fundos estaduais e municipais, por plano de ação e período |
| **TED** | Termos de Execução Descentralizada entre órgãos federais |

O módulo de Transferências Especiais é a melhor fonte para ligar "este parlamentar
direcionou dinheiro para este município".

### 2.5 Tesouro Nacional, apidatalake: OK

- Base: `https://apidatalake.tesouro.gov.br/ords/`
- Verificado: `/ords/siconfi/tt/rreo` respondeu 200.
- Sem autenticação. Oracle ORDS, paginação por `offset` e `limit`.

Entrega SICONFI (contas de estados e municípios), RREO, RGF, DCA, Matriz de Saldos
Contábeis e dívida pública. Relevante para avaliar a gestão fiscal de quem foi prefeito ou
governador.

### 2.6 SIOP, orçamento federal: LOTE

`siop.planejamento.gov.br` redireciona. O SIOP publica dados abertos de orçamento e
emendas, mas em download e painel, não em API REST estável. Para emendas, prefira o
Portal da Transparência (`/api-de-dados/emendas`) e o Transferegov. O Senado ainda mantém
o Siga Brasil em `www12.senado.leg.br/orcamento/sigabrasil`, que responde 200 mas é painel.

### 2.7 e-Agendas (CGU), agenda de autoridades: CHAVE

- Base: `https://eagendas.cgu.gov.br/api/v2`
- Ambiente de treinamento: `https://eagendastreinamento.cgu.gov.br/api/v2`
- Swagger: `/api/docs`
- Autenticação: **Bearer token**, gerado depois de login, em "Meus tokens". O token aparece
  uma vez só.
- Documentação: `github.com/cgugovbr/eagendas-publico/tree/main/api-consulta`

Entrega os compromissos oficiais de autoridades do Executivo federal: com quem a autoridade
se reuniu, quando, com que objetivo e quem participou. É a fonte para mapear contato entre
autoridade e setor privado, ou seja, lobby registrado.

### 2.8 Diário Oficial da União: LOTE / INSTÁVEL

- INLABS: `https://inlabs.in.gov.br/` (estava em manutenção programada na verificação).
  Entrega o DOU completo em XML diário, por seção. Exige cadastro gratuito.
- `www.in.gov.br/consulta/-/buscar/dou` responde, mas é busca em tela, com API interna não
  documentada.

Valor para o portal: nomeação, exoneração, designação e portaria. É como se rastreia quem
o político nomeou e para onde, ou seja, a rede de cargos.

### 2.9 SIORG, estrutura organizacional: SOAP

`https://api.siorg.gov.br/` redireciona para
`https://api.siorg.gov.br/ConsultarEstruturaWSImpl?wsdl`. É webservice SOAP, não REST.
Entrega a estrutura de órgãos do Executivo federal e os cargos comissionados. Use para
resolver códigos de órgão e mapear hierarquia.

### 2.10 dados.gov.br, catálogo central: CHAVE

- CKAN clássico: `https://dados.gov.br/api/3/action/*`
- API nova: `https://dados.gov.br/api/publico/*` retornou 401, exige chave.
- Repositório de arquivos: `https://repositorio.dados.gov.br/` responde OK.

É catálogo de metadados, não fonte primária. Serve para descobrir conjuntos que você não
conhece, inclusive os três do TCU.

### 2.11 Receita Federal, CNPJ e quadro societário: LOTE

Não existe API oficial da Receita para CNPJ. O que existe é o dump de dados abertos do CNPJ,
publicado periodicamente, com três arquivos centrais: empresas, estabelecimentos e **sócios
(QSA)**. Os caminhos de download mudam de endereço com frequência; resolva pelo
dados.gov.br em vez de fixar a URL.

Alternativas de API sobre o mesmo dado, **não oficiais**: Minha Receita
(`minhareceita.org`, código aberto, auto-hospedável) e BrasilAPI. Para um portal sério,
hospede o dump você mesmo.

Este é o elo que transforma o portal: do CPF do político para os CNPJs em que ele é ou foi
sócio, e daí para contratos, licitações, CEIS e CNEP dessas empresas.

---

## 3. Controle externo e Judiciário

### 3.1 TCU: OK, e é aqui que mora o "ficha limpa"

Webservices verificados em `sites.tcu.gov.br/dados-abertos/webservices-tcu/`.

**As quatro listas de condenação (POST, filtro no corpo)**

| Endpoint | Entrega |
|---|---|
| `POST https://certidoes.apps.tcu.gov.br/api/publico/responsaveis-inabilitados` | Responsáveis inabilitados para função pública |
| `POST https://certidoes.apps.tcu.gov.br/api/publico/responsaveis-inidoneos` | Licitantes declarados inidôneos |
| `POST https://certidoes.apps.tcu.gov.br/api/publico/responsaveis-contas-irregulares` | **CADIRREG**: contas julgadas irregulares |
| `POST https://certidoes.apps.tcu.gov.br/api/publico/responsaveis-fins-eleitorais` | **Contas irregulares com implicação eleitoral**. É a lista que o TCU envia à Justiça Eleitoral, base da inelegibilidade do art. 1º, I, "g" da Lei da Ficha Limpa |

Filtros no corpo: `parteNome`, `cpf`, `cnpj`, `uf`, `municipio`. Retornam processo, nome,
registro, município e UF, acórdão, data do acórdão, **data de trânsito em julgado**, data
final da sanção ou data final para fins eleitorais, e links das deliberações.

Verificação ao vivo: `GET https://contas.tcu.gov.br/ords/condenacao/consulta/inabilitados`
e `/inidoneos` responderam 200 com JSON paginado. Amostra de campos retornados:

```json
{"nome":"...","cpf_cnpj":"...","processo":"011.773/2022-7",
 "deliberacao":"AC-002180/2023-PL","data_transito_julgado":"2025-02-01T03:00:00Z",
 "data_final":"2028-02-01T03:00:00Z","data_acordao":"2023-10-25T17:30:00Z",
 "uf":"DF","municipio":null}
```

Note que o TCU traz **CPF completo**, diferente de várias bases que mascaram. Isso o torna
o ponto de ancoragem de identidade mais confiável do lado do controle.

**Demais webservices do TCU**

| Endpoint | Método | Entrega |
|---|---|---|
| `https://dados-abertos.apps.tcu.gov.br/api/acordao/recupera-acordaos?{inicio}&{quantidade}` | GET | Acórdãos com relator, colegiado, data de sessão, sumário e links |
| `https://dados-abertos.apps.tcu.gov.br/api/atonormativo/recupera-atos-normativos` | GET | Atos normativos do TCU |
| `http://dados-abertos.apps.tcu.gov.br/api/pautassessao` | GET | Pautas das sessões |
| `https://certidoes-apf.apps.tcu.gov.br/api/rest/publico/certidoes/{cnpj}?seEmitirPDF=` | GET | **Consulta consolidada por CNPJ**, agrega certidões de vários emissores |
| `https://certidoes-apf.apps.tcu.gov.br/api/rest/publico/tipos-certidoes` | GET | Tipos de certidão disponíveis |
| `https://divida.apps.tcu.gov.br/api/publico/calculadora/calcular-saldos-debito` | POST | Calculadora de débito com Selic e juros |
| `https://contas.tcu.gov.br/ords/api/publica/scn/pedidos_congresso` | GET | **Solicitações do Congresso Nacional ao TCU**, com autor parlamentar e processo |
| `https://contas.tcu.gov.br/ords/api/publica/scn/pedidos_congresso/{processo}` | GET | Uma solicitação específica |
| `https://portal.tcu.gov.br/lumis/api/rest/licitacoestcu/lumgetdata/list.xml` | GET | Licitações do próprio TCU |
| `https://contas.tcu.gov.br/contrata2RS/api/publico/termos-contratuais` | GET | Contratos e aditivos do próprio TCU |

Aviso do próprio TCU: alguns serviços podem ficar indisponíveis entre 20h e 21h.

### 3.2 CNJ, API Pública do DataJud: CHAVE, e com limitação séria

- Base: `https://api-publica.datajud.cnj.jus.br/{alias}/_search`
- É uma API **Elasticsearch**: você manda query DSL no corpo do POST.
- Autenticação por chave pública, publicada na própria wiki, em
  `datajud-wiki.cnj.jus.br/api-publica/acesso`. Header: `Authorization: APIKey <chave>`.
  O CNJ pode trocar a chave a qualquer momento, então leia a wiki em tempo de execução ao
  invés de fixar o valor.
- Verificado: autenticação funcionando. O cluster recusou consultas com
  `es_rejected_execution_exception` (fila cheia), ou seja, está sobrecarregado. Trate isso
  como condição normal: faça backoff exponencial e retry.

**65 tribunais disponíveis**, no padrão `api_publica_<sigla>`:

- Superiores: `stj`, `stm`, `tst`, `tse`
- Federal: `trf1` a `trf6`
- Estadual: `tjac`, `tjal`, `tjam`, `tjap`, `tjba`, `tjce`, `tjdft`, `tjes`, `tjgo`, `tjma`,
  `tjmg`, `tjms`, `tjmt`, `tjpa`, `tjpb`, `tjpe`, `tjpi`, `tjpr`, `tjrj`, `tjrn`, `tjro`,
  `tjrr`, `tjrs`, `tjsc`, `tjse`, `tjsp`, `tjto`
- Trabalho: `trt1` a `trt24`
- Eleitoral: `tre`
- Militar estadual: `tjmmg`, `tjmrs`, `tjmsp`

**O STF não está no DataJud.**

**Limitação decisiva**: o DataJud entrega **metadados de processo**, não as partes. Vêm
número do processo, classe, assuntos, órgão julgador, grau, tribunal, data de ajuizamento,
sistema, nível de sigilo e a lista de movimentos com código, nome e data. **Não vem o nome
de quem é réu ou autor.** Portanto o DataJud **não serve** para responder "quais processos
este político tem". Serve para, tendo o número do processo por outra via, acompanhar o
andamento dele.

### 3.3 CNJ, improbidade administrativa e inelegibilidade (CNIA): SEM API

`https://www.cnj.jus.br/improbidade_adm/consultar_requerido.php` responde 200 mas é
formulário. É o Cadastro Nacional de Condenações Cíveis por Ato de Improbidade
Administrativa e Inelegibilidade, e é a fonte mais direta de inelegibilidade por
improbidade. Não há API documentada. Exige raspagem, com os cuidados que isso implica, ou
pedido via Lei de Acesso à Informação.

### 3.4 STF: SEM API

Verificado: `portal.stf.jus.br/dadosabertos/` responde 200 na raiz mas as páginas internas
dão 404, e `transparencia.stf.jus.br` retornou 403 para cliente automatizado. O que existe:

- Páginas de estatística em `portal.stf.jus.br/textos/verTexto.asp?servico=estatistica`,
  com acervo, decisões, pauta do Plenário, movimento processual e séries por classe (ADI,
  ADO, ADC, ADPF, HC). A última atualização indicada na página é de 2018.
- O painel Corte Aberta, em Qlik, com API interna não documentada.
- Consulta processual por parte e por advogado, em tela.

Para um portal, a saída prática é o painel Corte Aberta via extração própria, ou pedido
LAI. Não conte com API estável do STF.

### 3.5 Ministério Público: parcial

CNMP e MPF publicam dados abertos de atuação e de transparência administrativa, mas não há
API pública consolidada que ligue pessoa física a inquérito ou ação de improbidade. Essa é
uma lacuna real.

---

## 4. Justiça Eleitoral

### 4.1 TSE, Portal de Dados Abertos: OK

- API CKAN: `https://dadosabertos.tse.jus.br/api/3/action/*`
- Sem autenticação. Verificado: **190 conjuntos de dados**, em 12 grupos.

| Grupo | Conjuntos | Entrega |
|---|---|---|
| `resultados` | 67 | Votação por seção, município, zona e UF, por candidato e por partido |
| `candidatos` | 36 | **Candidaturas de 1933 a 2026** |
| `eleitorado` | 20 | Perfil do eleitorado |
| `prestacao-de-contas-eleitorais` | 13 | Receitas e despesas de campanha, com doadores e fornecedores |
| `prestacao-de-contas-partidarias` | 13 | Contas anuais dos partidos |
| `pesquisas-eleitorais` | 8 | Pesquisas registradas |
| `denuncias-eleitorais` | 7 | Denúncias |
| `processual` | 5 | Dados processuais eleitorais |
| `dados-de-apoio` | 3 | Tabelas de domínio |
| `partidos` | 1 | Partidos |
| `comparecimento-e-abstencao` | | Comparecimento e abstenção |
| `mesarios` | | Mesários |

O dataset `candidatos-2026`, verificado, contém:

| Recurso | Entrega |
|---|---|
| Candidatos | Cadastro completo, com, **nos anos em que o TSE os publica**, o CPF do candidato e a situação da candidatura. Medido em 04/11/2026: `DS_SITUACAO_CANDIDATURA` é `#NE` em **100% das linhas de 2026**, ou seja o campo que detecta candidatura indeferida não vem preenchido na eleição geral mais recente. Medido em 04/11/2026: 2026 traz CPF (3 ausentes em 21.017); **2024 suprime o CPF em 100% das 463.914 linhas**, com `-4` no lugar |
| Candidatos, informações complementares | Dados adicionais |
| **Bens de candidatos** | Declaração de bens item a item. Comparando anos, dá evolução patrimonial |
| Coligações | Alianças |
| Vagas | Vagas em disputa |
| **Motivo da cassação** | Cassações, por candidato |
| Redes sociais de candidatos | Perfis declarados |
| **Histórico de candidaturas** | Todas as candidaturas da pessoa ao longo do tempo |
| Fotos de candidatos | Por UF, em JPEG |

Padrão de URL dos arquivos:
`https://cdn.tse.jus.br/estatistica/sead/odsele/{conjunto}/{conjunto}_{ano}.zip`

Por exemplo: `consulta_cand/consulta_cand_2026.zip`, `bem_candidato/bem_candidato_2026.zip`,
`motivo_cassacao/motivo_cassacao_2026.zip`,
`historico_candidatura/historico_candidatura_2026.zip`.

Arquivos em CSV, encoding Latin-1, separador ponto e vírgula.

**Duas armadilhas medidas, que custam erro de contagem e de identidade:**

1. O zip contém um arquivo `consulta_cand_{ano}_BRASIL.csv` que **repete todas as UFs**. Somar
   todos os `.csv` do zip conta cada candidatura duas vezes. Em 2026: 28 arquivos por UF com
   21.017 linhas, mais o BRASIL com as mesmas 21.017.
2. As sentinelas reais são `-4` (CPF suprimido) e `#NE` (campo não existente na eleição), sem
   o `#` final que a documentação sugere.

### 4.2 DivulgaCandContas: API não documentada

- Base observada: `https://divulgacandcontas.tse.jus.br/divulga/rest/v1/`
- Verificado: retornou **403** para cliente automatizado. Funciona pelo navegador, com os
  headers que o próprio site envia.
- É a API REST que alimenta o site de consulta. **Não é documentada pelo TSE**, e o próprio
  TSE não forneceu documentação quando pedida por terceiros.

Entrega, em tempo quase real durante o período eleitoral: candidato, bens, prestação de
contas parcial e final atualizada por hora, certidões criminais e proposta de governo.

Para um portal em produção, use o Portal de Dados Abertos como fonte de verdade e trate o
DivulgaCandContas como enriquecimento opcional, ciente de que pode mudar sem aviso.

### 4.3 Filiação partidária: SEM API

A consulta de filiados do TSE é por tela. Não há API pública. Para histórico de filiação,
as melhores fontes programáticas são `/senador/{codigo}/filiacoes` no Senado,
`/deputados/{id}/historico` na Câmara, e o campo de partido em cada candidatura do TSE.

---

## 5. Bases de apoio

### 5.1 IBGE: OK

`https://servicodados.ibge.gov.br/api/v1/localidades/*`. Sem chave. Municípios, estados,
mesorregiões, malhas geográficas e agregados estatísticos. Indispensável para normalizar
código de município entre bases que usam códigos diferentes (TSE, IBGE e SIAFI divergem).

### 5.2 LexML: OK

`https://www.lexml.gov.br/busca/SRU?operation=searchRetrieve&query=...`. Protocolo SRU.
Entrega legislação federal com URN padronizada, o que permite ligar proposição aprovada a
norma publicada.

### 5.3 Banco Central: OK

`dadosabertos.bcb.gov.br`. Indicadores e séries temporais. Útil para deflacionar valores
quando você compara gasto ao longo de anos.

---

## 6. Mapa: pergunta de investigação para fonte

| O que você quer saber | Fonte | Status |
|---|---|---|
| Quem ele é, nome civil, nascimento, naturalidade | Câmara `/deputados/{id}`, Senado `/senador/{codigo}`, TSE `consulta_cand` | OK |
| Toda eleição que disputou, desde 1933 | TSE `historico_candidatura` e `candidatos-{ano}` | OK |
| Se a candidatura foi deferida, indeferida ou inelegível | TSE `consulta_cand`, campo de situação | OK |
| Se foi cassado | TSE `motivo_cassacao` | OK |
| Partidos por que passou | Senado `/filiacoes`, Câmara `/historico`, TSE por ano | OK |
| Outros cargos eletivos na carreira | Câmara `/deputados/{id}/mandatosExternos` | OK |
| **Como votou em cada projeto** | Câmara `/votacoes/{id}/votos` ou `votacoesVotos-{ano}.csv`; Senado `/votacao` | OK |
| Se votou contra a própria liderança | Câmara `/votacoes/{id}/orientacoes`; Senado `/plenario/votacao/orientacaoBancada/{data}` | OK |
| **Se faltou, e em que dia** | Câmara `eventosPresencaDeputados-{ano}.csv`; Senado `/senador/{codigo}/licencas` e `/plenario/resultado/{data}` | **Parcial.** O arquivo da Câmara traz só presentes, então "presente em N sessões" sai direto e o percentual de falta exige exercício real, que vem de `/deputados/{id}/historico`. A licença do Senado é utilizável (medido: 5 senadores, 90 licenças, 84 de atividade parlamentar, todas com `DataFim`), mas o Senado não tem fonte de presença evento a evento |
| O que propôs | Câmara `/proposicoes/{id}/autores`; Senado `/processo` e `/autor/lista/atual` | OK |
| O que relatou | Senado `/processo/relatoria`, `/materia/distribuicao/relatoria/{sigla}` | OK |
| Em que comissões está e com que cargo | Câmara `/deputados/{id}/orgaos`; Senado `/senador/{codigo}/comissoes` e `/cargos` | OK |
| Frentes e grupos de que participa | Câmara `/deputados/{id}/frentes`, `/grupos/{id}/membros` | OK |
| O que disse em plenário, na íntegra | Câmara `/deputados/{id}/discursos`; Senado `/taquigrafia/notas/sessao/{id}` e `/discurso/texto-integral/{codigo}` | OK |
| **Quanto gastou de verba parlamentar, com quem** | Câmara `/deputados/{id}/despesas` e `Ano-{ano}.csv.zip`; Senado CEAPS em CSV | OK / LOTE |
| Quanto gastou em passagens | Senado `passagens-senadores/csv`; Transparência `/viagens-por-cpf` | OK / CHAVE |
| **Para onde mandou emenda parlamentar** | Transparência `/api-de-dados/emendas`; Transferegov módulo Transferências Especiais; Senado `/orcamento/*` | CHAVE / OK |
| Quanto declarou de patrimônio, e a evolução | TSE `bem_candidato` de cada ano | OK |
| Quem financiou a campanha | TSE `prestacao-de-contas-eleitorais` | OK |
| **Se é ou foi Pessoa Exposta Politicamente** | Transparência `/api-de-dados/peps` | CHAVE |
| Se teve cargo no Executivo, e quanto recebeu | Transparência `/servidores`, `/servidores/remuneracao` | CHAVE |
| Se foi expulso da administração federal | Transparência `/api-de-dados/ceaf` | CHAVE |
| **Se o TCU julgou as contas dele irregulares** | TCU `responsaveis-contas-irregulares` e `responsaveis-fins-eleitorais` | OK |
| **Se está inabilitado ou inidôneo** | TCU `responsaveis-inabilitados` e `responsaveis-inidoneos` | OK |
| Se foi condenado por improbidade | CNJ CNIA | SEM API |
| Que empresas ele tem ou teve | Dump CNPJ da Receita, tabela de sócios | LOTE |
| Se as empresas dele foram punidas | Transparência `/ceis`, `/cnep`, `/cepim`; TCU `certidoes-apf/{cnpj}` | CHAVE / OK |
| Se as empresas dele têm contrato público | Transparência `/contratos/cpf-cnpj`; Compras `modulo-fornecedor`; PNCP | CHAVE / OK |
| Com quem a autoridade se reuniu | e-Agendas CGU | CHAVE |
| Quem ele nomeou para cargo | DOU via INLABS | LOTE |
| Andamento de um processo, sabendo o número | CNJ DataJud | CHAVE |
| **Quais processos ele tem** | não existe fonte federal em API | lacuna |
| Como foi a gestão fiscal dele como prefeito ou governador | Tesouro SICONFI via apidatalake | OK |
| Contratações quando era prefeito ou governador | PNCP | OK |

---

## 7. O que não existe em API

Esta é a parte que define o projeto. Dizer o que falta é mais útil que repetir o que há.

1. **Não existe API de "ficha limpa"**. Nenhum órgão federal publica um veredito. A
   inelegibilidade da Lei Complementar 64/1990, com as mudanças da LC 135/2010, tem
   múltiplas hipóteses, e cada uma mora em um lugar: condenação criminal transitada em
   julgado (Judiciário, sem API por pessoa), improbidade (CNJ CNIA, sem API), contas
   rejeitadas (TCU, tem API), rejeição de candidatura (TSE, tem dado), cassação de mandato
   (TSE, tem dado), abuso de poder econômico (processo eleitoral, parcial). O portal precisa
   **compor** o indicador. Não existe fonte única.

2. **Não existe busca de processo judicial por nome de pessoa em API federal**. O DataJud
   cobre 65 tribunais mas não expõe partes. Consulta nominal existe nos sites dos tribunais,
   em tela, com proteção contra automação.

3. **O STF não tem API de dados abertos funcional**, e não está no DataJud.

4. **Nem a Câmara nem o Senado expõem o CPF do parlamentar**. Detalhe verificado: o arquivo
   `deputados.csv` da Câmara **tem** a coluna `cpf`, mas ela está vazia em **todos os 7.889
   registros**, inclusive nos 648 da legislatura atual. A ficha do senador não tem campo de
   CPF. Isso cria o problema central de identidade, tratado na seção 8.

5. **Não existe API de remuneração individual de parlamentar**. Subsídio e teto de cota por
   UF vêm de atos normativos, e precisam de tabela de parâmetros curada à mão. O que existe
   em API é o gasto realizado (CEAP, CEAPS, `recursos-utilizados`), não o valor devido.
   A Câmara também não tem API administrativa equivalente à do Senado.

6. **Não há API oficial da Receita Federal para CNPJ e quadro societário**, só dump
   periódico.

7. **Não há API de filiação partidária** no TSE.

8. **Não há API consolidada do Ministério Público** ligando pessoa a inquérito.

9. **O SIOP não tem API REST estável** para orçamento e emendas.

10. **Dados municipais e estaduais** só aparecem onde o ente alimenta sistema federal (PNCP,
    SICONFI, Transferegov). Câmaras municipais e assembleias legislativas estão fora deste
    catálogo; cada uma tem sua política, e muitas não têm nada.

---

## 8. Arquitetura do portal unificado

Sim, dá para juntar. O desenho abaixo é o caminho viável, e o ponto crítico é o primeiro.

### 8.1 O problema da chave de identidade

Não existe identificador único de político entre as bases. Cada uma usa a sua:

| Base | Chave | CPF disponível? |
|---|---|---|
| Câmara | `id` numérico próprio | **Não**, coluna existe e está vazia |
| Senado | `CodigoParlamentar` | **Não** |
| TSE | `SQ_CANDIDATO` por eleição | **Sim**, `NR_CPF_CANDIDATO` |
| Portal da Transparência | CPF | Sim, às vezes mascarado |
| TCU | CPF | **Sim, completo** |
| CEAP e CEAPS | nome do parlamentar e CNPJ do fornecedor | Não |
| Receita CNPJ | CNPJ e CPF do sócio | Parcial |

Consequência: **o TSE é o pivô obrigatório**. O caminho é:

```
nome civil + data de nascimento + UF  (Câmara/Senado)
          |
          v   casamento probabilístico
   TSE consulta_cand  ->  NR_CPF_CANDIDATO
          |
          v   agora com CPF
   TCU · Transparência · PEP · CEAF · viagens · remuneração
          |
          v   CPF -> sócio em QSA
   CNPJs -> CEIS · CNEP · contratos · licitações · PNCP
```

Para o casamento de nomes, o que funciona na prática:

- Normalize: maiúsculas, sem acento, sem pontuação, colapse espaços.
- Nunca case só por nome. Use nome civil **mais** data de nascimento. A Câmara tem
  `dataNascimento` em 88,8% dos registros históricos, e o TSE tem `DT_NASCIMENTO`. Esse par
  resolve a maioria.
- Desempate por UF de nascimento, UF de eleição e partido na época.
- Guarde o resultado em uma tabela de identidade com **grau de confiança** e **revisão
  humana** para os casos ambíguos. Homônimo em política é comum, e um falso positivo aqui
  atribui crime à pessoa errada. Esta tabela é o ativo mais valioso do portal, e a parte que
  exige mais trabalho manual.

### 8.2 Camadas

**Ingestão.** Um worker por fonte, cada um com seu ritmo. As APIs com chave e limite
(Transparência) pedem fila com respeito a `429`. As instáveis (Câmara, DataJud) pedem
backoff exponencial e retry. As de lote (CEAP, TSE, CNPJ, DOU) rodam como job agendado.
Guarde a resposta bruta antes de transformar, com data de coleta, para poder reprocessar
sem rebaixar a fonte.

**Normalização.** Códigos de município divergem entre TSE, IBGE e SIAFI: adote IBGE e
mantenha tabelas de tradução. Valores monetários de anos diferentes só comparam depois de
deflacionar pelo IPCA (série do BCB). Encoding: Latin-1 no TSE e no CEAPS, UTF-8 na Câmara.

**Resolução de identidade.** A tabela da seção 8.1, como serviço próprio. Toda outra camada
consulta ela, nunca refaz o casamento.

**Modelo de dados.** Um grafo serve melhor que tabelas puras, porque a pergunta interessante
é quase sempre um caminho: pessoa, empresa, contrato, órgão. Nós: Pessoa, Empresa, Órgão,
Partido, Proposição, Votação, Contrato, Emenda, Processo, Sanção. Arestas com período de
validade, porque todo vínculo tem início e fim.

**Camada de apresentação.** A linha do tempo da pessoa é a tela central: cada evento com
data, tipo, fonte e link para o documento original.

### 8.3 Regra que não pode ser quebrada: proveniência e status

Todo fato exibido carrega, obrigatoriamente, quatro campos:

1. **Fonte**, com URL do documento original.
2. **Data da coleta.**
3. **Data do fato.**
4. **Status jurídico**, quando o fato for uma acusação ou condenação:
   em tramitação, decisão de primeira instância, decisão colegiada, **transitado em
   julgado**.

O quarto campo é o que separa um portal de transparência de uma máquina de difamação. A
inelegibilidade da Lei da Ficha Limpa, na maioria das hipóteses, exige condenação por órgão
colegiado ou trânsito em julgado. A API do TCU, por exemplo, entrega
`data_transito_julgado` justamente por isso: use o campo, não ignore. Processo em andamento
não é condenação, e exibir um como o outro expõe o projeto a responsabilização civil e erra
sobre a realidade.

Da mesma forma, não construa um score único que diga "bom" ou "ruim". Construa **indicadores
separados e auditáveis**, cada um com sua fonte: presença em votações, fidelidade à
orientação do partido, produção legislativa aprovada, gasto de cota por categoria, evolução
patrimonial declarada, pendências em cada cadastro. Deixe o leitor pesar. Um número único
esconde a metodologia e perde exatamente o que torna o portal útil, que é poder clicar e
chegar ao documento.

### 8.4 Pontos de atenção legal

Dado de agente público em função pública é público, e a Lei de Acesso à Informação e a LGPD
(art. 7º, III e art. 23) sustentam o tratamento para transparência. Três cuidados concretos:

- **CPF**: use como chave interna de cruzamento, mas não exiba completo na interface.
- **Terceiros**: os dados do político vêm acompanhados de dados de outras pessoas
  (fornecedores pessoa física, sócios, participantes de reunião). Essas pessoas não são
  agentes públicos. Minimize o que publica sobre elas.
- **Benefícios sociais por CPF**: a API permite, mas publicar isso sobre pessoa comum é
  tratamento de dado pessoal sem finalidade de transparência sobre agente público. Use só o
  agregado por município.

---

## 9. Ordem de implementação

Sequência que entrega valor desde a primeira semana, sem construir infraestrutura que
depois se joga fora:

**Fase 1, fundação.** Ingestão da Câmara (API v2 e arquivos em lote) e do Senado (API).
Mais o TSE `consulta_cand` e `historico_candidatura` de todos os anos disponíveis. Construa
a tabela de identidade. Resultado: perfil parlamentar com votos, presença, proposições e
histórico eleitoral, já ligado ao CPF.

**Fase 2, dinheiro.** CEAP da Câmara, CEAPS do Senado, TSE `bem_candidato` e prestação de
contas. Resultado: gasto de verba por fornecedor, evolução patrimonial e financiadores de
campanha.

**Fase 3, antecedentes.** Chave do Portal da Transparência e os quatro endpoints do TCU.
Resultado: PEP, CEAF, CEIS, CNEP, inabilitados, inidôneos, contas irregulares e contas com
implicação eleitoral. É aqui que o portal passa a responder a pergunta de ficha limpa, com
a ressalva de composição da seção 7.

**Fase 4, rede.** Dump CNPJ da Receita e os endpoints de contrato e licitação. Resultado:
empresas ligadas ao político e o que elas receberam do poder público.

**Fase 5, território.** Emendas via Transparência e Transferegov, mais PNCP e SICONFI.
Resultado: para onde o parlamentar direciona recurso, e como geriu o ente onde governou.

**Fase 6, o difícil.** e-Agendas, DOU via INLABS, DataJud. E a decisão sobre o que fazer
com as lacunas sem API: raspagem do CNIA e do STF, ou pedido via Lei de Acesso à
Informação. A via LAI é mais lenta mas produz dado citável e não corre risco de bloqueio.

---

## Referências de documentação oficial

- Câmara dos Deputados: `dadosabertos.camara.leg.br`
- Senado Federal: `legis.senado.leg.br/dadosabertos/docs/`
- Portal da Transparência: `api.portaldatransparencia.gov.br/swagger-ui/index.html`
- Compras.gov.br: `dadosabertos.compras.gov.br`
- PNCP: `pncp.gov.br/api/consulta/swagger-ui/index.html`
- Transferegov: `api-publica.transferegov.gestao.gov.br`
- Tesouro Nacional: `apidatalake.tesouro.gov.br/ords/`
- TCU: `sites.tcu.gov.br/dados-abertos/webservices-tcu/`
- CNJ DataJud: `datajud-wiki.cnj.jus.br/api-publica/acesso`
- TSE: `dadosabertos.tse.jus.br`
- e-Agendas: `github.com/cgugovbr/eagendas-publico/tree/main/api-consulta`
- Catálogo central: `dados.gov.br`

O arquivo `APENDICE-ENDPOINTS.md`, ao lado deste, traz a tabela completa de operações da
Câmara (76), do Senado (144, com os DEPRECATED marcados), do Portal da Transparência (109,
com os parâmetros de cada uma), do PNCP (12) e do Compras.gov.br (70), extraídas diretamente
das especificações OpenAPI oficiais.
