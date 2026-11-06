import Link from "next/link";
import { buscar, quantasPessoas } from "@/lib/queries";
import { cargo } from "@/lib/texto";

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
  const resultados = termo.length >= 2 ? await buscar(termo) : [];
  const total = await quantasPessoas();

  return (
    <>
      <h1>Quem você procura?</h1>
      <p className="sub">
        Busca por nome civil, nome de urna e grafias alternativas. {total} pessoa(s) no portal.
      </p>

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

      {termo.length === 0 && total === 0 && (
        <p className="aviso">
          O portal não tem nenhuma pessoa carregada. O comando{" "}
          <code>python -m portal.cli freshness</code> diz, por fonte, o que já foi coletado, o que
          está quebrado agora e qual lacuna é acionável.
        </p>
      )}

      {termo.length > 0 && termo.length < 2 && (
        <p className="nota">Digite ao menos duas letras.</p>
      )}

      {termo.length >= 2 && resultados.length === 0 && (
        <p className="nota">
          Nenhuma pessoa com esse nome. Isso não quer dizer que ela não exista: quer dizer que não
          está no que o portal coletou até agora, e o rodapé diz de quando é cada fonte.
        </p>
      )}

      <ul className="lista">
        {resultados.map((r) => (
          <li key={r.id} data-testid="resultado">
            <Link href={`/politico/${r.id}`}>{r.nome_urna ?? r.nome_civil}</Link>
            {r.nome_urna && r.nome_urna !== r.nome_civil && (
              <div className="nota">nome civil: {r.nome_civil}</div>
            )}
            <div className="nota">
              {r.cargos
                ? r.cargos.split(", ").map((c) => cargo(c)).join(", ")
                : "sem mandato carregado"}
              {r.ufs ? ` (${r.ufs})` : ""}
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}
