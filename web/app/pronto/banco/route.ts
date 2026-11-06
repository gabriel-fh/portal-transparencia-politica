import { consultarUm } from "@/lib/db";

export const dynamic = "force-dynamic";

// Prontidao do BANCO, pelos olhos do servidor: 200 so quando ele consegue LER o banco que lhe
// apontaram e ha gente la dentro. O `globalSetup` espera por esta rota depois de semear, e e ela
// que prova duas coisas que o teste assumiria calado:
//   1. que o servidor esta lendo o banco semeado, e nao outro;
//   2. que o pool reconectou depois do `drop database ... with (force)` do semeador, que derruba
//      as conexoes ociosas que o servidor ja tinha aberto (medido: FATAL 57P01 na saida dele).
export async function GET() {
  try {
    const n = await consultarUm<{ pessoas: string; coletas: string }>(
      "select (select count(*) from pessoa)::text as pessoas, (select count(*) from coleta)::text as coletas");
    const pessoas = Number(n?.pessoas ?? 0);
    if (pessoas === 0) {
      return Response.json({ pronto: false, motivo: "banco sem pessoa", ...n }, { status: 503 });
    }
    return Response.json({ pronto: true, ...n });
  } catch (erro) {
    return Response.json(
      { pronto: false, erro: erro instanceof Error ? erro.message : String(erro) },
      { status: 503 },
    );
  }
}
