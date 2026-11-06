// Prepara o banco do gate: cria, migra e semeia. Nenhuma rede, nenhum banco de medicao.
//
// Ruling 119: o teste do Playwright nao pode depender do `portal_med11` nem de rede, porque o gate
// tem de rodar numa maquina limpa. Entao ele cria o proprio banco, aplica as migracoes com o
// `python -m portal.cli migrate` do repositorio (a MESMA porta que o operador usa, e nao um atalho
// de DDL que poderia divergir dela) e semeia `fixture.sql`.
//
// Roda tambem fora do Playwright, para olhar a tela com a fixture:
//   node tests/fixture/preparar.mjs
import { execFileSync } from "node:child_process";
import { readFileSync, existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import pg from "pg";

const AQUI = dirname(fileURLToPath(import.meta.url));
const RAIZ = resolve(AQUI, "..", "..", "..");

// O banco do gate. Separado por agente pela mesma razao que o `PORTAL_TEST_SUFIXO` da suite Python:
// dois agentes recriando o MESMO banco derrubam a conexao um do outro no meio da rodada.
export const BANCO = process.env.PORTAL_WEB_TEST_DB ?? "portal_web_test";
const DSN_ADMIN = process.env.PORTAL_PG_DSN ?? "postgresql://portal:portal@localhost:5432/portal";

export function dsnDoTeste() {
  const url = new URL(DSN_ADMIN);
  url.pathname = "/" + BANCO;
  return url.toString();
}

function python() {
  if (process.env.PORTAL_PYTHON) return process.env.PORTAL_PYTHON;
  const doVenv = join(RAIZ, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  return existsSync(doVenv) ? doVenv : "python";
}

/** Mascara a senha do DSN: ele vai para a saida do gate, que e lida e colada. */
function semSenha(dsn) {
  return dsn.replace(/:[^:@/]*@/, ":***@");
}

/** Conecta dizendo O QUE FALTA quando nao consegue.
 *
 *  Com o Postgres inalcancavel, a rodada inteira imprimia uma linha para o humano, `AggregateError:`,
 *  e saia 1: zero testes, nenhuma contagem, nenhum DSN, nenhum host, nenhum "suba o Postgres".
 *  Nao e falso-verde, mas falha que nao se explica custa a mesma meia hora toda vez. */
async function conectar(dsn, oQueE) {
  const cliente = new pg.Client({ connectionString: dsn });
  try {
    await cliente.connect();
    return cliente;
  } catch (erro) {
    const url = new URL(dsn);
    // AggregateError (um erro por endereco resolvido, IPv6 e IPv4) tem `message` VAZIA: era
    // literalmente isso que o gate imprimia, `AggregateError:` e nada depois. A causa util esta
    // dentro, em `.errors`.
    const causa = Array.isArray(erro?.errors) && erro.errors.length
      ? erro.errors.map((e) => e?.message ?? String(e)).join("; ")
      : (erro?.message || String(erro));
    const linhas = [
      `nao consegui falar com o Postgres para ${oQueE}.`,
      `  DSN:   ${semSenha(dsn)}`,
      `  host:  ${url.hostname}   porta: ${url.port || 5432}   banco: ${url.pathname.slice(1)}`,
      `  causa: ${causa}`,
      `  Neste repositorio o Postgres sobe com: docker compose up -d`,
      `  Para apontar para outro servidor, defina PORTAL_PG_DSN.`,
    ];
    throw new Error(linhas.join("\n"), { cause: erro });
  }
}

export async function prepararBanco() {
  const admin = await conectar(DSN_ADMIN, "criar o banco do gate");
  try {
    // `with (force)` desconecta quem estiver preso ao banco antigo: sem isso, um servidor Next de
    // uma rodada anterior segura a conexao e o drop fica esperando para sempre.
    await admin.query(`drop database if exists "${BANCO}" with (force)`);
    await admin.query(`create database "${BANCO}"`);
  } finally {
    await admin.end();
  }

  // As migracoes, pelo cli do repositorio. `-I` isola o interpretador de modulo plantado no
  // diretorio corrente; o pacote vem do venv, que instala `portal` em modo editavel.
  const saida = execFileSync(python(), ["-I", "-m", "portal.cli", "migrate"], {
    cwd: RAIZ,
    env: { ...process.env, PORTAL_PG_DSN: dsnDoTeste(), PYTHONIOENCODING: "utf-8" },
    encoding: "utf-8",
  });
  // A CONTAGEM, nao o codigo de saida: um `migrate` que nao aplicou nada sai 0 do mesmo jeito, e o
  // banco acabou de ser criado, entao zero migracao aqui significa que nada rodou.
  const aplicadas = Number(saida.match(/^(\d+) migracao/m)?.[1] ?? 0);
  if (aplicadas < 1) {
    throw new Error(`migrate nao aplicou migracao nenhuma em banco recem-criado; saida: ${JSON.stringify(saida)}`);
  }

  const banco = await conectar(dsnDoTeste(), "semear a fixture");
  try {
    await banco.query(readFileSync(join(AQUI, "fixture.sql"), "utf-8"));
    // O gate prova que semeou, e nao que o arquivo rodou sem erro: fixture vazia faria todo teste
    // de conteudo falhar longe daqui, com mensagem que nao aponta para a causa.
    const { rows } = await banco.query(
      "select (select count(*) from pessoa) as pessoas, (select count(*) from voto) as votos, " +
      "(select count(*) from presenca) as presencas, (select count(*) from coleta) as coletas");
    const n = rows[0];
    if (Number(n.pessoas) < 7 || Number(n.votos) < 5 || Number(n.presencas) < 8) {
      throw new Error(`fixture incompleta: ${JSON.stringify(n)}`);
    }
    return { dsn: dsnDoTeste(), contagem: n, migrate: saida.trim() };
  } finally {
    await banco.end();
  }
}

if (process.argv[1] && import.meta.url.endsWith(process.argv[1].replace(/\\/g, "/"))) {
  const r = await prepararBanco();
  console.log(r.migrate);
  console.log(`banco ${BANCO} semeado:`, r.contagem);
}
