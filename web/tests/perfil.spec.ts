import { test, expect } from "@playwright/test";
import {
  ID_ABSORVIDA, ID_DEPUTADO, ID_DUAS_PRESENCAS, ID_NAO_UNIFICA, ID_SUPLENTE, ID_VEREADOR,
  NOME_DEPUTADO, NOME_DUAS_PRESENCAS, NOME_SUPLENTE,
} from "./fixture/ids";

// Os quatro primeiros testes sao os do brief, com os valores exatos dele. Os demais sao as sete
// regras de apresentacao que o dado medido impoe: cada um nomeia a regra e o numero que a gerou.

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

// ------------------------------------------------------------------------------------------
// O teste "todo numero tem link para a fonte" passa VAZIO se a pagina nao tiver fato nenhum: o
// laco dele nao assegura nada sozinho. Este fixa o piso, e o piso vem da fixture declarada.
test("a pagina do deputado tem fatos (o laco acima nao pode passar vazio)", async ({ page }) => {
  await page.goto(`/politico/${ID_DEPUTADO}`);
  expect(await page.getByTestId("fato").count()).toBeGreaterThanOrEqual(20);
  expect(await page.getByTestId("voto").count()).toBeGreaterThanOrEqual(7);
});

// O brief pede a linha do tempo "ordenada por data desconhecida ao final". Candidatura e o caso: a
// fonte publica o ANO e nao o dia, e inventar o dia seria publicar numero que a fonte nao da.
test("fato sem dia publicado fica no fim da linha do tempo", async ({ page }) => {
  await page.goto(`/politico/${ID_DEPUTADO}`);
  const tipos = await page.getByTestId("linha-do-tempo").getByTestId("fato")
    .evaluateAll((els) => els.map((e) => (e as HTMLElement).dataset.tipo ?? ""));
  expect(tipos).toContain("candidatura");
  expect(tipos.filter((t) => t !== "candidatura").length).toBeGreaterThan(0);
  const primeiraSemDia = tipos.indexOf("candidatura");
  const ultimaComDia = tipos.map((t, i) => (t === "candidatura" ? -1 : i)).reduce((a, b) => Math.max(a, b), -1);
  expect(primeiraSemDia).toBeGreaterThan(ultimaComDia);
});

// A COLUNA DA ORIENTACAO, UM MOTIVO POR VEZ. A rodada anterior tratava cinco mundos como dois e
// publicou "o partido nao orientou" em 2.906 votos de 613 pessoas nomeadas, onde o partido tinha
// ORIENTADO (liberou o voto) ou onde a pessoa presidiu a sessao. Cada motivo tem a sua linha na
// fixture, e cada assertiva olha a frase daquele voto, nao da pagina.
const MOTIVOS: [string, string, string][] = [
  // [votacao na fixture, trecho que a frase TEM de ter, trecho que ela NAO pode ter]
  ["PL 1234/2025", "Orientação do PP:", "não orientou"],
  ["MPV 1100/2026", "não tem nenhuma orientação de bancada no portal", "O partido não orientou"],
  ["PLP 7/2026", "O partido não orientou nesta votação", "orientou liberar"],
  ["PL 99/2026", "A orientação do PP nesta votação foi liberar o voto", "não orientou"],
  ["PEC 3/2026", "presidiu a votação (Artigo 17", "não orientou"],
  // a bancada que liberou e um BLOCO, e a frase tem de dizer isso
  ["PDL 12/2026", "A orientação do bloco Bl UniPpPsd... nesta votação foi liberar", "não orientou"],
  // os dois motivos valem: presidiu ganha, por decisao registrada na view
  ["MPV 1200/2026", "presidiu a votação (Artigo 17", "liberar o voto"],
];

