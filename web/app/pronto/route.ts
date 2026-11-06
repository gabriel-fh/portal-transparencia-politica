export const dynamic = "force-dynamic";

// Prontidao do PROCESSO: o servidor subiu e responde. Nao toca no banco, de proposito.
//
// O Playwright sobe o `webServer` e espera esta rota ANTES de rodar o `globalSetup`, que e quem
// cria e semeia o banco do gate (medido em 2026-11-06: com o banco ausente, uma prontidao que
// consultasse o banco nunca respondia 200 e o gate morria no timeout, sem rodar teste nenhum). A
// prontidao do BANCO esta em /pronto/banco, e e o `globalSetup` quem a espera, depois de semear.
export async function GET() {
  return Response.json({ pronto: true });
}
