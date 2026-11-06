// Antes de qualquer teste: o banco do gate e criado, migrado e semeado (Ruling 119).
//
// A ORDEM IMPORTA E FOI MEDIDA. O Playwright sobe o `webServer` e espera a url dele ANTES de
// chamar este arquivo. Entao o servidor ja esta de pe quando o banco ainda nao existe, e o
// `drop database ... with (force)` logo abaixo derruba as conexoes ociosas que ele tiver aberto.
// Duas consequencias, e as duas estao tratadas:
//   1. a prontidao que o `webServer` espera (/pronto) NAO pode consultar o banco, senao o gate
//      morre no timeout numa maquina limpa, sem rodar teste nenhum (medido em 2026-11-06: 25s de
//      espera, zero testes, e a rodada anterior so tinha passado porque um comando manual havia
//      deixado o banco no disco);
//   2. quem espera o banco e este arquivo, DEPOIS de semear, por /pronto/banco, que so responde
//      200 quando o servidor consegue ler o banco semeado. Isso tambem prova que o pool dele
//      reconectou depois do drop.
import { prepararBanco } from "./fixture/preparar.mjs";

const PORTA = Number(process.env.PORTAL_WEB_PORT ?? 3100);
const ESPERA_MAXIMA_MS = 60_000;

async function esperarOServidorLerOBanco() {
  const limite = Date.now() + ESPERA_MAXIMA_MS;
  let ultimo = "sem resposta";
  while (Date.now() < limite) {
    try {
      const r = await fetch(`http://127.0.0.1:${PORTA}/pronto/banco`);
      const corpo = await r.json();
      if (r.ok && corpo.pronto) return corpo;
      ultimo = JSON.stringify(corpo);
    } catch (erro) {
      ultimo = String(erro);
    }
    await new Promise((p) => setTimeout(p, 250));
  }
  throw new Error(
    `o servidor nao conseguiu ler o banco semeado em ${ESPERA_MAXIMA_MS}ms; ultima resposta: ${ultimo}`);
}

export default async function globalSetup() {
  const { dsn, contagem } = await prepararBanco();
  const visto = await esperarOServidorLerOBanco();
  // Imprime o que semeou E o que o servidor viu: contagem na saida e o que distingue "o gate
  // rodou" de "o gate passou porque nao havia nada para olhar".
  console.log(`fixture semeada em ${dsn.replace(/:[^:@/]*@/, ":***@")}:`, contagem);
  console.log("o servidor do gate le este banco:", visto);
}