for (const [votacao, temDeDizer, naoPodeDizer] of MOTIVOS) {
  test(`orientacao de "${votacao}": a frase e a do motivo, e nao a de outro`, async ({ page }) => {
    await page.goto(`/politico/${ID_DEPUTADO}`);
    const linha = page.getByTestId("fato").filter({ hasText: votacao });
    await expect(linha).toHaveCount(1);
    const celula = linha.getByTestId("orientacao-bancada");
    await expect(celula).toContainText(temDeDizer);
    await expect(celula).not.toContainText(naoPodeDizer);
  });
}

// O caso que reprovou a rodada anterior, isolado e com o nome dele: o partido ORIENTOU, e orientou
// liberar o voto. "Liberado" e fato sobre o partido, nao ausencia de dado, e a tela o nomeia.
test("bancada que orientou Liberado nao e lida como bancada que nao orientou", async ({ page }) => {
  await page.goto(`/politico/${ID_DEPUTADO}`);
  const liberado = page.getByTestId("fato").filter({ hasText: "PL 99/2026" });
  await expect(liberado.getByTestId("orientacao-bancada")).toContainText("liberar o voto");
  await expect(liberado.getByTestId("orientacao-bancada")).not.toContainText("não orientou");
  await expect(liberado.getByTestId("orientacao-bancada"))
    .not.toContainText("não tem nenhuma orientação");
});

// Ruling 126: TODA frase que nomeia quem orientou passa pela mesma funcao. A do `liberado` nao
// passava, e chamava de bancada da pessoa um nome de BLOCO truncado pela fonte, em 1.399 votos de
// 270 pessoas nomeadas (1.340 de bloco e 59 de federacao, dos 2.751 do motivo).
test("a frase do Liberado diz se a bancada e partido, federacao ou bloco", async ({ page }) => {
  await page.goto(`/politico/${ID_DEPUTADO}`);
  const doBloco = page.getByTestId("fato").filter({ hasText: "PDL 12/2026" });
  await expect(doBloco).toHaveCount(1);
  await expect(doBloco.getByTestId("orientacao-bancada")).toContainText("do bloco Bl UniPpPsd...");

  const doPartido = page.getByTestId("fato").filter({ hasText: "PL 99/2026" });
  await expect(doPartido.getByTestId("orientacao-bancada")).toContainText("do PP");
  await expect(doPartido.getByTestId("orientacao-bancada")).not.toContainText("do bloco");
});

// A ordem do `case` da view e decisao deliberada (quem presidiu NAO VOTOU, entao nao ha voto a
// comparar), e ate esta rodada nada a defendia: trocar a ordem passava com o portao verde, porque
// a fixture nao tinha o cruzamento. No dado real sao 2 votos; aqui e um, sintetico e declarado.
test("quem presidiu E tinha bancada liberando aparece como quem presidiu", async ({ page }) => {
  await page.goto(`/politico/${ID_DEPUTADO}`);
  const cruzamento = page.getByTestId("fato").filter({ hasText: "MPV 1200/2026" });
  await expect(cruzamento).toHaveCount(1);
  await expect(cruzamento.getByTestId("orientacao-bancada")).toContainText("presidiu a votação");
  await expect(cruzamento.getByTestId("orientacao-bancada")).not.toContainText("liberar o voto");
});

// "Votou: Artigo 17" contradizia, na mesma linha, a frase ao lado que diz que a pessoa nao votou:
// 716 votos de 37 pessoas nomeadas. `Artigo 17` e o codigo que a fonte grava no lugar do voto de
// quem preside, e nao um voto.
test("quem presidiu nao aparece como tendo votado Artigo 17", async ({ page }) => {
  await page.goto(`/politico/${ID_DEPUTADO}`);
  const presidiu = page.getByTestId("fato").filter({ hasText: "PEC 3/2026" });
  const rotulo = presidiu.getByTestId("voto-parlamentar");
  await expect(rotulo).toContainText("Presidiu a votação");
  await expect(rotulo).toContainText("não votou");
  await expect(rotulo).not.toContainText("Votou:");
  await expect(rotulo).not.toContainText("Artigo 17");
  // e o rotulo de quem votou de verdade continua dizendo o voto
  const votou = page.getByTestId("fato").filter({ hasText: "PL 1234/2025" });
  await expect(votou.getByTestId("voto-parlamentar")).toContainText("Votou:");
});

