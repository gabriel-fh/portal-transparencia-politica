import Link from "next/link";
import { LIMITE_DA_BUSCA, buscar, quantasPessoas } from "@/lib/queries";
import { cargo, numero } from "@/lib/texto";
import BancoIlegivel from "./banco-ilegivel";

// Server component: le o Postgres direto, sem rota de API no meio.
// `force-dynamic` porque a pagina e uma consulta ao banco, e nao um documento: com o padrao de
// cache do Next ela seria renderizada no build e o leitor veria a copia daquele instante para
// sempre, o que contradiz o rodape que diz de quando e o dado.
export const dynamic = "force-dynamic";

export default async function Busca({
  searchParams,
}: {
  searchParams: Promise<{ q?: string }>;
}) {
  const { q } = await searchParams;
  const termo = (q ?? "").trim();

  // Banco que o portal nao consegue ler NAO pode virar pagina de erro do framework: a primeira
  // tela que um operador ve, num banco recem-criado, tem de dizer o que fazer. Medido em
  // 2026-11-06: sem este ramo a rota devolvia 500 com rastro de pilha, e a instrucao util
  // (`migrate`) nao aparecia em lugar nenhum da tela.
  let achados: Awaited<ReturnType<typeof buscar>> = { resultados: [], total: 0, cortou: false };
  let total = 0;
  let semBanco: unknown = null;
  try {
    if (termo.length >= 2) achados = await buscar(termo);
    total = await quantasPessoas();
  } catch (erro) {
    // o ERRO inteiro, e nao so a mensagem: o `code` do Postgres e o que distingue banco
    // inexistente (3D000) de tabela inexistente (42P01), e cada um tem um comando diferente
    semBanco = erro;
  }

  return (
    <>
      <h1>Quem você procura?</h1>
      {semBanco ? (
        <p className="sub">O portal não conseguiu ler o banco.</p>
      ) : (
        <p className="sub">
          Busca por nome civil, nome de urna e grafias alternativas.{" "}
          {numero(total, "pessoa", "pessoas")} no portal.
        </p>
      )}

      <form className="busca" action="/" method="get">
        <input
          type="search"
          name="q"
          defaultValue={termo}
          placeholder="nome do parlamentar"
          aria-label="nome do parlamentar"
        />
        <button type="submit">Buscar</button>
      </form>

      {semBanco && <BancoIlegivel erro={semBanco} />}

      {!semBanco && termo.length === 0 && total === 0 && (
        <p className="aviso">
          O schema existe e não há nenhuma pessoa carregada. O comando{" "}
          <code>python -m portal.cli freshness</code> diz o que o portal já sabe e o que falta, e
          nomeia o próximo comando a rodar.
        </p>
      )}

      {termo.length > 0 && termo.length < 2 && (
        <p className="nota">Digite ao menos duas letras.</p>
      )}

      {termo.length >= 2 && achados.resultados.length === 0 && (
        <p className="nota">
          Nenhuma pessoa com esse nome. Isso não quer dizer que ela não exista: quer dizer que não
          está no que o portal coletou até agora, e o rodapé diz de quando é cada fonte.
        </p>
      )}

      {/* O CORTE E DITO. Sem esta linha, a lista de 50 em ordem alfabetica ensina o leitor a
          concluir que o portal nao tem uma pessoa que ele tem, e a frase de zero resultado logo
          acima ensina exatamente essa leitura. Medido: "SILVA" casa 509 pessoas no banco de
          medicao, e a tela mostrava 50 comecando em "Abilio Santana", sem uma palavra. */}
      {achados.cortou && (
        <p className="aviso" data-testid="busca-cortada">
          {numero(achados.total, "pessoa casa", "pessoas casam")} esta busca, e esta página mostra
          as {LIMITE_DA_BUSCA} primeiras em ordem alfabética. As outras{" "}
          {achados.total - LIMITE_DA_BUSCA} não estão aqui, e isso não quer dizer que o portal não
          as tenha: escreva mais do nome para estreitar a busca.
        </p>
      )}

      <ul className="lista">
        {achados.resultados.map((r) => (
          <li key={r.id} data-testid="resultado">
            <Link href={`/politico/${r.id}`}>{r.nome_urna ?? r.nome_civil}</Link>
            {r.nome_urna && r.nome_urna !== r.nome_civil && (
              <div className="nota">nome civil: {r.nome_civil}</div>
            )}
            <div className="nota">
              {r.cargos
                ? r.cargos.split(", ").map((c) => cargo(c, r.sexo)).join(", ")
                : "sem mandato carregado"}
              {r.ufs ? ` (${r.ufs})` : ""}
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}
