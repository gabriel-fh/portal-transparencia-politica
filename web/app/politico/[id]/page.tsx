import Link from "next/link";
import { notFound } from "next/navigation";
import {
  absorvidas, atribuicoesSemEvidencia, cargosDaPessoa, linhaDoTempo, paresNaoUnificados,
  pessoa, presencaPorAno, quantosFatos, sistemasDaPessoa,
} from "@/lib/queries";
import { CARGOS_COM_PRESENCA, cargo, linhaDePresenca, numero } from "@/lib/texto";
import BancoIlegivel from "../../banco-ilegivel";
import ItemDoFato from "./fato";

export const dynamic = "force-dynamic";

const POR_PAGINA = 50;

export default async function Perfil({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ pagina?: string }>;
}) {
  const { id } = await params;
  // A GUARDA E SOBRE A STRING DA ROTA, nao sobre o Number dela, e isso nao e preciosismo:
  // `Number.isInteger(1e20)` e `true`, entao a guarda anterior deixava passar
  // `/politico/99999999999999999999`, o Postgres recusava o bigint, e o ramo de "banco ilegivel"
  // publicava HTTP 200 dizendo que o portal nao consegue ler o banco e mandando rodar `migrate`:
  // id invalido virando afirmacao operacional falsa. E `Number()` aceita `1e3` e `0x3e8`, entao
  // tres enderecos diferentes serviam a MESMA pessoa nomeada, que num portal publico sobre gente
  // nomeada deveria ter um endereco so. Id fora do formato e 404, que e a resposta certa.
  // TETO DE 18 DIGITOS, e o teto importa: `bigint` vai ate 9223372036854775807, que tem 19, entao
  // um regex de ate 19 digitos deixava passar `9999999999999999999` e `9223372036854775808`. O
  // Postgres recusava com `22003`, o ramo de "banco ilegivel" pegava, e a tela dizia que o portal
  // nao conseguiu falar com o servidor Postgres enquanto o rodape da MESMA pagina renderizava dado
  // vindo dele. Com 18 digitos o maior id aceito e 999.999.999.999.999.999, folgado para qualquer
  // id que este projeto venha a ter, e nada fora da faixa do bigint chega ao banco.
  if (!/^[1-9][0-9]{0,17}$/.test(id)) notFound();
  const numeroId = Number(id);

  // Banco ilegivel aqui diz a mesma coisa que na busca, e pela mesma razao: a pagina de erro do
  // framework nao conta ao leitor o que aconteceu nem o que fazer. `notFound()` fica separado de
  // proposito, porque "esta pessoa nao existe" e resposta, e "nao consegui ler o banco" nao e.
  let p;
  try {
    p = await pessoa(numeroId);
  } catch (erro) {
    return <BancoIlegivel erro={erro} />;
  }
  if (!p) notFound();

  // `?pagina` TAMBEM e string de URL, e tambem precisa da guarda antes de virar parametro de
  // consulta: `?pagina=1.2` virava offset fracionario e dava HTTP 500 (`invalid input syntax for
  // type bigint`), `?pagina=1e400` virava Infinity, e `?pagina=100` num perfil de 2 fatos
  // imprimia "Mostrando 4951 a 2" com a lista vazia. Pagina fora da faixa e 404: a pagina 100 de
  // um perfil de duas linhas nao existe, e fingir que existe e pior do que dizer que nao.
  const paginaCrua = (await searchParams).pagina;
  if (paginaCrua !== undefined && !/^[1-9][0-9]{0,8}$/.test(paginaCrua)) notFound();
  const pagina = paginaCrua === undefined ? 1 : Number(paginaCrua);

  // O `Promise.all` fica DENTRO do try: ele estava fora, entao qualquer erro de banco aqui subia
  // para a pagina de erro do framework, que era exatamente a familia que o try existia para pegar.
  let sistemas, fundidas, presencas, cargos, fatos, contagem, retiradas, pares;
  try {
    [sistemas, fundidas, presencas, cargos, fatos, contagem, retiradas, pares] =
      await Promise.all([
        sistemasDaPessoa(p.id),
        absorvidas(p.id),
        presencaPorAno(p.id),
        cargosDaPessoa(p.id),
        linhaDoTempo(p.id, POR_PAGINA, (pagina - 1) * POR_PAGINA),
        quantosFatos(p.id),
        atribuicoesSemEvidencia(p.id),
        paresNaoUnificados(p.id),
      ]);
  } catch (erro) {
    return <BancoIlegivel erro={erro} />;
  }

  const ultimaPagina = Math.max(1, Math.ceil(contagem.total / POR_PAGINA));
  if (pagina > ultimaPagina) notFound();
  const primeiro = (pagina - 1) * POR_PAGINA + 1;
  const ultimo = Math.min(pagina * POR_PAGINA, contagem.total);
  const temMais = pagina < ultimaPagina;

  return (
    <>
      <h1>{p.nome_urna ?? p.nome_civil}</h1>
      {p.nome_urna && p.nome_urna !== p.nome_civil && (
        <p className="sub">Nome civil: {p.nome_civil}</p>
      )}

      {/* A linha absorvida continua existindo, de proposito: todo ponteiro externo para ela segue
          valido. Quem chega por um deles tem de saber para onde os fatos foram. */}
      {p.fundida_em && (
        <div className="aviso" data-testid="fundida">
          Este registro foi unificado com o de{" "}
          <Link href={`/politico/${p.fundida_em}`}>{p.nome_da_mantida}</Link>, que é a mesma pessoa.
          A linha não foi apagada: os fatos estão na outra página, e o que moveu ficou registrado.
        </div>
      )}

      {fundidas.length > 0 && (
        <p className="nota">
          Esta página reúne {fundidas.length + 1} registros da mesma pessoa, unificados por{" "}
          {fundidas.map((f) => f.evidencia).join(", ")} em{" "}
          {fundidas.map((f) => `${f.em} UTC`).join(", ")}. Sistemas:{" "}
          {sistemas.map((s) => `${s.sistema} ${s.id_externo}`).join("; ") || "nenhum"}.
        </p>
      )}
      {fundidas.length === 0 && sistemas.length > 0 && (
        <p className="nota">
          Identificadores: {sistemas.map((s) => `${s.sistema} ${s.id_externo}`).join("; ")}.
        </p>
      )}

      <div className="fato" data-testid="fato" data-tipo="identidade">
        <div className="quando">cadastro</div>
        <div className="corpo">
          <p className="par">
            {p.nascimento ? (
              <>
                Nascimento: {p.nascimento}
                {p.municipio_nasc || p.uf_nascimento
                  ? `, ${[p.municipio_nasc, p.uf_nascimento].filter(Boolean).join(", ")}`
                  : ""}
              </>
            ) : (
              // Medido: 885 das 7.970 pessoas da Camara estao sem data de nascimento, e sem ela a
              // resolucao de identidade nao casa a pessoa automaticamente. E ausencia na fonte.
              <span className="cinza">
                data de nascimento: a fonte não publicou, e sem ela esta pessoa não casa
                automaticamente com registros de outros sistemas
              </span>
            )}
          </p>
          <a
            className="fonte"
            data-testid="fonte"
            href={p.nascimento_fonte_url}
            target="_blank"
            rel="noreferrer"
          >
            fonte: cópia de {p.nascimento_fonte_em} UTC
          </a>
        </div>
      </div>

      {/* fusao.py, assimetria 1: o aviso que o modulo diz ser requisito desta tarefa. */}
      {pares.length > 0 && (
        <div className="aviso" data-testid="nao-unificado">
          <strong>Há outro registro com o mesmo CPF que não está unificado a este.</strong>
          <ul className="lista">
            {pares.map((x) => (
              <li key={x.outra_pessoa}>
                <Link href={`/politico/${x.outra_pessoa}`}>{x.outro_nome}</Link> prova o mesmo
                cpf_hash que esta pessoa, por decisão ativa dos dois lados.{" "}
                {x.revisor ? (
                  <>
                    A unificação não acontece porque o identificador <code>{x.sistema_humano}</code>{" "}
                    daquele registro foi decidido por {x.revisor} em {x.revisado_em} UTC, e a fusão
                    não desfaz decisão humana. Quem decidiu precisa rever aquela decisão para que os
                    dois virem uma pessoa só.
                  </>
                ) : (
                  <>
                    Os fatos continuam em duas páginas até que a unificação rode, ou até que alguém
                    decida que não são a mesma pessoa.
                  </>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* ---------------------------------------------------------------------------------- */}
      <h2>Presença</h2>
      <section data-testid="presenca">
        {/* a nota explica o que a secao mostra, entao ela so existe quando ha o que mostrar: em
            perfil sem mandato nenhum (1.347 pessoas nao fundidas do banco de medicao tem fato e
            nenhum mandato) ela afirmava sobre uma secao vazia */}
        {cargos.length > 0 && (
          <p className="nota">
            A fonte lista só quem esteve presente: não existe registro de ausência, e por isso esta
            página não publica taxa de presença. As partes aparecem inteiras, para serem lidas nas
            duas direções.
          </p>
        )}

        {cargos.length === 0 && (
          <p>Sem mandato carregado: não há cargo para o qual consultar presença.</p>
        )}

        {cargos.map((c) =>
          CARGOS_COM_PRESENCA.has(c.cargo) ? (
            <div key={c.cargo}>
              <h3>{cargo(c.cargo, p.sexo)}</h3>
              {presencas.length === 0 ? (
                <p>
                  {/* A palavra "faltou" nao aparece em lugar nenhum desta tela, nem dentro de uma
                      frase que a nega: a fonte lista so presentes, entao o portal nao tem como
                      sustentar essa palavra sobre ninguem, e um teste a proibe. */}
                  Não há registro de presença em Sessão Deliberativa do Plenário para esta pessoa.
                  O dado não distingue ausência de nunca ter estado em exercício: a fonte não
                  publica a janela de exercício, e quem nunca registrou presença não tem linha.
                  Suplente que não assumiu cai exatamente aqui (94 dos 648 deputados da legislatura
                  57, em 2025).
                </p>
              ) : (
                <ul className="lista">
                  {presencas.map((a) => (
                    <li key={a.ano} className="fato" data-testid="fato" data-tipo="presenca-ano">
                      <div className="quando">{a.ano}</div>
                      <div className="corpo">
                        <p className="titulo">{linhaDePresenca(a)}</p>
                        <p className="par">
                          Primeira em {a.primeira}, última em {a.ultima}. Maior intervalo sem
                          presença entre duas presenças:{" "}
                          {numero(a.maior_intervalo_sem_presenca, "sessão", "sessões")}.
                        </p>
                        <p className="nota">
                          Sessões Deliberativas do Plenário, não canceladas e com lista de presença.
                          Reunião de comissão não entra: a fonte não publica quem é membro, então
                          não existe denominador para ela.
                          {a.copias > 1 && ` A fonte foi copiada ${a.copias} vezes neste ano; o link é da cópia mais recente.`}
                        </p>
                        <a
                          className="fonte"
                          data-testid="fonte"
                          href={a.fonte_url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          fonte: cópia de {a.fonte_em} UTC
                        </a>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ) : (
            <div key={c.cargo}>
              <h3>{cargo(c.cargo, p.sexo)}</h3>
              <p>
                Presença não existe para este cargo: nenhuma fonte deste portal publica presença de{" "}
                {cargo(c.cargo, p.sexo).toLowerCase()}. Não é que a pessoa tenha comparecido a
                nenhuma sessão: é que o dado não existe para este cargo.
              </p>
            </div>
          ),
        )}
      </section>

      {/* ---------------------------------------------------------------------------------- */}
      {retiradas.length > 0 && (
        <>
          <h2>Atribuições que saíram desta página</h2>
          <div data-testid="atribuicao-retirada">
            <p className="nota">
              Estas candidaturas já apareceram aqui e não aparecem mais. Some sem aviso seria pior
              do que nunca ter aparecido: quem leu ontem precisa saber o que mudou.
            </p>
            <ul className="lista">
              {retiradas.map((r, i) => (
                <li key={i} data-testid="fato" data-tipo="atribuicao">
                  <p className="titulo">
                    {r.ano}: {cargo(r.cargo, p.sexo)}
                    {r.uf ? ` por ${[r.municipio, r.uf].filter(Boolean).join(", ")}` : ""}
                    {r.partido ? `, ${r.partido}` : ""}
                  </p>
                  {r.estado === "recusada" ? (
                    <p className="par">
                      Atribuição <strong>retirada em {r.desde ?? "data não registrada"}</strong>{" "}
                      {r.revisor ? `por ${r.revisor}` : ""}: uma pessoa revisou e afirmou que esta
                      candidatura não é desta pessoa. Ela não volta a ser proposta.
                    </p>
                  ) : (
                    <p className="par">
                      <strong>Em revisão desde {r.desde ?? "data não registrada"}</strong>: a
                      evidência que ligava esta candidatura a esta pessoa deixou de confirmar numa
                      recarga, e o par voltou para a fila. Enquanto isso, a candidatura não é
                      atribuída a ninguém.
                    </p>
                  )}
                  <a
                    className="fonte"
                    data-testid="fonte"
                    href={r.fonte_url}
                    target="_blank"
                    rel="noreferrer"
                  >
                    fonte: cópia de {r.fonte_em} UTC
                  </a>
                </li>
              ))}
            </ul>
          </div>
        </>
      )}

      {/* ---------------------------------------------------------------------------------- */}
      <h2>Linha do tempo</h2>
      {contagem.total === 0 ? (
        <p>
          Nenhum fato carregado para esta pessoa. O rodapé diz de quando é cada fonte e o que está
          quebrado agora.
        </p>
      ) : (
        <>
          <p className="nota">
            {numero(contagem.total, "fato", "fatos")}: {Object.entries(contagem.porTipo)
              .map(([t, n]) => `${n} de ${t}`)
              .join(", ")}
            . Mostrando {primeiro} a {ultimo}, do mais recente para o mais antigo, com o que a fonte
            publica sem dia no fim.
          </p>
          {/* mesma regra: a nota fala de voto, entao so sai quando ha voto nesta pagina */}
          {(contagem.porTipo.voto ?? 0) > 0 && (
            <p className="nota">
              Voto e orientação da bancada aparecem lado a lado, sem rótulo de fidelidade:
              abstenção e votação presidida não contam como voto contra, e essa comparação é do
              leitor, não do portal.
            </p>
          )}
          <ul className="lista" data-testid="linha-do-tempo">
            {fatos.map((f, i) => (
              <ItemDoFato key={`${f.tipo}-${i}`} f={f} sexo={p.sexo} />
            ))}
          </ul>
          <p>
            {pagina > 1 && (
              <Link href={`/politico/${p.id}?pagina=${pagina - 1}`}>pagina anterior</Link>
            )}
            {pagina > 1 && temMais ? " | " : ""}
            {temMais && (
              <Link href={`/politico/${p.id}?pagina=${pagina + 1}`}>próxima página</Link>
            )}
          </p>
        </>
      )}
    </>
  );
}
