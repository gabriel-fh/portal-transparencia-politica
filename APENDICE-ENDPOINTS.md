# Apêndice: endpoints completos extraídos das especificações OpenAPI

Extraído em 4 de novembro de 2026 dos arquivos de especificação oficiais.
O Portal da Transparência está em arquivo separado por ter sido lido pelo navegador.

## Câmara dos Deputados

- Base: `https://dadosabertos.camara.leg.br/api/v2/`
- Título da spec: Novo Dados Abertos
- Total de operações: 78

| Grupo | Método | Caminho | Descrição |
|---|---|---|---|
| Blocos | GET | `/blocos` | Lista de dados sobre os blocos partidários |
| Blocos | GET | `/blocos/{id}` | Informações sobre um bloco partidário específico |
| Blocos | GET | `/blocos/{id}/partidos` | Lista de partidos do bloco. |
| Deputados | GET | `/deputados` | Listagem e busca de deputados, segundo critérios |
| Deputados | GET | `/deputados/{id}` | Informações detalhadas sobre um deputado específico |
| Deputados | GET | `/deputados/{id}/despesas` | As despesas com exercício parlamentar do deputado |
| Deputados | GET | `/deputados/{id}/discursos` | Os discursos feitos por um deputado em eventos diversos |
| Deputados | GET | `/deputados/{id}/eventos` | Uma lista de eventos com a participação do parlamentar |
| Deputados | GET | `/deputados/{id}/frentes` | As frentes parlamentares das quais um deputado é integrante |
| Deputados | GET | `/deputados/{id}/historico` | Lista de mudanças no exercício parlamentar de um deputado (versão GraphQL otimizada) |
| Deputados | GET | `/deputados/{id}/mandatosExternos` | Outros cargos eletivos já exercidos pelo parlamentar em sua carreira. |
| Deputados | GET | `/deputados/{id}/ocupacoes` | Os empregos e atividades que o(a) deputado(a) já teve |
| Deputados | GET | `/deputados/{id}/orgaos` | Os órgãos dos quais um deputado é integrante |
| Deputados | GET | `/deputados/{id}/profissoes` | As profissões que o parlamentar declarou à Câmara que já exerceu ou que pode exercer pela sua formação e/ou experiência |
| Deputados | GET | `/legislaturas/{id}/lideres` | Lista de líderes, vice-líderes e representantes na legislatura |
| Deputados | GET | `/legislaturas/{id}/mesa` | Quais deputados fizeram parte da Mesa Diretora em uma legislatura |
| Deputados | GET | `/referencias/deputados/codSituacao` | As possíveis situações de exercício parlamentar de um deputado |
| Deputados | GET | `/referencias/situacoesDeputado` | As possíveis situações de exercício parlamentar de um deputado |
| Eventos | GET | `/eventos` | Lista de eventos ocorridos ou previstos nos diversos órgãos da Câmara |
| Eventos | GET | `/eventos/{id}` | Informações detalhadas sobre um evento específico |
| Eventos | GET | `/eventos/{id}/deputados` | Os deputados participantes de um evento específico |
| Eventos | GET | `/eventos/{id}/orgaos` | Lista de órgãos organizadores do evento `{id}` |
| Eventos | GET | `/eventos/{id}/pauta` | Lista de proposições que foram ou deverão ser avaliadas em um evento de caráter deliberativo |
| Eventos | GET | `/eventos/{id}/votacoes` | Informações detalhadas de votações sobre um evento específico |
| Eventos | GET | `/referencias/eventos/codSituacaoEvento` | As possíveis situações para eventos |
| Eventos | GET | `/referencias/eventos/codTipoEvento` | Os tipos de eventos realizados na Câmara |
| Eventos | GET | `/referencias/situacoesEvento` | As possíveis situações para eventos |
| Eventos | GET | `/referencias/tiposEvento` | Os tipos de eventos realizados na Câmara |
| Frentes | GET | `/frentes` | Lista de frentes parlamentares de uma ou mais legislaturas |
| Frentes | GET | `/frentes/{id}` | Informações detalhadas sobre uma frente parlamentar |
| Frentes | GET | `/frentes/{id}/membros` | Os deputados que participam de uma frente parlamentar |
| Grupos | GET | `/grupos` | Os grupos de cooperação entre parlamentares brasileiros e de outros países |
| Grupos | GET | `/grupos/{id}` | Informações detalhadas sobre um determinado grupo interparlamentar |
| Grupos | GET | `/grupos/{id}/historico` | As variações de estado que um grupo parlamentar teve ao longo do tempo |
| Grupos | GET | `/grupos/{id}/membros` | Lista de parlamentares integrantes de um grupo interparlamentar |
| Legislaturas | GET | `/legislaturas` | Os períodos de mandatos e atividades parlamentares da Câmara |
| Legislaturas | GET | `/legislaturas/{id}` | Informações extras sobre uma determinada legislatura da Câmara |
| Partidos | GET | `/partidos` | Os partidos políticos que têm ou já tiveram parlamentares em exercício na Câmara |
| Partidos | GET | `/partidos/{id}` | Informações detalhadas sobre um partido |
| Partidos | GET | `/partidos/{id}/lideres` | Deputados que são ou foram líderes ou vice-líderes de um partido |
| Partidos | GET | `/partidos/{id}/membros` | Uma lista dos parlamentares de um partido durante um período |
| Proposições | GET | `/proposicoes` | Lista configurável de proposições na Câmara |
| Proposições | GET | `/proposicoes/{id}` | Informações detalhadas sobre uma proposição específica |
| Proposições | GET | `/proposicoes/{id}/autores` | Lista pessoas e/ou entidades autoras de uma proposição |
| Proposições | GET | `/proposicoes/{id}/relacionadas` | Uma lista de proposições relacionadas a uma em especial |
| Proposições | GET | `/proposicoes/{id}/temas` | Lista de áreas temáticas de uma proposição |
| Proposições | GET | `/proposicoes/{id}/tramitacoes` | O histórico de passos na tramitação de uma proposta |
| Proposições | GET | `/proposicoes/{id}/votacoes` | Informações detalhadas de votações sobre uma proposição específica |
| Referências | GET | `/referencias/deputados` | Valores válidos para parâmetros do endpoint `/deputados` |
| Referências | GET | `/referencias/deputados/codTipoProfissao` | Códigos e títulos de atividades profissionais usados na Câmara |
| Referências | GET | `/referencias/deputados/siglaUF` | As siglas e nomes dos estados e do Distrito Federal |
| Referências | GET | `/referencias/deputados/tipoDespesa` | Os possíveis tipos de despesas que fazem parte da Cota Parlamentar |
| Referências | GET | `/referencias/eventos` | Valores válidos para parâmetros do endpoint `/eventos` |
| Referências | GET | `/referencias/orgaos` | Valores válidos para parâmetros do endpoint sobre órgãos |
| Referências | GET | `/referencias/orgaos/codTipoOrgao` | Os tipos de órgãos que existem na Câmara |
| Referências | GET | `/referencias/proposicoes` | Valores válidos para parâmetros do endpoint sobre órgãos |
| Referências | GET | `/referencias/proposicoes/codSituacao` | Os possíveis estados de tramitação de uma proposição |
| Referências | GET | `/referencias/proposicoes/codTema` | Os vários tipos de temas existentes |
| Referências | GET | `/referencias/proposicoes/codTipoAutor` | Entidades que podem ser autoras de proposições |
| Referências | GET | `/referencias/proposicoes/codTipoTramitacao` | Os vários tipos de tramitação existentes |
| Referências | GET | `/referencias/proposicoes/siglaTipo` | Os vários tipos de proposições existentes |
| Referências | GET | `/referencias/situacoesProposicao` | Os possíveis estados de tramitação de uma proposição |
| Referências | GET | `/referencias/tiposAutor` | Entidades que podem ser autoras de proposições |
| Referências | GET | `/referencias/tiposOrgao` | Os tipos de órgãos que existem na Câmara |
| Referências | GET | `/referencias/tiposProposicao` | Os vários tipos de proposições existentes |
| Referências | GET | `/referencias/tiposTramitacao` | Os vários tipos de tramitação existentes |
| Referências | GET | `/referencias/uf` | As siglas e nomes dos estados e do Distrito Federal |
| Votações | GET | `/votacoes` | Lista das votações da Câmara |
| Votações | GET | `/votacoes/{id}` | Informações detalhadas sobre uma votação da Câmara |
| Votações | GET | `/votacoes/{id}/orientacoes` | O voto recomendado pelas lideranças aos seus deputados em uma votação. |
| Votações | GET | `/votacoes/{id}/votos` | Como cada parlamentar votou em uma votação nominal e aberta |
| Órgãos | GET | `/orgaos` | A lista das comissões e outros órgãos legislativos da Câmara |
| Órgãos | GET | `/orgaos/{id}` | Informações detalhadas sobre um órgão da Câmara |
| Órgãos | GET | `/orgaos/{id}/eventos` | Os eventos ocorridos ou previstos em um órgão legislativo |
| Órgãos | GET | `/orgaos/{id}/membros` | Lista de cargos de um órgão e parlamentares que os ocupam. |
| Órgãos | GET | `/orgaos/{id}/votacoes` | Informações detalhadas sobre votações de um órgão da Câmara |
| Órgãos | GET | `/referencias/orgaos/codSituacao` | As situações em que órgãos podem se encontrar |
| Órgãos | GET | `/referencias/situacoesOrgao` | As situações em que órgãos podem se encontrar |

