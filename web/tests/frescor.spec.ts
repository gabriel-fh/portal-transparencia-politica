import { test, expect } from "@playwright/test";
import pg from "pg";

// A VIEW `vw_freshness_nucleo` CONFERIDA CONTRA UMA CONTA FEITA POR FORA DELA.
//
// Ela e a coluna que diz ao leitor de quando e a copia de que o numero na tela saiu, e nao tinha
// protecao nenhuma: trocar `max(dt_coleta)` por `min` (invertendo o sentido da view) passava nas
// duas suites, e apagar 14 das 16 tabelas da uniao tambem. Assertiva de tela que so confere "tem
// alguma data" nao mede o que nomeia.
//
// A defesa que funciona para view, e este projeto ja a usou na Tarefa 10, e comparar com uma
// IMPLEMENTACAO INDEPENDENTE do mesmo numero. Independente de verdade: a lista de tabelas sai do
// SCHEMA (toda coluna que aponta para `coleta`), e nao de uma copia da uniao da view, entao
// tabela de fato nova entra sozinha na conferencia e tabela removida da view reprova aqui.

const IDENTIFICADOR = /^[a-z_][a-z0-9_]*$/;

// `import()` e nao `import ... from`: o Playwright compila o spec para CommonJS, e um `require`
// de modulo ESM (.mjs) quebra na carga. O DSN continua com UMA definicao, a do harness.
async function dsn(): Promise<string> {
  const harness = await import("./fixture/preparar.mjs");
  return harness.dsnDoTeste();
}

test("vw_freshness_nucleo bate com a conta feita por fora da view", async () => {
  const cliente = new pg.Client({ connectionString: await dsn() });
  await cliente.connect();
  try {
    const colunas = await cliente.query<{ table_name: string; column_name: string }>(
      `select c.table_name, c.column_name
         from information_schema.columns c
         join information_schema.tables t
           on t.table_schema = c.table_schema and t.table_name = c.table_name
        where c.table_schema = 'public' and t.table_type = 'BASE TABLE'
          and c.column_name in ('coleta_id', 'nascimento_coleta_id')
        order by c.table_name, c.column_name`);

    // piso: o schema de hoje tem 16 colunas assim. Menos do que isso quer dizer que a consulta
    // acima deixou de achar o que ela procura, e a comparacao abaixo viraria tautologia.
    expect(colunas.rows.length).toBeGreaterThanOrEqual(16);

    const referenciadas = new Set<number>();
    for (const { table_name, column_name } of colunas.rows) {
      expect(table_name).toMatch(IDENTIFICADOR);
      expect(column_name).toMatch(IDENTIFICADOR);
      const linhas = await cliente.query<{ id: string }>(
        `select distinct ${column_name}::text as id from ${table_name} where ${column_name} is not null`);
      for (const l of linhas.rows) referenciadas.add(Number(l.id));
    }

    const coletas = await cliente.query<{ id: string; fonte: string; dt_coleta: Date }>(
      "select id::text, fonte, dt_coleta from coleta");
    const esperado = new Map<string, { maisNova: number; quantas: number }>();
    for (const k of coletas.rows) {
      if (!referenciadas.has(Number(k.id))) continue;
      const instante = new Date(k.dt_coleta).getTime();
      const atual = esperado.get(k.fonte);
      if (!atual) esperado.set(k.fonte, { maisNova: instante, quantas: 1 });
      else {
        atual.quantas += 1;
        if (instante > atual.maisNova) atual.maisNova = instante;
      }
    }

    // a fixture tem de ter o que comparar: duas fontes no nucleo, e ao menos uma com mais de uma
    // coleta, senao `max` e `min` dariam o mesmo numero e o teste nao distinguiria os dois
    expect(esperado.size).toBeGreaterThanOrEqual(2);
    expect([...esperado.values()].some((e) => e.quantas > 1)).toBe(true);

    const view = await cliente.query<{ fonte: string; copia_no_nucleo: Date; coletas_no_nucleo: string }>(
      "select fonte, copia_no_nucleo, coletas_no_nucleo::text from vw_freshness_nucleo order by fonte");

    expect(view.rows.length).toBe(esperado.size);
    for (const linha of view.rows) {
      const nosso = esperado.get(linha.fonte);
      expect(nosso, `a view publica a fonte ${linha.fonte}, que a conta por fora nao achou`).toBeTruthy();
      expect(new Date(linha.copia_no_nucleo).getTime(),
        `copia_no_nucleo de ${linha.fonte}`).toBe(nosso!.maisNova);
      expect(Number(linha.coletas_no_nucleo),
        `coletas_no_nucleo de ${linha.fonte}`).toBe(nosso!.quantas);
    }
  } finally {
    await cliente.end();
  }
});