// URL QUE QUALQUER UM DIGITA. A rodada anterior respondia HTTP 200 a `/politico/<id gigante>`
// afirmando que o portal nao conseguia ler o banco e mandando rodar `migrate`, porque
// `Number.isInteger(1e20)` e `true` e o erro de bigint caia no ramo de "banco ilegivel": id
// invalido virando afirmacao operacional falsa. E `?pagina=1.2` dava HTTP 500.
const ROTAS_INVALIDAS = [
  "/politico/99999999999999999999",  // passa por Number.isInteger e estoura o bigint
  "/politico/9999999999999999999",   // 19 digitos: acima do bigint, e o regex antigo aceitava
  "/politico/9223372036854775808",   // bigint maximo + 1, com 19 digitos
  "/politico/1e3",                   // Number() aceita, e servia a MESMA pessoa da /politico/1000
  "/politico/0x3e8",                 // idem, em hexadecimal
  "/politico/1.2",
  "/politico/-1",
  "/politico/0",
  "/politico/abc",
];

for (const rota of ROTAS_INVALIDAS) {
  test(`rota invalida "${rota}" e 404, e nao afirmacao sobre o banco`, async ({ page }) => {
    const resposta = await page.goto(rota);
    expect(resposta?.status()).toBe(404);
    await expect(page.locator("body")).not.toContainText("não conseguiu ler o banco");
    await expect(page.locator("body")).not.toContainText("portal.cli migrate");
  });
}

const PAGINAS_INVALIDAS = ["1.2", "1e400", "99999999999999999999", "0", "-1", "abc", "100"];

for (const pagina of PAGINAS_INVALIDAS) {
  test(`?pagina=${pagina} e 404, e nao 500 nem "Mostrando 4951 a 2"`, async ({ page }) => {
    const resposta = await page.goto(`/politico/${ID_DEPUTADO}?pagina=${pagina}`);
    expect(resposta?.status()).toBe(404);
    await expect(page.locator("body")).not.toContainText("Mostrando");
  });
}

test("a rota valida continua respondendo, com e sem pagina", async ({ page }) => {
  expect((await page.goto(`/politico/${ID_DEPUTADO}`))?.status()).toBe(200);
  await expect(page.getByTestId("linha-do-tempo")).toBeVisible();
  expect((await page.goto(`/politico/${ID_DEPUTADO}?pagina=1`))?.status()).toBe(200);
  await expect(page.getByTestId("linha-do-tempo")).toBeVisible();
});

// A fixture tem de ser a que o teste pensa que e: id trocado sem nome trocado deixaria todos os
// testes acima verdes contra a pessoa errada.
test("a fixture e a que os ids declaram", async ({ page }) => {
  await page.goto(`/politico/${ID_DEPUTADO}`);
  await expect(page.getByRole("heading", { level: 1 })).toContainText(NOME_DEPUTADO);
  await page.goto(`/politico/${ID_SUPLENTE}`);
  await expect(page.getByRole("heading", { level: 1 })).toContainText(NOME_SUPLENTE);
});

// Regra 1: a tela nunca mostra taxa de presenca. O caso que proibe e 2 presencas em 2 sessoes
// SEGUIDAS: estrutura perfeita, taxa aparente de 100%, e nao diz nada sobre a pessoa.
test("presenca mostra as partes e nunca a taxa", async ({ page }) => {
  await page.goto(`/politico/${ID_DUAS_PRESENCAS}`);
  await expect(page.getByRole("heading", { level: 1 })).toContainText(NOME_DUAS_PRESENCAS);
  const presenca = page.getByTestId("presenca");
  await expect(presenca).toContainText("2 presenças");
  await expect(presenca).toContainText("período de 2 sessões");
  await expect(presenca).toContainText("de 5 no ano");
  await expect(presenca).not.toContainText("%");
  await expect(presenca).not.toContainText("100");
});

