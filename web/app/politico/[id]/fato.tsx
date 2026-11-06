import type { Fato } from "@/lib/queries";
import { cargo, numero } from "@/lib/texto";

// Um fato da linha do tempo. DUAS invariantes, e as duas sao de requisito:
//
// 1. todo fato traz UM link para a `coleta.url` que o prova. Fato sem link nao vai para a tela, e
//    isso nao e decoracao: e o que separa este portal de um agregador que se tem de acreditar;
// 2. campo que a FONTE nao publicou aparece cinza, dizendo o que a fonte fez, nunca como se fosse
//    ausencia da pessoa.

function Fonte({ f }: { f: Fato }) {
  return (
    <a className="fonte" data-testid="fonte" href={f.fonte_url} target="_blank" rel="noreferrer">
      fonte: cópia de {f.fonte_em} UTC
    </a>
  );
}

/** Como a bancada que orientou se chama na frase, pela origem que a view publica.
 *
 *  TODA frase que nomeia quem orientou passa por aqui, e isso e requisito: a frase do `liberado`
 *  nao passava, e escrevia "O Bl UniPpPsd... orientou liberar o voto", apresentando um nome de
 *  BLOCO, truncado em 16 caracteres pela propria fonte, como se fosse a bancada partidaria da
 *  pessoa. Medido: 1.340 dos 2.751 votos de `liberado` sao de bloco e 59 de federacao, ou seja
 *  1.399 votos de 270 pessoas nomeadas, metade do motivo. Duas rotas para a mesma afirmacao
 *  divergem, e foi assim que o defeito que reprovou a rodada 1 nasceu. */
function dono(bancada: string | null, origem: string | null): string {
  if (origem === "federacao") return `da federação ${bancada}`;
  if (origem === "bloco") return `do bloco ${bancada}`;
  return `do ${bancada}`;
}

/** A frase da coluna de orientacao, UMA por motivo de `vw_voto_motivo`.
 *
 *  Nenhuma delas afirma sobre o partido o que so vale sobre o nosso dado, e nenhuma esconde fato
 *  do partido num estado de "sem dado": `Liberado` e orientacao de verdade (o partido liberou o
 *  voto, que e das informacoes mais politicas do ano) e `Artigo 17` e fato sobre a pessoa (ela
 *  presidiu a sessao e nao votou). */
function frasePorMotivo(d: Fato["dados"]): React.ReactNode {
  const dela = dono(d.bancada_da_pessoa as string | null, d.origem_da_pessoa as string | null);
  switch (d.motivo as string) {
    case "aplicada":
      return (
        <>
          <span className="rotulo">
            Orientação {dono(d.bancada as string | null, d.origem as string | null)}:
          </span>{" "}
          <strong>{d.orientacao as string}</strong>
        </>
      );
    case "liberado":
      return `A orientação ${dela} nesta votação foi liberar o voto: a bancada orientou, e a `
        + `orientação foi deixar cada parlamentar votar como quisesse.`;
    case "presidiu":
      return "Esta pessoa presidiu a votação (Artigo 17 do regimento) e não votou, então não há "
        + "voto para comparar com orientação nenhuma.";
    case "bancada_nao_orientou":
      return "O partido não orientou nesta votação: a fonte traz a orientação de outras bancadas "
        + "nela, e nenhuma delas se aplica a esta pessoa.";
    case "casa_sem_orientacao":
      // A FRASE DIZ O ESCOPO QUE A MEDICAO SUSTENTA (Ruling 127). Medido: `orientacao` e
      // alimentada por UMA fonte, `camara_arquivos`, e a 017 registra a tabela como "orientacao de
      // bancada (Camara)". Isso prova que NOS nao coletamos orientacao do Senado; nao prova que a
      // fonte do Senado nao a publica. Hoje sao 0 votos do Senado, e na Tarefa 13 sao 100%: a
      // frase que vira falsa quando o escopo cresce se conserta ANTES de o escopo crescer.
      return "O portal não coleta orientação de bancada do Senado, então não há orientação a "
        + "comparar com este voto.";
    case "voto_sem_partido":
      return "A fonte não publica o partido deste voto, então não há bancada a que comparar.";
    default:
      // `votacao_sem_orientacao`, e tambem qualquer motivo novo que a view passe a publicar: a
      // frase mais fraca e a unica segura para um motivo que esta tela ainda nao conhece.
      return "Esta votação não tem nenhuma orientação de bancada no portal, então não há o que "
        + "comparar com o voto.";
  }
}