## Senado Federal e Congresso Nacional

- Base: `https://legis.senado.leg.br`
- Título da spec: Dados Abertos Legislativos do Senado Federal e Congresso Nacional
- Total de operações: 157

| Grupo | Método | Caminho | Descrição |
|---|---|---|---|
| Comissão | GET | `/dadosabertos/comissao/agenda/atual/iCal` | Obtém a Agenda das Comissões do Congresso Nacional dos próximos 30 dias a partir da data atual. (Formato iCal) |
| Comissão | GET | `/dadosabertos/comissao/agenda/mes/{mesReferencia}` | Agenda das Reuniões de Comissão no mês informado |
| Comissão | GET | `/dadosabertos/comissao/agenda/{dataInicio}/{dataFim}` | Agenda das Reuniões de Comissão |
| Comissão | GET | `/dadosabertos/comissao/agenda/{dataReferencia}` | Agenda das Reuniões de Comissão |
| Comissão | GET | `/dadosabertos/comissao/cpi/{comissao}/requerimentos` | Lista Requerimentos de CPI. Exclusivo para CPIs |
| Comissão | GET | `/dadosabertos/comissao/lista/colegiados` | Obtém a Lista geral de Colegiados EM ATIVIDADE no Congresso Nacional |
| Comissão | GET | `/dadosabertos/comissao/lista/mistas` | Comissões Mistas atuais do Congresso Nacional |
| Comissão | GET | `/dadosabertos/comissao/lista/tiposColegiado` | Obtém a Lista de Tipos de Colegiado do Senado Federal e Congresso Nacional |
| Comissão | GET | `/dadosabertos/comissao/lista/{tipo}` | Lista de Colegiados do Senado Federal (por tipo) |
| Comissão | GET | `/dadosabertos/comissao/reuniao/notas/{codigoReuniao}` | Notas Taquigráficas da Reunião de Comissão |
| Comissão | GET | `/dadosabertos/comissao/reuniao/{codigoReuniao}` | Informações detalhadas da Reunião de Comissão |
| Comissão | GET | `/dadosabertos/comissao/reuniao/{sigla}/documento/{tipoDocumento}` | Link para um documento da última Reunião de uma Comissão |
| Comissão | GET | `/dadosabertos/comissao/{codigo}` | Detalhes de um Colegiado do Congresso Nacional |
| Comissão | GET | `/dadosabertos/comissao/{comissao}/documentos` | (DEPRECATED) Obtém os documentos apresentados em um Colegiado [DEPRECATED] |
| Composição | GET | `/dadosabertos/composicao/bloco/{codigo}` | Composição de um Bloco Parlamentar |
| Composição | GET | `/dadosabertos/composicao/comissao/atual/mista/{codigo}` | Composição atual de uma Comissão Mista |
| Composição | GET | `/dadosabertos/composicao/comissao/resumida/mista/{codigo}/{dataInicio}/{dataFim}` | Composição resumida de uma Comissão Mista em determinado período |
| Composição | GET | `/dadosabertos/composicao/comissao/{codigo}` | Última Composição de uma Comissão do Senado Federal |
| Composição | GET | `/dadosabertos/composicao/lideranca` | Lista Lideranças do Senado Federal, Congresso Nacional e Câmara dos Deputados |
| Composição | GET | `/dadosabertos/composicao/lideranca/tipos` | Lista Tipos de Lideranças |
| Composição | GET | `/dadosabertos/composicao/lideranca/tipos-unidade` | Lista Tipos de Unidades de Lideranças |
| Composição | GET | `/dadosabertos/composicao/lista/blocos` | Obtém a lista e a Composição dos Blocos Parlamentares no Senado Federal |
| Composição | GET | `/dadosabertos/composicao/lista/cn/{tipo}` | Composição das Comissões do Congresso Nacional por tipo |
| Composição | GET | `/dadosabertos/composicao/lista/liderancaCN` | (DEPRECATED) Obtém a lista das Lideranças em atividade no Congresso Nacional [DEPRECATED] |
| Composição | GET | `/dadosabertos/composicao/lista/liderancaSF` | (DEPRECATED) Obtém a lista das Lideranças em atividade no Senado Federal [DEPRECATED] |
| Composição | GET | `/dadosabertos/composicao/lista/partidos` | Obtém a lista dos Partidos Políticos em atividade e/ou extintos no Senado Federal |
| Composição | GET | `/dadosabertos/composicao/lista/tiposCargo` | Obtém a lista de Tipos de Cargo nas Comissões do Senado Federal e Congresso Nacional |
| Composição | GET | `/dadosabertos/composicao/lista/{tipo}` | Obtém a Composição das Comissões do Senado Federal por tipo de Colegiado |
| Composição | GET | `/dadosabertos/composicao/mesaCN` | Obtém a Composição dos integrantes da Mesa Diretora do Congresso Nacional |
| Composição | GET | `/dadosabertos/composicao/mesaSF` | Obtém a Composição dos integrantes da Mesa Diretora do Senado Federal |
| Discurso | GET | `/dadosabertos/discurso/texto-binario/{codigoPronunciamento}` | Texto Integral de um Pronunciamento em formato binário |
| Discurso | GET | `/dadosabertos/discurso/texto-integral/{codigoPronunciamento}` | Texto Integral de um Pronunciamento em formato texto plano (txt) |
| Discurso | GET | `/dadosabertos/senador/lista/tiposUsoPalavra` | Lista os Tipos de Uso da Palavra (Modalidades de Discursos) |
| Discurso | GET | `/dadosabertos/senador/{codigo}/apartes` | Apartes feitos por um Senador |
| Discurso | GET | `/dadosabertos/senador/{codigo}/discursos` | Discursos de um Senador |
| Discurso | GET | `/dadosabertos/taquigrafia/notas/reuniao/{idReuniao}` | Notas Taquigráficas de Reuniões de Comissão e/ou outros Colegiados |
| Discurso | GET | `/dadosabertos/taquigrafia/notas/sessao/{idSessao}` | Notas Taquigráficas de Sessões Plenárias |
| Discurso | GET | `/dadosabertos/taquigrafia/videos/reuniao/{idReuniao}` | Unidades Descritivas (vídeos) de Reuniões de Comissão e/ou outros Colegiados |
| Discurso | GET | `/dadosabertos/taquigrafia/videos/sessao/{idSessao}` | Unidades Descritivas (vídeos) de Sessões Plenárias |
| Legislação | GET | `/dadosabertos/legislacao/classes` | Lista Classificação de Normas Jurídicas, Projetos e Pronunciamentos |
| Legislação | GET | `/dadosabertos/legislacao/lista` | Pesquisa de Normas Federais |
| Legislação | GET | `/dadosabertos/legislacao/termos` | Pesquisa de Termos do Catálogo |
| Legislação | GET | `/dadosabertos/legislacao/tiposNorma` | Lista Tipos de Norma |
| Legislação | GET | `/dadosabertos/legislacao/tiposPublicacao` | Lista de Tipos de Publicação |
| Legislação | GET | `/dadosabertos/legislacao/tiposVide` | Lista de Tipos de Declaração |
| Legislação | GET | `/dadosabertos/legislacao/tiposdeclaracao/detalhe` | Lista de Detalhes de Declaração |
| Legislação | GET | `/dadosabertos/legislacao/urn` | Detalhes de uma Norma Jurídica pela URN |
| Legislação | GET | `/dadosabertos/legislacao/{codigo}` | Detalhes de uma Norma Jurídica pelo código |
| Legislação | GET | `/dadosabertos/legislacao/{tipo}/{numdata}/{anoseq}` | Detalhes de uma Norma Jurídica pela identificação (sigla / número / ano) |
| Orçamento | GET | `/dadosabertos/orcamento/lista` | Lotes de Emendas ao Orçamento |
| Orçamento | GET | `/dadosabertos/orcamento/oficios` | Lista os Ofícios de apoio às Emendas de Orçamento |
| Orçamento | GET | `/dadosabertos/orcamento/oficios/{numeroSedol}` | Recupera informações de determinado Ofício de apoio às Emendas de Orçamento |
| Parlamentar | GET | `/dadosabertos/senador/afastados` | Obtém a lista dos Senadores atualmente afastados (Fora de Exercício) |
| Parlamentar | GET | `/dadosabertos/senador/lista/atual` | Senadores em Exercício |
| Parlamentar | GET | `/dadosabertos/senador/lista/legislatura/{legislaturaInicio}/{legislaturaFim}` | Obtém a lista de Senadores de um intervalo de Legislaturas |
| Parlamentar | GET | `/dadosabertos/senador/lista/legislatura/{legislatura}` | Obtém a lista de Senadores de uma determinada Legislatura |
| Parlamentar | GET | `/dadosabertos/senador/partidos` | Lista os Partidos Políticos em atividade e/ou extintos |
| Parlamentar | GET | `/dadosabertos/senador/{codigo}` | Obtém informações de um Senador |
| Parlamentar | GET | `/dadosabertos/senador/{codigo}/cargos` | Obtém a relação de Cargos ocupados por um Senador |
| Parlamentar | GET | `/dadosabertos/senador/{codigo}/comissoes` | Obtém a relação das Comissões que um Senador é membro |
| Parlamentar | GET | `/dadosabertos/senador/{codigo}/filiacoes` | Obtém as Filiações Partidárias de um Senador |
| Parlamentar | GET | `/dadosabertos/senador/{codigo}/historicoAcademico` | Obtém o Histórico Acadêmico de um Senador |
| Parlamentar | GET | `/dadosabertos/senador/{codigo}/licencas` | Obtém as Licenças oficiais de um Senador |
| Parlamentar | GET | `/dadosabertos/senador/{codigo}/liderancas` | (DEPRECATED) Obtém os Cargos de Liderança de um Senador [DEPRECATED] |
| Parlamentar | GET | `/dadosabertos/senador/{codigo}/mandatos` | Obtém os Mandatos Parlamentares de um Senador |
| Parlamentar | GET | `/dadosabertos/senador/{codigo}/profissao` | Obtém as Profissões de um Senador |
| Plenário | GET | `/dadosabertos/plenario/agenda/atual/iCal` | Agenda de Plenário em formato iCal |
| Plenário | GET | `/dadosabertos/plenario/agenda/cn/{data}` | Agenda do dia do Plenário do Congresso Nacional |
| Plenário | GET | `/dadosabertos/plenario/agenda/cn/{inicio}/{fim}` | Agenda do período do Plenário do Congresso Nacional |
| Plenário | GET | `/dadosabertos/plenario/agenda/dia/{data}` | Agenda do dia nos Plenários do Senado Federal e Congresso Nacional |
| Plenário | GET | `/dadosabertos/plenario/agenda/mes/{data}` | Agenda do mês nos Plenários do Senado Federal e Congresso Nacional |
| Plenário | GET | `/dadosabertos/plenario/encontro/{codigo}` | Detalhes do Encontro Legislativo |
| Plenário | GET | `/dadosabertos/plenario/encontro/{codigo}/pauta` | Itens de Pauta do Encontro Legislativo |
| Plenário | GET | `/dadosabertos/plenario/encontro/{codigo}/resultado` | Resultado de Pauta do Encontro Legislativo |
| Plenário | GET | `/dadosabertos/plenario/encontro/{codigo}/resumo` | Resumo do Encontro Legislativo |
| Plenário | GET | `/dadosabertos/plenario/legislatura/{data}` | Obtém a Legislatura na data informada e suas Sessões Legislativas |
| Plenário | GET | `/dadosabertos/plenario/lista/discursos/{dataInicio}/{dataFim}` | Discursos por período/sessão |
| Plenário | GET | `/dadosabertos/plenario/lista/legislaturas` | Lista de todas as Legislaturas e suas Sessões Legislativas |
| Plenário | GET | `/dadosabertos/plenario/lista/tiposComparecimento` | Lista os Tipos de Comparecimento em Votações do Plenário |
| Plenário | GET | `/dadosabertos/plenario/lista/votacao/{dataInicio}/{dataFim}` | (DEPRECATED) Lista de Votações Nominais nas Sessões por período [DEPRECATED] |
| Plenário | GET | `/dadosabertos/plenario/lista/votacao/{dataSessao}` | (DEPRECATED) Lista de Votações Nominais nas Sessões por data [DEPRECATED] |
| Plenário | GET | `/dadosabertos/plenario/resultado/cn/{data}` | Resultado da Sessão Plenária do Congresso Nacional |
| Plenário | GET | `/dadosabertos/plenario/resultado/mes/{data}` | Obtém o resultado do mês das Sessões Plenárias a partir da data informada. |
| Plenário | GET | `/dadosabertos/plenario/resultado/veto/dispositivo/{codigo}` | Resultado da Votação Nominal de um Dispositivo do Veto (em Vetos Parciais) |
| Plenário | GET | `/dadosabertos/plenario/resultado/veto/materia/{codigo}` | Resultado da Votação Nominal do Veto a um Projeto de Lei |
| Plenário | GET | `/dadosabertos/plenario/resultado/veto/{codigo}` | Resultado da Votação Nominal de Veto |
| Plenário | GET | `/dadosabertos/plenario/resultado/{data}` | Obtém o Resultado da Sessão Plenária na data informada |
| Plenário | GET | `/dadosabertos/plenario/tiposSessao` | Lista os Tipos de Sessão Plenária |
| Plenário | GET | `/dadosabertos/plenario/votacao/nominal/{ano}` | (DEPRECATED) Votações Nominais por ano [DEPRECATED] |
| Plenário | GET | `/dadosabertos/plenario/votacao/orientacaoBancada/{dataInicio}/{dataFim}` | Orientação de Bancada para Votação de Matéria das Sessões que ocorreram em um período |
| Plenário | GET | `/dadosabertos/plenario/votacao/orientacaoBancada/{dataSessao}` | Orientação de Bancada para Votação de Matéria das Sessões que ocorreram em uma data |
| Processo | GET | `/dadosabertos/autor/lista/atual` | Lista Parlamentares Autores de Processos em tramitação no Senado Federal ou no Congresso Nacional, com o quantitativo de processos |
| Processo | GET | `/dadosabertos/autor/tiposAutor` | (DEPRECATED) Lista os Tipos de Autor [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/assuntos` | (DEPRECATED) Lista de Assuntos de Matérias Legislativas (Proposições) [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/atualizacoes/{codigo}` | (DEPRECATED) Atualizações mais recentes de uma Matéria [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/atualizadas` | (DEPRECATED) Lista as Matérias que foram incluídas ou sofreram atualização nos últimos dias (default = 5) [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/autoria/{codigo}` | (DEPRECATED) Autoria da Matéria [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/classes` | (DEPRECATED) Lista as Classificações de Matérias Legislativas [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/decisoes` | (DEPRECATED) Lista os Tipos de Decisões em votações de Matérias Legislativas [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/destinos` | (DEPRECATED) Lista os Destinos possíveis de Matérias Legislativas [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/distribuicao/autoria` | Distribuição de autoria de matérias (por comissão e/ou parlamentar) |
| Processo | GET | `/dadosabertos/materia/distribuicao/autoria/{siglaComissao}` | Distribuição de autoria de matérias em uma comissão |
| Processo | GET | `/dadosabertos/materia/distribuicao/relatoria/{sigla}` | Distribuição de relatoria de matérias em uma comissão |
| Processo | GET | `/dadosabertos/materia/emenda/{idDomaEmenda}` | (DEPRECATED) Detalhes da Emenda - por ID do Documento da Emenda [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/emendas/{codigo}` | (DEPRECATED) Emendas da Matéria [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/legislaturaatual` | (DEPRECATED) Lista as Matérias que estão em tramitação ou que tramitaram na Legislatura atual [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/lista/comissao` | (DEPRECATD) Lista as Matérias Legislativas localizadas em uma Comissão [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/lista/prazo/{codPrazo}` | (DEPRECATED) Matérias Legislativas que tramitam com Prazo determinado [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/lista/tramitacao` | Total de Processos em tramitação no Senado Federal ou no Congresso Nacional por Tipo ou pelo Colegiado em que se encontra (Plenári |
| Processo | GET | `/dadosabertos/materia/locais` | (DEPRECATED) Lista os Entes Jurídicos possíveis de localização de Matérias Legislativas [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/movimentacoes/{codigo}` | (DEPRECATED) Movimentação da Matéria, incluindo tramitação, prazos, despachos, situação etc. [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/ordia/{codigo}` | (DEPRECATED) Sessões em que a Matéria foi pautada na Ordem do Dia [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/pesquisa/lista` | (DEPRECATED) Pesquisa básica de matérias [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/relatorias/{codigo}` | (DEPRECATED) Relatorias da Matéria [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/situacaoatual/tramitacao/{data}` | (DEPRECATED) Situação atual e Localização das Matérias que tramitaram na Data informada [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/situacaoatual/{codigo}` | (DEPRECATED) Situação e Localização atuais da Matéria [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/situacoes` | (DEPRECATED) Situações possíveis de Matérias Legislativas [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/subtipos` | (DEPRECATED) Subtipos e Siglas de Matérias Legislativas [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/textos/{codigo}` | (DEPRECATED) Documentos apresentados na Matéria [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/tiposEmenda` | (DEPRECATED) Tipos de Emendas [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/tiposNatureza` | (DEPRECATED) Tipos de Natureza das Matérias [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/tiposPrazo` | (DEPRECATED) Tipos de Prazos os quais Matérias Legislativas podem estar sujeitos [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/tiposTurnoApresentacao` | (DEPRECATED) Tipos de Turno de Apresentação de Matérias no Processo Legislativo [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/tiposatualizacoes` | (DEPRECATED) Tipos de Atualização que podem ocorrer em Matérias Legislativas [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/tramitando` | (DEPRECATED) Lista as Matérias que estão tramitando [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/vetos/antesrcn` | Vetos anteriores à RCN 1/2013 em tramitação |
| Processo | GET | `/dadosabertos/materia/vetos/aposrcn` | Vetos posteriores à RCN 1/2013 em tramitação |
| Processo | GET | `/dadosabertos/materia/vetos/encerrados` | Vetos com tramitação encerrada |
| Processo | GET | `/dadosabertos/materia/vetos/{ano}` | Relação de Vetos presidenciais por ano |
| Processo | GET | `/dadosabertos/materia/votacoes/{codigo}` | (DEPRECATED) Votações de uma Matéria [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/{codigo}` | (DEPRECATED) Detalhes da Matéria por código [DEPRECATED] |
| Processo | GET | `/dadosabertos/materia/{sigla}/{numero}/{ano}` | (DEPRECATED) Detalhes da Matéria por Sigla, Número, Ano e Comissão [DEPRECATED] |
| Processo | GET | `/dadosabertos/processo` | Lista Processos Legislativos |
| Processo | GET | `/dadosabertos/processo/assuntos` | Lista os Assuntos Gerais e Específicos de que tratam os Processos Legislativos |
| Processo | GET | `/dadosabertos/processo/classes` | Lista a Hierarquia de Classificações de Processos Legislativos |
| Processo | GET | `/dadosabertos/processo/destinos` | Lista os Destinos possíveis de Processos Legislativos |
| Processo | GET | `/dadosabertos/processo/documento` | Documentos apresentados no Processo Legislativo |
| Processo | GET | `/dadosabertos/processo/documento/tipos` | Lista os Tipos de Documentos que podem ser apresentados em Processos Legislativos |
| Processo | GET | `/dadosabertos/processo/documento/tipos-conteudo` | Lista os Tipos de Conteúdo Informacional que os Documentos Legislativos podem conter |
| Processo | GET | `/dadosabertos/processo/emenda` | Lista as Emendas apresentadas em um Processo Legislativo |
| Processo | GET | `/dadosabertos/processo/entes` | Lista os Entes Jurídicos que podem participar como autores ou instâncias de tramitação ou de expedição de Documentos e Processos |
| Processo | GET | `/dadosabertos/processo/prazo` | Lista os Prazos Regimentais ou Constitucionais definidos no rito de tramitação de um Processo Legislativo |
| Processo | GET | `/dadosabertos/processo/prazo/tipos` | Tipos de Prazos de Processos Legislativos |
| Processo | GET | `/dadosabertos/processo/relatoria` | Relatorias de Processos Legislativos |
| Processo | GET | `/dadosabertos/processo/siglas` | Tipos e Siglas de Documentos e Processos Legislativos |
| Processo | GET | `/dadosabertos/processo/tipos-atualizacao` | Tipos de Atualização que podem ocorrer em Processos Legislativos |
| Processo | GET | `/dadosabertos/processo/tipos-autor` | Tipos de Autores de Documentos e Processos Legislativos |
| Processo | GET | `/dadosabertos/processo/tipos-decisao` | Tipos de Decisões que podem ocorrer em Processos Legislativos |
| Processo | GET | `/dadosabertos/processo/tipos-situacao` | Tipos de Situações (estado) possíveis em Processos Legislativos |
| Processo | GET | `/dadosabertos/processo/{id}` | Detalhes de um Processo Legislativo por código do Processo |
| Processo | GET | `/dadosabertos/senador/{codigo}/autorias` | (DEPRECATED) Lista as matérias de Autoria de um Senador [DEPRECATED] |
| Processo | GET | `/dadosabertos/senador/{codigo}/relatorias` | (DEPRECATED) Obtém as matérias de Relatoria de um Senador [DEPRECATED] |
| Votação | GET | `/dadosabertos/senador/{codigo}/votacoes` | (DEPRECATED) Obtém as Votações Nominais de um Senador [DEPRECATED] |
| Votação | GET | `/dadosabertos/votacao` | Votos Nominais de Parlamentares em Processos Legislativos |
| Votação | GET | `/dadosabertos/votacaoComissao/comissao/{siglaComissao}` | Votações de Matérias nas Comissões do Senado Federal e Congresso Nacional |
| Votação | GET | `/dadosabertos/votacaoComissao/materia/{sigla}/{numero}/{ano}` | Votações de Matérias nas Comissões por Identificação da Matéria |
| Votação | GET | `/dadosabertos/votacaoComissao/parlamentar/{codigo}` | Votações nas Comissões por Parlamentar |

## PNCP

- Base: `https://pncp.gov.br/api/consulta`
- Título da spec: API PNCP CONSULTA
- Total de operações: 12

| Grupo | Método | Caminho | Descrição |
|---|---|---|---|
| Ata | GET | `/v1/atas` | Consultar Ata de Registro de Preço por Período de Vigência |
| Ata | GET | `/v1/atas/atualizacao` | Consultar Atas de Registro de Preço por Data de Atualização Global |
| Contratação | GET | `/v1/contratacoes/atualizacao` | Consultar Contratações por Data de Atualização Global |
| Contratação | GET | `/v1/contratacoes/proposta` | Consultar Contratações com Recebimento de Propostas Aberto |
| Contratação | GET | `/v1/contratacoes/publicacao` | Consultar Contratações por Data de Publicação |
| Contratação | GET | `/v1/orgaos/{cnpj}/compras/{ano}/{sequencial}` | Consultar Contratação |
| Contrato/Empenho | GET | `/v1/contratos` | Consultar Contratos por Data de Publicação |
| Contrato/Empenho | GET | `/v1/contratos/atualizacao` | Consultar Contratos/Empenhos por Data de Atualização Global |
| Instrumento de Cobrança de Contrato/Empenho | GET | `/v1/instrumentoscobranca/inclusao` | Consultar Instrumentos de Cobrança por Data de Inclusão |
| Plano de Contratação | GET | `/v1/pca/` | Consultar Itens de PCA por Ano do PCA e Código de Classificação Superior |
| Plano de Contratação | GET | `/v1/pca/atualizacao` | Consultar PCA por Data de Atualização Global |
| Plano de Contratação | GET | `/v1/pca/usuario` | Consultar Itens de PCA por Ano do PCA, IdUsuario e Código de Classificação Superior |

## Compras.gov.br

- Base: `https://dadosabertos.compras.gov.br`
- Título da spec: API Compras.gov.br
- Total de operações: 75

| Grupo | Método | Caminho | Descrição |
|---|---|---|---|
| 01 - CATÁLOGO - MATERIAL | GET | `/modulo-material/1_consultarGrupoMaterial` |  |
| 01 - CATÁLOGO - MATERIAL | GET | `/modulo-material/2_consultarClasseMaterial` |  |
| 01 - CATÁLOGO - MATERIAL | GET | `/modulo-material/3_consultarPdmMaterial` |  |
| 01 - CATÁLOGO - MATERIAL | GET | `/modulo-material/4_consultarItemMaterial` |  |
| 01 - CATÁLOGO - MATERIAL | GET | `/modulo-material/5_consultarMaterialNaturezaDespesa` |  |
| 01 - CATÁLOGO - MATERIAL | GET | `/modulo-material/6_consultarMaterialUnidadeFornecimento` |  |
| 01 - CATÁLOGO - MATERIAL | GET | `/modulo-material/7_consultarMaterialCaracteristicas` |  |
| 02 - CATÁLOGO - SERVIÇO | GET | `/modulo-servico/1_consultarSecaoServico` |  |
| 02 - CATÁLOGO - SERVIÇO | GET | `/modulo-servico/2_consultarDivisaoServico` |  |
| 02 - CATÁLOGO - SERVIÇO | GET | `/modulo-servico/3_consultarGrupoServico` |  |
| 02 - CATÁLOGO - SERVIÇO | GET | `/modulo-servico/4_consultarClasseServico` |  |
| 02 - CATÁLOGO - SERVIÇO | GET | `/modulo-servico/5_consultarSubClasseServico` |  |
| 02 - CATÁLOGO - SERVIÇO | GET | `/modulo-servico/6_consultarItemServico` |  |
| 02 - CATÁLOGO - SERVIÇO | GET | `/modulo-servico/7_consultarUndMedidaServico` |  |
| 02 - CATÁLOGO - SERVIÇO | GET | `/modulo-servico/8_consultarNaturezaDespesaServico` |  |
| 03 - PESQUISA DE PREÇO - PREÇOS PRATICADOS | GET | `/modulo-pesquisa-preco/1.1_consultarMaterial_CSV` |  |
| 03 - PESQUISA DE PREÇO - PREÇOS PRATICADOS | GET | `/modulo-pesquisa-preco/1_consultarMaterial` |  |
| 03 - PESQUISA DE PREÇO - PREÇOS PRATICADOS | GET | `/modulo-pesquisa-preco/2.1_consultarMaterialDetalhe_CSV` |  |
| 03 - PESQUISA DE PREÇO - PREÇOS PRATICADOS | GET | `/modulo-pesquisa-preco/2_consultarMaterialDetalhe` |  |
| 03 - PESQUISA DE PREÇO - PREÇOS PRATICADOS | GET | `/modulo-pesquisa-preco/3.1_consultarServico_CSV` |  |
| 03 - PESQUISA DE PREÇO - PREÇOS PRATICADOS | GET | `/modulo-pesquisa-preco/3_consultarServico` |  |
| 03 - PESQUISA DE PREÇO - PREÇOS PRATICADOS | GET | `/modulo-pesquisa-preco/4.1_consultarServicoDetalhe_CSV` |  |
| 03 - PESQUISA DE PREÇO - PREÇOS PRATICADOS | GET | `/modulo-pesquisa-preco/4_consultarServicoDetalhe` |  |
| 04 - PGC | GET | `/modulo-pgc/1.1_consultarPgcDetalhe_CSV` |  |
| 04 - PGC | GET | `/modulo-pgc/1_consultarPgcDetalhe` |  |
| 04 - PGC | GET | `/modulo-pgc/2.1_consultarPgcDetalheCatalogo_CSV` |  |
| 04 - PGC | GET | `/modulo-pgc/2_consultarPgcDetalheCatalogo` |  |
| 04 - PGC | GET | `/modulo-pgc/3.1_consultarPgcAgregacao_CSV` |  |
| 04 - PGC | GET | `/modulo-pgc/3_consultarPgcAgregacao` |  |
| 05 - UASG | GET | `/modulo-uasg/1.1_consultarUasg_CSV` |  |
| 05 - UASG | GET | `/modulo-uasg/1_consultarUasg` |  |
| 05 - UASG | GET | `/modulo-uasg/2.1_consultarOrgao_CSV` |  |
| 05 - UASG | GET | `/modulo-uasg/2_consultarOrgao` |  |
| 06 - LEGADO | GET | `/modulo-legado/1.1_consultarLicitacao_Id` |  |
| 06 - LEGADO | GET | `/modulo-legado/1_consultarLicitacao` |  |
| 06 - LEGADO | GET | `/modulo-legado/2.1_consultarItemLicitacao_Id` |  |
| 06 - LEGADO | GET | `/modulo-legado/2_consultarItemLicitacao` |  |
| 06 - LEGADO | GET | `/modulo-legado/3.1_consultarPregoes_Id` |  |
| 06 - LEGADO | GET | `/modulo-legado/3_consultarPregoes` |  |
| 06 - LEGADO | GET | `/modulo-legado/4.1_consultarItensPregoes_Id` |  |
| 06 - LEGADO | GET | `/modulo-legado/4_consultarItensPregoes` |  |
| 06 - LEGADO | GET | `/modulo-legado/5.1_consultarCompraSemLicitacao_Id` |  |
| 06 - LEGADO | GET | `/modulo-legado/5_consultarComprasSemLicitacao` |  |
| 06 - LEGADO | GET | `/modulo-legado/6.1_consultarItensComprasSemLicitacao_Id` |  |
| 06 - LEGADO | GET | `/modulo-legado/6_consultarCompraItensSemLicitacao` |  |
| 06 - LEGADO | GET | `/modulo-legado/7_consultarRdc` |  |
| 07 - CONTRATAÇÕES | GET | `/modulo-contratacoes/1.1_consultarContratacoes_PNCP_14133_Id` |  |
| 07 - CONTRATAÇÕES | GET | `/modulo-contratacoes/1_consultarContratacoes_PNCP_14133` |  |
| 07 - CONTRATAÇÕES | GET | `/modulo-contratacoes/2.1_consultarItensContratacoes_PNCP_14133_Id` |  |
| 07 - CONTRATAÇÕES | GET | `/modulo-contratacoes/2_consultarItensContratacoes_PNCP_14133` |  |
| 07 - CONTRATAÇÕES | GET | `/modulo-contratacoes/3.1_consultarResultadoItensContratacoes_PNCP_14133_Id` |  |
| 07 - CONTRATAÇÕES | GET | `/modulo-contratacoes/3_consultarResultadoItensContratacoes_PNCP_14133` |  |
| 08 - ARP | GET | `/modulo-arp/1.1_consultarARP_Id` |  |
| 08 - ARP | GET | `/modulo-arp/1.2_consultarARP_FimVigencia` |  |
| 08 - ARP | GET | `/modulo-arp/1_consultarARP` |  |
| 08 - ARP | GET | `/modulo-arp/2.1_consultarARPItem_Id` |  |
| 08 - ARP | GET | `/modulo-arp/2_consultarARPItem` |  |
| 08 - ARP | GET | `/modulo-arp/3_consultarUnidadesItem` |  |
| 08 - ARP | GET | `/modulo-arp/4_consultarEmpenhosSaldoItem` |  |
| 08 - ARP | GET | `/modulo-arp/5_consultarAdesoesItem` |  |
| 09 - CONTRATOS | GET | `/modulo-contratos/1.1_consultarContratos_Id` |  |
| 09 - CONTRATOS | GET | `/modulo-contratos/1.2_consultarContratos_FimVigencia` |  |
| 09 - CONTRATOS | GET | `/modulo-contratos/1_consultarContratos` |  |
| 09 - CONTRATOS | GET | `/modulo-contratos/2.1_consultarContratosItem_Id` |  |
| 09 - CONTRATOS | GET | `/modulo-contratos/2_consultarContratosItem` |  |
| 10 - FORNECEDOR | GET | `/modulo-fornecedor/1_consultarFornecedor` |  |
| 11 - OCDS | GET | `/modulo-ocds/1_releases` |  |
| 97 - INDICADORES | GET | `/modulo-indicadores/1_consultarIndicadoresConsolidados` |  |
| 97 - INDICADORES | GET | `/modulo-indicadores/2_consultarIndicadoresPorPeriodo` |  |
| 98 - ALICE | GET | `/alice/avisos-restritos` |  |
| 98 - ALICE | GET | `/alice/compras` |  |
| 98 - ALICE | GET | `/alice/tickets` |  |
| 99 - USUARIOS | GET | `/usuarios/consultar` |  |
| 99 - USUARIOS | POST | `/usuarios/criar` |  |
| AUTENTICACAO | POST | `/autenticacao/login` |  |
## Portal da Transparência (CGU)

- Base: `https://api.portaldatransparencia.gov.br`
- Autenticação: header `chave-api-dados`
- Spec: `https://api.portaldatransparencia.gov.br/v3/api-docs`
- Total de operações: 109
- Parâmetros marcados com `*` são obrigatórios.

| Grupo | Método | Caminho | Descrição | Parâmetros |
|---|---|---|---|---|
| Benefícios | GET | `/api-de-dados/auxilio-brasil-por-municipio` | Consulta as parcelas do Auxílio Brasil por Município | mesAno*, codigoIbge*, pagina* |
| Benefícios | GET | `/api-de-dados/auxilio-brasil-sacado-beneficiario-por-municipio` | Consulta as parcelas do Auxílio Brasil Sacado dos Beneficiários por Município e Mes/Ano | mesAno*, codigoIbge*, pagina* |
| Benefícios | GET | `/api-de-dados/auxilio-brasil-sacado-por-cpf-ou-nis` | Consulta as parcelas disponibilizadas pelo Auxílio Brasil pelo CPF/NIS | codigo*, anoMesReferencia, anoMesCompetencia, pagina* |
| Benefícios | GET | `/api-de-dados/auxilio-brasil-sacado-por-nis` | Consulta as parcelas disponibilizadas pelo Auxílio Brasil pelo NIS | nis*, anoMesReferencia, anoMesCompetencia, pagina* |
| Benefícios | GET | `/api-de-dados/auxilio-emergencial-beneficiario-por-municipio` | Consulta os registros dos beneficiários por município e mês/ano | mesAno*, codigoIbge*, pagina* |
| Benefícios | GET | `/api-de-dados/auxilio-emergencial-por-cpf-ou-nis` | Consulta os registros de auxílio emergencial por CPF/NIS | codigoBeneficiario, codigoResponsavelFamiliar, pagina* |
| Benefícios | GET | `/api-de-dados/auxilio-emergencial-por-municipio` | Consulta os registros de auxílio emergencial por Município | mesAno*, codigoIbge*, pagina* |
| Benefícios | GET | `/api-de-dados/bolsa-familia-disponivel-beneficiario-por-municipio` | Consulta as parcelas do Bolsa Família Disponível dos Beneficiários por Município e Mes/Ano | mesAno*, codigoIbge*, pagina* |
| Benefícios | GET | `/api-de-dados/bolsa-familia-disponivel-por-cpf-ou-nis` | Consulta as parcelas disponibilizadas pelo Bolsa Família pelo CPF/NIS | codigo*, anoMesReferencia, anoMesCompetencia, pagina* |
| Benefícios | GET | `/api-de-dados/bolsa-familia-por-municipio` | Consulta as parcelas do Bolsa Família por Município | mesAno*, codigoIbge*, pagina* |
| Benefícios | GET | `/api-de-dados/bolsa-familia-sacado-beneficiario-por-municipio` | Consulta as parcelas do Bolsa Família Sacado dos Beneficiários por Município e Mes/Ano | mesAno*, codigoIbge*, pagina* |
| Benefícios | GET | `/api-de-dados/bolsa-familia-sacado-por-cpf-ou-nis` | Consulta as parcelas sacadas pelo Bolsa Família pelo CPF/NIS | codigo*, anoMesReferencia, anoMesCompetencia, pagina* |
| Benefícios | GET | `/api-de-dados/bolsa-familia-sacado-por-nis` | Consulta as parcelas sacadas pelo Bolsa Família pelo NIS | nis*, anoMesReferencia, anoMesCompetencia, pagina* |
| Benefícios | GET | `/api-de-dados/bpc-beneficiario-por-municipio` | Consulta os registros de Benefício de Prestação Continuada dos Beneficiários por Município e Mes/Ano | mesAno*, codigoIbge*, pagina* |
| Benefícios | GET | `/api-de-dados/bpc-por-cpf-ou-nis` | Consulta os registros de Benefício de Prestação Continuada por CPF/NIS | codigo*, pagina* |
| Benefícios | GET | `/api-de-dados/bpc-por-municipio` | Consulta os registros de Benefício de Prestação Continuada por Município | mesAno*, codigoIbge*, pagina* |
| Benefícios | GET | `/api-de-dados/novo-bolsa-familia-por-municipio` |  | mesAno*, codigoIbge*, pagina |
| Benefícios | GET | `/api-de-dados/novo-bolsa-familia-sacado-beneficiario-por-municipio` |  | mesAno*, codigoIbge*, pagina |
| Benefícios | GET | `/api-de-dados/novo-bolsa-familia-sacado-por-cpf-ou-nis` |  | codigo*, anoMesReferencia, anoMesCompetencia, pagina |
| Benefícios | GET | `/api-de-dados/novo-bolsa-familia-sacado-por-nis` |  | nis*, anoMesReferencia, anoMesCompetencia, pagina |
| Benefícios | GET | `/api-de-dados/peti-beneficiario-por-municipio` | Consulta os registros PETI dos beneficiários por município e mês/ano | mesAno*, codigoIbge*, pagina* |
| Benefícios | GET | `/api-de-dados/peti-por-cpf-ou-nis` | Consulta os registros Programa de Erradicação do Trabalho Infantil por CPF/NIS | codigo*, pagina* |
| Benefícios | GET | `/api-de-dados/peti-por-municipio` | Consulta os registros Programa de Erradicação do Trabalho Infantil | mesAno*, codigoIbge*, pagina* |
| Benefícios | GET | `/api-de-dados/safra-beneficiario-por-municipio` | Consulta os registros Garantia-Safra dos beneficiários por município e mes/ano | mesAno*, codigoIbge*, pagina* |
| Benefícios | GET | `/api-de-dados/safra-codigo-por-cpf-ou-nis` | Consulta os registros Garantia-Safra por CPF/NIS | codigo*, pagina* |
| Benefícios | GET | `/api-de-dados/safra-por-municipio` | Consulta os registros Garantia-Safra | mesAno*, codigoIbge*, pagina* |
| Benefícios | GET | `/api-de-dados/seguro-defeso-beneficiario-por-municipio` | Consulta os registros Seguro Defeso dos Beneficiários por Município e Mes/Ano | mesAno*, codigoIbge*, pagina* |
| Benefícios | GET | `/api-de-dados/seguro-defeso-codigo` | Consulta os registros Seguro Defeso por CPF/NIS | codigo*, pagina* |
| Benefícios | GET | `/api-de-dados/seguro-defeso-por-municipio` | Consulta os registros Seguro Defeso | mesAno*, codigoIbge*, pagina* |
| Contratos do Poder Executivo Federal | GET | `/api-de-dados/contratos` | Consulta os todos contratos do Poder Executivo Federal | dataInicial, dataFinal, codigoOrgao*, pagina* |
| Contratos do Poder Executivo Federal | GET | `/api-de-dados/contratos/apostilamento` | Consulta os apostilamentos do contrato pelo id do contrato | id* |
| Contratos do Poder Executivo Federal | GET | `/api-de-dados/contratos/cpf-cnpj` | Consulta um contrato do Poder Executivo Federal pelo CPF/CNPJ do Fornecedor | cpfCnpj*, pagina* |
| Contratos do Poder Executivo Federal | GET | `/api-de-dados/contratos/documentos-relacionados` | Consulta os documentos relacionados a um contrato pelo id do contrato | id* |
| Contratos do Poder Executivo Federal | GET | `/api-de-dados/contratos/id` | Consulta um contrato do Poder Executivo Federal pelo id | id* |
| Contratos do Poder Executivo Federal | GET | `/api-de-dados/contratos/itens-contratados` | Consulta os itens contratados pelo id do contrato | id*, pagina* |
| Contratos do Poder Executivo Federal | GET | `/api-de-dados/contratos/numero` | Consulta um contrato do Poder Executivo Federal pelo número do contrato | numero*, pagina* |
| Contratos do Poder Executivo Federal | GET | `/api-de-dados/contratos/processo` | Consulta um contrato do Poder Executivo Federal pelo número do processo | processo*, pagina* |
| Contratos do Poder Executivo Federal | GET | `/api-de-dados/contratos/termo-aditivo` | Consulta os termos aditivos do contrato pelo id do contrato | id* |
| Convênios do Poder Executivo Federal | GET | `/api-de-dados/convenios` | Consulta todos convênios do Poder Executivo Federal | dataInicial, dataFinal, dataUltimaLiberacaoInicial, dataUltimaLiberacaoFinal, dataVigenciaInicial, dataVigenciaFinal, convenente, tipoConvenente, numero, numero |
| Convênios do Poder Executivo Federal | GET | `/api-de-dados/convenios/id` | Consulta um convênio do Poder Executivo Federal pelo id | id* |
| Convênios do Poder Executivo Federal | GET | `/api-de-dados/convenios/numero` | Consulta um convênio do Poder Executivo Federal pelo número do contrato | numero*, pagina* |
| Convênios do Poder Executivo Federal | GET | `/api-de-dados/convenios/numero-original` | Consulta um convênio do Poder Executivo Federal pelo número original do contrato | numeroOriginal*, pagina* |
| Convênios do Poder Executivo Federal | GET | `/api-de-dados/convenios/numero-processo` | Consulta um convênio do Poder Executivo Federal pelo número do processo | numeroProcesso*, pagina* |
| Convênios do Poder Executivo Federal | GET | `/api-de-dados/convenios/tipo-instrumento` | Consulta os tipos de instrumentos usados nos convênios |  |
| Coronavírus | GET | `/api-de-dados/coronavirus/movimento-liquido-despesa` | Consulta de movimentação líquida mensal das despesas do Poder Executivo Federal pela classificação funcional programática | mesAnoLancamento*, funcao, subfuncao, programa, acao, grupoDespesa, elementoDespesa, modalidadeAplicacao, idPlanoOrcamentario, pagina* |
| Coronavírus | GET | `/api-de-dados/coronavirus/transferencias` | Consulta de transferências mensal das despesas do Poder Executivo Federal pela classificação funcional programática | mesAno*, codigoOrgao, tipoTransferencia, uf, codigoIbge, pagina* |
| Despesas Públicas | GET | `/api-de-dados/despesas/documentos` | Consulta todos os documentos de despesas | unidadeGestora, gestao, dataEmissao*, fase*, pagina* |
| Despesas Públicas | GET | `/api-de-dados/despesas/documentos-por-favorecido` | Consulta Empenhos, Liquidações e Pagamentos emitidos para um favorecido | codigoPessoa*, fase*, ano*, ug, gestao, ordenacaoResultado, pagina* |
| Despesas Públicas | GET | `/api-de-dados/despesas/documentos-relacionados` | Consulta os documentos relacionados a um Empenho, Liquidação ou Pagamento | codigoDocumento*, fase* |
| Despesas Públicas | GET | `/api-de-dados/despesas/documentos/{codigo}` | Consulta um documento pelo código (Unidade Gestora + Gestão + Número do documento) | codigo* |
| Despesas Públicas | GET | `/api-de-dados/despesas/empenhos-impactados` | Consulta empenhos impactados por documento/fase | codigoDocumento*, fase*, pagina* |
| Despesas Públicas | GET | `/api-de-dados/despesas/favorecidos-finais-por-documento` | Consulta favorecidos finais por documento | codigoDocumento*, pagina* |
| Despesas Públicas | GET | `/api-de-dados/despesas/itens-de-empenho` | Consulta os itens de um Empenho | codigoDocumento*, pagina* |
| Despesas Públicas | GET | `/api-de-dados/despesas/itens-de-empenho/historico` | Consulta o histórico de um item de empenho | codigoDocumento*, sequencial*, pagina* |
| Despesas Públicas | GET | `/api-de-dados/despesas/plano-orcamentario` | Consulta Plano orçamentário | codPlanoOrcamentario, descPlanoOrcamentario, codPOIdentfAcompanhamento, ano*, pagina* |
| Despesas Públicas | GET | `/api-de-dados/despesas/por-funcional-programatica` | Consulta as despesas do Poder Executivo Federal pela classificação funcional programática | ano*, funcao, subfuncao, programa, acao, pagina* |
| Despesas Públicas | GET | `/api-de-dados/despesas/por-funcional-programatica/movimentacao-liquida` | Consulta de movimentação líquida anual das despesas do Poder Executivo Federal pela classificação funcional programática | ano*, funcao, subfuncao, programa, acao, grupoDespesa, elementoDespesa, modalidadeAplicacao, idPlanoOrcamentario, pagina* |
| Despesas Públicas | GET | `/api-de-dados/despesas/por-orgao` | Consulta as despesas dos órgão do Poder Executivo Federal | ano*, orgaoSuperior, orgao, pagina* |
| Despesas Públicas | GET | `/api-de-dados/despesas/recursos-recebidos` | Recebimento de recursos por favorecido | mesAnoInicio*, mesAnoFim*, nomeFavorecido, codigoFavorecido, tipoFavorecido, uf, codigoIBGE, orgaoSuperior, orgao, unidadeGestora, pagina* |
| Despesas Públicas | GET | `/api-de-dados/despesas/tipo-transferencia` | Consulta os tipos de transferências usados nas despesas |  |
| Emendas parlamentares | GET | `/api-de-dados/emendas` | Consulta as emendas parlamentares | codigoEmenda, numeroEmenda, nomeAutor, tipoEmenda, ano, codigoFuncao, codigoSubfuncao, pagina* |
| Emendas parlamentares | GET | `/api-de-dados/emendas/documentos/{codigo}` | Consulta os documentos relacionados à emenda parlamentar pelo código da emenda | codigo*, pagina* |
| Gastos por meio de cartão de pagamento | GET | `/api-de-dados/cartoes` | Consulta os registros de Cartões de Pagamento | mesExtratoInicio, mesExtratoFim, dataTransacaoInicio, dataTransacaoFim, tipoCartao, codigoOrgao, cpfPortador, cpfCnpjFavorecido, valorDe, valorAte, pagina* |
| Imóveis Funcionais | GET | `/api-de-dados/imoveis` | Consulta relação de imóveis | codigoOrgaoSiafiResponsavelGestao, situacao, regiao, cep, endereco, pagina* |
| Imóveis Funcionais | GET | `/api-de-dados/permissionarios` | Consulta relação de ocupantes | codigoOrgaoResponsavelGestaoSiafi, descricaoOrgaoOcupante, cpfOcupante, dataInicioOcupacao, dataFimOcupacao, pagina* |
| Imóveis Funcionais | GET | `/api-de-dados/situacao-imovel` | Consulta situações dos imóveis funcionais |  |
| Licitações do Poder Executivo Federal | GET | `/api-de-dados/licitacoes` | Consulta todas as licitações do Poder Executivo Federal | dataInicial, dataFinal, codigoOrgao*, pagina* |
| Licitações do Poder Executivo Federal | GET | `/api-de-dados/licitacoes/contratos-relacionados-licitacao` | Consulta os contratos relacionados a licitação | codigoUG*, numero*, codigoModalidade* |
| Licitações do Poder Executivo Federal | GET | `/api-de-dados/licitacoes/empenhos` | Consulta os empenhos de uma licitação | codigoUG*, numero*, codigoModalidade*, pagina* |
| Licitações do Poder Executivo Federal | GET | `/api-de-dados/licitacoes/itens-licitados` | Consulta os itens licitados pelo id licitação | id*, pagina* |
| Licitações do Poder Executivo Federal | GET | `/api-de-dados/licitacoes/modalidades` | Consulta as modalidades de licitação |  |
| Licitações do Poder Executivo Federal | GET | `/api-de-dados/licitacoes/participantes` | Consulta os participantes de uma licitação | codigoUG*, numero*, codigoModalidade*, pagina* |
| Licitações do Poder Executivo Federal | GET | `/api-de-dados/licitacoes/por-processo` | Consulta uma licitação pelo número do processo | processo* |
| Licitações do Poder Executivo Federal | GET | `/api-de-dados/licitacoes/por-ug-modalidade-numero` | Consulta uma licitação pelo código da Unidade Gestora, número e modalidade | codigoUG*, numero*, codigoModalidade* |
| Licitações do Poder Executivo Federal | GET | `/api-de-dados/licitacoes/ugs` | Consulta as Unidades Gestoras que realizaram licitações | pagina* |
| Licitações do Poder Executivo Federal | GET | `/api-de-dados/licitacoes/{id}` | Consulta uma licitação do Poder Executivo Federal pelo id | id* |
| Notas Fiscais | GET | `/api-de-dados/notas-fiscais` | Consulta todas as notas fiscais eletrônicas (NFe´s) do Poder Executivo Federal | cnpjEmitente, codigoOrgao, nomeProduto, pagina* |
| Notas Fiscais | GET | `/api-de-dados/notas-fiscais-por-chave` | Consulta uma nota fiscal eletrônica (NFe) do Poder Executivo Federal pela chave única | chaveUnicaNotaFiscal* |
| Pessoas físicas e jurídicas | GET | `/api-de-dados/pessoa-fisica` | Consulta os registros de Pessoas Físicas | cpf, nis |
| Pessoas físicas e jurídicas | GET | `/api-de-dados/pessoa-juridica` | Consulta os registros de Pessoas Jurídicas | cnpj* |
| Renúncias Fiscais | GET | `/api-de-dados/renuncias-fiscais-empresas-habilitadas-beneficios-fiscais` | Consulta Pessoas Jurídicas Habilitadas a Benefício Fiscal | nomeSiglaUF, codigoIbge, cnpj, beneficiarioNomeFantasia, pagina* |
| Renúncias Fiscais | GET | `/api-de-dados/renuncias-fiscais-empresas-imunes-isentas` | Consulta Pessoas Jurídicas Imunes e Isentas | nomeSiglaUF, codigoIbge, cnpj, beneficiarioNomeFantasia, pagina* |
| Renúncias Fiscais | GET | `/api-de-dados/renuncias-valor` | Consulta de Valores Renunciados | nomeSiglaUF, codigoIbge, cnpj, pagina* |
| Sanções | GET | `/api-de-dados/acordos-leniencia` | Consulta os registros de Acordos de Leniência por Nome ou CNPJ do Sancionado/Situação/Período | cnpjSancionado, nomeSancionado, situacao, dataInicialSancao, dataFinalSancao, pagina* |
| Sanções | GET | `/api-de-dados/acordos-leniencia/{id}` | Consulta um registro de Acordo de Leniência pelo id | id* |
| Sanções | GET | `/api-de-dados/ceaf` | Consulta os registros do CEAF por CPF/Órgão de Lotação/Período | cpfSancionado, nomeSancionado, orgaoLotacao, dataPublicacaoInicio, dataPublicacaoFim, pagina* |
| Sanções | GET | `/api-de-dados/ceaf/{id}` | Consulta um registro do CEAF pelo id | id* |
| Sanções | GET | `/api-de-dados/ceis` | Consulta os registros do CEIS por CNPJ ou CPF Sancionado/Órgão Sancionador/Período | codigoSancionado, nomeSancionado, orgaoSancionador, dataInicialSancao, dataFinalSancao, pagina* |
| Sanções | GET | `/api-de-dados/ceis/{id}` | Consulta um registro do CEIS pelo id | id* |
| Sanções | GET | `/api-de-dados/cepim` | Consulta os registros do CEPIM por CNPJ ou CPF Sancionado/Órgão superior | cnpjSancionado, nomeSancionado, ufSancionado, orgaoEntidade, pagina* |
| Sanções | GET | `/api-de-dados/cepim/{id}` | Consulta um registro do CEPIM pelo id | id* |
| Sanções | GET | `/api-de-dados/cnep` | Consulta os registros do CNEP por CNPJ ou CPF Sancionado/Órgão Sancionador/Período | codigoSancionado, nomeSancionado, orgaoSancionador, dataInicialSancao, dataFinalSancao, pagina* |
| Sanções | GET | `/api-de-dados/cnep/{id}` | Consulta um registro do CNEP pelo id | id* |
| Servidores do Poder Executivo Federal | GET | `/api-de-dados/peps` | Consulta PEPs | cpf, nome, descricaoFuncao, orgaoServidorLotacao, dataInicioExercicioDe, datInicioExercicioAte, dataFimExercicioDe, datFimExercicioAte, pagina* |
| Servidores do Poder Executivo Federal | GET | `/api-de-dados/servidores` | Consulta todos servidores do Poder Executivo Federal | tipoServidor, situacaoServidor, cpf, nome, codigoFuncaoCargo, orgaoServidorExercicio, orgaoServidorLotacao, pagina* |
| Servidores do Poder Executivo Federal | GET | `/api-de-dados/servidores/funcoes-e-cargos` | Código da Função ou Cargo de Confiança | pagina* |
| Servidores do Poder Executivo Federal | GET | `/api-de-dados/servidores/por-orgao` | Consulta de servidores agregados por órgão | orgaoLotacao, orgaoExercicio, tipoServidor, tipoVinculo, licenca, pagina* |
| Servidores do Poder Executivo Federal | GET | `/api-de-dados/servidores/remuneracao` | Consulta remunerações de um servidor do Poder Executivo Federal pelo CPF ou idServidorAposentadoPensionista e mês/ano | id, cpf, mesAno*, pagina* |
| Servidores do Poder Executivo Federal | GET | `/api-de-dados/servidores/{id}` | Consulta um servidor do Poder Executivo Federal pelo idServidorAposentadoPensionista | id* |
| Viagens a serviço | GET | `/api-de-dados/viagens` | Consulta viagens por período | dataIdaDe*, dataIdaAte*, dataRetornoDe*, dataRetornoAte*, codigoOrgao*, pagina* |
| Viagens a serviço | GET | `/api-de-dados/viagens-por-cpf` | Consulta viagens por CPF | cpf*, pagina* |
| Viagens a serviço | GET | `/api-de-dados/viagens/{id}` | Consulta uma viagem pelo ID | id* |
| api-funcional-programatica-controller | GET | `/api-de-dados/despesas/funcional-programatica/acoes` |  | anoInicio*, codigo, pagina* |
| api-funcional-programatica-controller | GET | `/api-de-dados/despesas/funcional-programatica/funcoes` |  | anoInicio*, codigo, pagina* |
| api-funcional-programatica-controller | GET | `/api-de-dados/despesas/funcional-programatica/listar` |  | ano*, pagina* |
| api-funcional-programatica-controller | GET | `/api-de-dados/despesas/funcional-programatica/programas` |  | anoInicio*, codigo, pagina* |
| api-funcional-programatica-controller | GET | `/api-de-dados/despesas/funcional-programatica/subfuncoes` |  | anoInicio*, codigo, pagina* |
| Órgãos | GET | `/api-de-dados/orgaos-siafi` | Consulta de órgãos cadastrados no Sistema Integrado de Administração Financeira do Governo Federal (SIAFI) | codigo, descricao, pagina* |
| Órgãos | GET | `/api-de-dados/orgaos-siape` | Consulta de órgãos cadastrados no Sistema Integrado de Administração de Pessoal (SIAPE) | codigo, descricao, pagina* |