// Regra 1, o outro lado: 94 dos 648 deputados da legislatura 57 nao aparecem em nenhuma sessao de
// 2025 porque sao suplentes que nao assumiram. Quem nao tem linha na view nao pode ser acusado.
test("suplente sem registro nao e acusado de faltar", async ({ page }) => {
  await page.goto(`/politico/${ID_SUPLENTE}`);
  const presenca = page.getByTestId("presenca");
  await expect(presenca).toContainText("Não há registro de presença");
  await expect(presenca).not.toContainText("faltou");
  await expect(presenca).not.toContainText("0 de");
});

// Regra 3: o rotulo escolhido por posicao estava errado em 27% dos casos medidos (39 de 143
// grupos). O nome aparece sempre; o cargo, so quando `rotulo_verificado` e verdadeiro.
test("autoria mostra o nome sempre e o cargo so quando verificado", async ({ page }) => {
  await page.goto(`/politico/${ID_DEPUTADO}`);
  const verificada = page.getByTestId("fato").filter({ hasText: "PL 1234/2026" });
  await expect(verificada).toContainText("Deputado(a)");
  const naoVerificada = page.getByTestId("fato").filter({ hasText: "REQ 55/2026" });
  await expect(naoVerificada).toContainText("cargo não verificado");
  await expect(naoVerificada).not.toContainText("Senador(a)");
});

// Regra 5: consulta por pessoa_id sem filtrar `fundida_em` mostra a mesma pessoa duas vezes.
test("a linha absorvida nao vira um segundo resultado na busca", async ({ page }) => {
  await page.goto("/?q=ANDRADINA");
  await expect(page.getByTestId("resultado")).toHaveCount(1);
});

// Ruling 123: a busca nunca ensina que ausencia da lista e ausencia do portal. A fixture tem 55
// pessoas sinteticas com o mesmo sobrenome justamente para passar do corte de 50.
test("a busca que corta diz quantas ficaram de fora", async ({ page }) => {
  await page.goto("/?q=SINTETICA");
  await expect(page.getByTestId("resultado")).toHaveCount(50);
  const aviso = page.getByTestId("busca-cortada");
  await expect(aviso).toContainText("55 pessoas casam esta busca");
  await expect(aviso).toContainText("mostra as 50 primeiras");
  await expect(aviso).toContainText("não quer dizer que o portal não as tenha");
});

// E a busca que NAO corta nao pode inventar corte nenhum.
test("a busca que cabe inteira nao fala em corte", async ({ page }) => {
  await page.goto("/?q=ANDRADINA");
  await expect(page.getByTestId("busca-cortada")).toHaveCount(0);
});

// Achado 15: o rotulo do cargo na busca tem de concordar com o do perfil, e os dois saem da mesma
// funcao com o mesmo `sexo` da fonte.
test("o cargo na busca concorda com o cargo no perfil", async ({ page }) => {
  await page.goto("/?q=ANDRADINA");
  await expect(page.getByTestId("resultado").first()).toContainText("Deputada federal");
  await page.goto(`/politico/${ID_DEPUTADO}`);
  await expect(page.getByTestId("presenca")).toContainText("Deputada federal");
});

