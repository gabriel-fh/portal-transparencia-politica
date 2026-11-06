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
  expect(await page.getByTestId("fato").count()).toBeGreaterThanOrEqual(16);
  expect(await page.getByTestId("voto").count()).toBeGreaterThanOrEqual(5);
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

// Votacao sem orientacao aplicada nao some da linha do tempo, e a tela distingue OS DOIS MUNDOS.
// Medido no banco de medicao: 197.230 dos 295.468 votos estao em votacao sem orientacao nenhuma
// no portal, entao tratar os dois como "a bancada nao orientou" publicaria, em 67% das linhas,
// uma afirmacao sobre o partido de uma pessoa nomeada a partir de uma lacuna nossa.
test("sem orientacao aplicada, a tela diz de quem e a lacuna", async ({ page }) => {
  await page.goto(`/politico/${ID_DEPUTADO}`);

  const semNenhuma = page.getByTestId("fato").filter({ hasText: "MPV 1100/2026" });
  await expect(semNenhuma).toHaveCount(1);
  await expect(semNenhuma.getByTestId("orientacao-bancada"))
    .toContainText("não tem nenhuma orientação de bancada no portal");

  const deOutraBancada = page.getByTestId("fato").filter({ hasText: "PLP 7/2026" });
  await expect(deOutraBancada).toHaveCount(1);
  await expect(deOutraBancada.getByTestId("orientacao-bancada"))
    .toContainText("O partido não orientou nesta votação");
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

// Regra 6: semaforo cinza onde a FONTE suprimiu. Nao e erro nosso e nao pode parecer erro nosso.
test("campo suprimido pela fonte aparece cinza, e nao como ausencia da pessoa", async ({ page }) => {
  await page.goto(`/politico/${ID_VEREADOR}`);
  const cand = page.getByTestId("fato").filter({ hasText: "2024" }).first();
  await expect(cand).toContainText("não foi possível consultar");
});

// Regra 7, e a divida da `freshness`: o rodape diz de quando e a copia que o NUCLEO usa, e nao so
// quando a coleta rodou, e mostra a fonte que esta caindo agora com a classe da excecao.
test("rodape separa a fonte que caiu, com a classe, e a copia que o nucleo usa", async ({ page }) => {
  await page.goto("/");
  const rodape = page.getByTestId("freshness");
  await expect(rodape).toContainText("tse_cdn");
  await expect(rodape).toContainText("FonteIndisponivel");
  await expect(rodape).toContainText("consulta_cand_2018");
  await expect(rodape).toContainText("o núcleo usa a cópia de 04/11/2026");
});