function Voto({ d }: { d: Fato["dados"] }) {
  return (
    <div data-testid="voto">
      <p className="titulo">{(d.descricao as string) || "Votação sem descrição na fonte"}</p>
      <p className="par">
        {/* O ROTULO SEGUE O MOTIVO. "Votou: Artigo 17" contradizia, na mesma linha, a frase ao lado
            que diz que a pessoa nao votou, em 716 votos de 37 pessoas nomeadas: `Artigo 17` e o
            codigo que a fonte grava no lugar do voto de quem preside a sessao (registrado desde a
            migracao 017), e nao um voto. A rodada anterior tinha o mesmo rotulo e a contradicao
            nao aparecia porque a outra metade tambem estava errada. */}
        <span data-testid="voto-parlamentar">
          {d.motivo === "presidiu" ? (
            <>
              <span className="rotulo">Presidiu a votação:</span>{" "}
              <strong>não votou</strong>
            </>
          ) : (
            <>
              <span className="rotulo">Votou:</span>{" "}
              <strong>{d.voto as string}</strong>
            </>
          )}
          {d.partido ? `, pelo ${d.partido}${d.uf ? `-${d.uf}` : ""}` : ""}
        </span>
      </p>
      {d.motivo === "presidiu" && (
        <p className="nota">
          A fonte grava o código <code>Artigo 17</code> no lugar do voto de quem preside.
        </p>
      )}
      <p className="par">
        {/* A coluna da orientacao nunca fica vazia, e nunca diz mais do que a fonte sustenta. O
            MOTIVO vem de `vw_voto_motivo` (migracao 030), com uma definicao so, no banco: a versao
            anterior o recalculava aqui e publicou, em 2.906 votos de 613 pessoas nomeadas, que o
            partido nao orientou onde ele ORIENTOU (liberou o voto) ou onde a pessoa presidiu. */}
        <span data-testid="orientacao-bancada">{frasePorMotivo(d)}</span>
      </p>
      <p className="nota">
        {(d.orgao as string) ?? "órgão não informado"}, {d.casa === "senado" ? "Senado" : "Câmara"}.{" "}
        {d.aprovacao === null
          ? "A fonte não diz se foi aprovada."
          : d.aprovacao ? "Aprovada." : "Rejeitada."}
      </p>
    </div>
  );
}

function Presenca({ d }: { d: Fato["dados"] }) {
  return (
    <>
      <p className="titulo">Presença registrada em {d.tipo_evento as string}</p>
      <p className="nota">
        {(d.descricao as string) || "sem descrição na fonte"}
        {d.local ? ` (${d.local})` : ""}.{" "}
        {d.deliberativo ? "Tipo que admite deliberação." : "Tipo que não delibera."}
      </p>
    </>
  );
}

function Autoria({ d }: { d: Fato["dados"] }) {
  const numero = d.numero ? ` ${d.numero}` : "";
  const ano = d.ano ? `/${d.ano}` : "";
  return (
    <>
      <p className="titulo">{d.sigla_tipo as string}{numero}{ano}</p>
      <p className="par">{(d.ementa as string) || "sem ementa na fonte"}</p>
      <p className="par">
        {/* Regra medida: o rotulo escolhido por posicao estava errado em 27% dos casos (39 de 143
            grupos), porque a fonte lista a mesma pessoa como Senador(a) e como Deputado(a) na mesma
            proposicao. O NOME da pessoa e desta pagina; o CARGO so aparece quando o mandato na data
            confirma, e quando nao confirma o rotulo da fonte NAO e mostrado nem como suspeita. */}
        {d.rotulo_verificado === true ? (
          <>
            <span className="rotulo">Autoria como </span>
            <strong>{d.tipo_autor as string}</strong>
            <span className="rotulo">, cargo conferido com o mandato na data.</span>
          </>
        ) : (
          <span className="cinza">
            cargo não verificado: o mandato carregado nesta data não confirma o rótulo que a fonte
            publica, então o portal mostra só o nome
          </span>
        )}
      </p>
      {/* Em linha propria: colado no cinza acima, "Proponente." parecia parte do nome que a frase
          anterior acabara de citar (visto na tela com dado real). */}
      <p className="par">
        <span className="rotulo">Papel na proposição: </span>
        {d.proponente ? "proponente" : "coautoria"}.
      </p>
    </>
  );
}