// Regra 5, do outro lado: quem abre o id da absorvida tem de chegar a pagina que tem os fatos, e
// os fatos dos dois sistemas estao numa pagina so.
test("perfil de fundida reune os dois sistemas, e a absorvida aponta para ela", async ({ page }) => {
  await page.goto(`/politico/${ID_DEPUTADO}`);
  const linhaDoTempo = page.getByTestId("fato");
  await expect(linhaDoTempo.filter({ hasText: "Deputada federal" }).first()).toBeVisible();
  await expect(linhaDoTempo.filter({ hasText: "Senadora" }).first()).toBeVisible();
  await page.goto(`/politico/${ID_ABSORVIDA}`);
  await expect(page.getByTestId("fundida")).toContainText("foi unificado");
  await page.getByTestId("fundida").getByRole("link").click();
  await expect(page).toHaveURL(new RegExp(`/politico/${ID_DEPUTADO}$`));
});

// Divida: atribuicao retirada nao pode desaparecer em silencio. Quem leu a candidatura ali ontem
// precisa saber que ela FOI RETIRADA, nao que nunca existiu.
test("atribuicao retirada e revisao pendente aparecem com a data", async ({ page }) => {
  await page.goto(`/politico/${ID_DEPUTADO}`);
  const retiradas = page.getByTestId("atribuicao-retirada");
  await expect(retiradas).toContainText("retirada em 20/10/2026");
  await expect(retiradas).toContainText("Em revisão desde 28/10/2026");
});

// fusao.py, assimetria 1: identificador `tse` humano na absorvida bloqueia a fusao para sempre, e
// nada avisava o revisor de que a decisao dele e o que esta bloqueando. Avisar e requisito desta
// tarefa, escrito no modulo que recusa.
test("par que nao se unifica avisa o revisor, com a razao", async ({ page }) => {
  await page.goto(`/politico/${ID_NAO_UNIFICA}`);
  const aviso = page.getByTestId("nao-unificado");
  await expect(aviso).toContainText("mesmo CPF");
  await expect(aviso).toContainText("decisão humana");
});

// O OUTRO LADO DO MESMO AVISO (achado 8): quem JA foi unificado nao pode aparecer como "outro
// registro com o mesmo CPF que nao esta unificado a este", que e o contrario do que aconteceu.
// A fixture tem o caso: decisao ATIVA apontando para a pessoa 2, que ja foi fundida na 1, com o
// mesmo cpf_hash. O filtro `fundida_em is null` da consulta e o que impede, e ele nao tinha teste.
test("quem ja foi unificado nao reaparece como par nao unificado", async ({ page }) => {
  await page.goto(`/politico/${ID_DEPUTADO}`);
  await expect(page.getByTestId("nao-unificado")).toHaveCount(0);
  // e a pagina continua sendo a dela, com os fatos: o filtro nao pode ter escondido a pessoa
  await expect(page.getByRole("heading", { level: 1 })).toContainText(NOME_DEPUTADO);
  expect(await page.getByTestId("fato").count()).toBeGreaterThanOrEqual(20);
});

// Achado 9: a protecao que `lib/db.ts` AFIRMA em comentario ("o portal so le, e quem garante e o
// banco") nao tinha teste nenhum, e tirar `default_transaction_read_only=on` do pool deixava o
// portao verde. A rota de prontidao publica o que o PROPRIO pool do portal ve.
test("a conexao do portal e somente leitura, e quem diz e o banco", async ({ request }) => {
  const resposta = await request.get("/pronto/banco");
  expect(resposta.status()).toBe(200);
  const corpo = await resposta.json();
  expect(corpo.somente_leitura).toBe("on");
  expect(Number(corpo.pessoas)).toBeGreaterThan(0);
});

// Regra 6: semaforo cinza onde a FONTE suprimiu. Nao e erro nosso e nao pode parecer erro nosso.
test("campo suprimido pela fonte aparece cinza, e nao como ausencia da pessoa", async ({ page }) => {
  await page.goto(`/politico/${ID_VEREADOR}`);
  const cand = page.getByTestId("fato").filter({ hasText: "2024" }).first();
  await expect(cand).toContainText("não foi possível consultar");
});

// A DIRECAO QUE FALTAVA, e foi ela que deixou passar o escopo errado: forcar `tem_cpf` e
// `tem_nascimento` para falso fazia TODA candidatura de TODA pessoa exibir as duas frases, e os
// dois mutantes sobreviveram com o portao verde. Candidatura COM o dado nao pode exibir frase de
// ausencia nenhuma.
test("candidatura com CPF e com nascimento nao exibe frase de ausencia", async ({ page }) => {
  await page.goto(`/politico/${ID_DEPUTADO}`);
  const com = page.getByTestId("fato").filter({ hasText: "Candidatura em 2022" });
  await expect(com).toHaveCount(1);
  await expect(com).not.toContainText("cruzamento por CPF");
  await expect(com).not.toContainText("não publicou data de nascimento");
});

// E o ESCOPO da frase e o da medicao: "nesta eleicao" so quando o ano inteiro esta sem CPF. Na
// fixture, 2024 tem uma candidatura so e ela nao tem CPF (ano inteiro), e 2022 tem uma com CPF e
// outra sem (por linha). Medido no banco de medicao: 1998 publicou CPF em 14.630 de 15.092
// linhas, e a frase forte saia la, na pagina de uma pessoa nomeada.
test("a frase do CPF diz o escopo que o dado sustenta", async ({ page }) => {
  await page.goto(`/politico/${ID_VEREADOR}`);
  const anoInteiro = page.getByTestId("fato").filter({ hasText: "Candidatura em 2024" });
  await expect(anoInteiro).toContainText("em nenhuma linha desta eleição");

  await page.goto(`/politico/${ID_DUAS_PRESENCAS}`);
  const soEstaLinha = page.getByTestId("fato").filter({ hasText: "Candidatura em 2022" });
  await expect(soEstaLinha).toHaveCount(1);
  await expect(soEstaLinha).toContainText("não publicou o CPF nesta candidatura");
  await expect(soEstaLinha).not.toContainText("desta eleição");
});

// Regra 7, e a divida da `freshness`: o rodape diz de quando e a copia que o NUCLEO usa, e nao so
// quando a coleta rodou, e mostra a fonte que esta caindo agora com a classe da excecao.
test("rodape separa a fonte que caiu, com a classe, e a copia que o nucleo usa", async ({ page }) => {
  await page.goto("/");
  const rodape = page.getByTestId("freshness");
  await expect(rodape).toContainText("tse_cdn");
  await expect(rodape).toContainText("FonteIndisponivel");
  await expect(rodape).toContainText("consulta_cand_2018");
  // COM HORA E MINUTO: so com a data, `max(dt_coleta)` e `min(dt_coleta)` formatam igual (as tres
  // coletas de tse_cdn da fixture sao do mesmo dia) e o mutante que inverte o sentido da view
  // passava com o portao verde. A mais nova e 22:30; a mais velha, 22:10.
  await expect(rodape).toContainText("o núcleo usa a cópia de 04/11/2026 22:30");
  await expect(rodape).not.toContainText("o núcleo usa a cópia de 04/11/2026 22:10");
});

// A DIVIDA DA `freshness` PROVADA NA TELA, e nao so na consulta: a fonte que coletou de novo sem
// a carga rodar tem de dizer que o que esta na tela ainda e a copia anterior. Na fixture,
// camara_arquivos tem copia valida de 06/11 07:00 e o nucleo usa a de 05/11 09:07.
test("coleta mais nova que a carga acende o alerta, e so nela", async ({ page }) => {
  await page.goto("/");
  const atrasado = page.getByTestId("nucleo-atrasado");
  await expect(atrasado).toHaveCount(1);
  await expect(atrasado).toContainText("ainda é a cópia anterior");
  const rodape = page.getByTestId("freshness");
  await expect(rodape).toContainText("atualizado em 06/11/2026 07:00");
  await expect(rodape).toContainText("o núcleo usa a cópia de 05/11/2026 09:07");
});