function Mandato({ d, sexo }: { d: Fato["dados"]; sexo: string | null }) {
  const onde = [d.municipio, d.uf].filter(Boolean).join(", ");
  return (
    <>
      <p className="titulo">
        {cargo(d.cargo as string, sexo)}
        {onde ? ` por ${onde}` : ""}
      </p>
      <p className="par">
        {d.partido ? `${d.partido}. ` : ""}
        {d.condicao ? `${String(d.condicao)[0].toUpperCase()}${String(d.condicao).slice(1)}. ` : ""}
        {d.fim ? `Até ${d.fim}.` : "Sem data de fim publicada."}
        {d.legislatura ? ` Legislatura de início: ${d.legislatura}.` : ""}
      </p>
      {/* O mandato de 8 anos atravessa duas legislaturas, e a coluna guarda so a de inicio: por
          isso a linha diz "legislatura de inicio" e nunca filtra por ela. */}
      {Number(d.exercicios) > 0 && (
        <p className="nota">
          {numero(Number(d.exercicios), "janela de exercício publicada", "janelas de exercício publicadas")}{" "}
          pela fonte dentro deste mandato.
        </p>
      )}
    </>
  );
}

function Candidatura({ d, sexo }: { d: Fato["dados"]; sexo: string | null }) {
  const onde = [d.municipio, d.uf].filter(Boolean).join(", ");
  return (
    <>
      <p className="titulo">
        Candidatura em {d.ano as number}
        {Number(d.turno) > 1 ? `, ${d.turno}º turno` : ""}: {cargo(d.cargo as string, sexo)}
        {onde ? ` por ${onde}` : ""}
      </p>
      <p className="par">
        {d.partido ? `${d.partido}. ` : ""}
        {d.coligacao ? `Coligação: ${d.coligacao}. ` : ""}
        Resultado publicado pela fonte: {(d.situacao_turno as string) ?? "não publicado"}.
      </p>
      <p className="par">
        {d.situacao_cand ? (
          <>Situação da candidatura: {d.situacao_cand as string}.</>
        ) : (
          // Medido: `situacao_cand` vem com a sentinela `#NE` em 100% das linhas de 2026, e e o
          // campo que detectaria candidatura indeferida. A fonte suprimiu, e o cinza diz isso.
          <span className="cinza">
            situação da candidatura: não foi possível consultar, a fonte não publicou este campo
            nesta eleição
          </span>
        )}
      </p>
      {!d.tem_cpf && (
        // Medido: o TSE suprimiu o CPF em 100% das 463.914 linhas de 2024, a eleicao dos vereadores
        // e prefeitos atuais. Sem CPF o cruzamento com antecedentes nao roda, e isso e da fonte.
        //
        // O ESCOPO DA FRASE E O DA MEDICAO, e nada alem: "nesta eleicao" so quando o ano inteiro
        // esta sem CPF (1994 e o unico assim entre os seis medidos). Em 1998 a fonte publicou CPF
        // em 14.630 de 15.092 linhas, e a frase forte saia na pagina de uma pessoa nomeada daquele
        // ano, afirmando sobre a fonte algo que a fonte desmente.
        <p className="par">
          <span className="cinza">
            cruzamento por CPF: não foi possível consultar, a fonte não publicou o CPF{" "}
            {d.ano_sem_cpf ? "em nenhuma linha desta eleição" : "nesta candidatura"}
          </span>
        </p>
      )}
      {!d.tem_nascimento && (
        <p className="nota">
          A fonte não publicou data de nascimento nesta candidatura, e sem ela a resolução de
          identidade não a indexa: ela não casa automaticamente com registros de outros sistemas.
        </p>
      )}
      <p className="nota">
        A fonte publica o ano, e não o dia: por isso este fato fica no fim da linha do tempo.
      </p>
    </>
  );
}

export default function ItemDoFato({ f, sexo }: { f: Fato; sexo: string | null }) {
  return (
    <li className="fato" data-testid="fato" data-tipo={f.tipo}>
      <div className="quando">
        {f.data ?? (f.ordem_ano !== null ? `${f.ordem_ano}` : "data não publicada")}
      </div>
      <div className="corpo">
        {f.tipo === "voto" && <Voto d={f.dados} />}
        {f.tipo === "presenca" && <Presenca d={f.dados} />}
        {f.tipo === "autoria" && <Autoria d={f.dados} />}
        {f.tipo === "mandato" && <Mandato d={f.dados} sexo={sexo} />}
        {f.tipo === "candidatura" && <Candidatura d={f.dados} sexo={sexo} />}
        <Fonte f={f} />
      </div>
    </li>
  );
}
